import shutil

import pytest
from helpers import SMALL

from regforge import cli
from regforge.core import project as projects
from regforge.gen import GenError, generate

CONFIG = """\
version: 1
rtl:
  bus: { protocol: apb }
  clock: { port: pclk }
  reset: { port: rst_n, active: low, timing: async }
  port_name: "{reg_lower}_{name_lower}"
  input_affix: { prefix: "", suffix: _i }
  output_affix: { prefix: "", suffix: _o }
outputs:
  - { kind: c_header, out: "out/include/{ip}_{map}_regs.h", per: map }
  - { kind: c_header, out: "out/include/{ip}_base.h", per: ip }
  - { kind: sv_regblock, out: "out/rtl/{map}_regs.sv", per: map }
  - { kind: uvm_ral, out: "out/{ip}_ral.sv" }
  - { kind: csv_legacy, out: "out/{ip}.csv", mapping: legacy.yaml }
"""
LEGACY = "columns: { Block: map, Offset: OFF, Register: NAME@R, Field: NAME@F, Bits: BITS }\n"


@pytest.fixture
def ip_file(tmp_path):
    """작은 샘플에서 일부러 넣은 오류를 고친 것."""
    text = SMALL.read_text(encoding="utf-8")
    text = text.replace("reset: 0x40", "reset: 0x10").replace('bits: "9:0"', 'bits: "7:0"')
    head, tail = text.split("      LOAD_B:")
    text = head + "      LOAD_B:" + tail.replace("offset: 0x000", "offset: 0x004", 1)
    (tmp_path / "soc_top.reg.yaml").write_text(text, encoding="utf-8")
    (tmp_path / "regforge.yaml").write_text(CONFIG, encoding="utf-8")
    (tmp_path / "legacy.yaml").write_text(LEGACY, encoding="utf-8")
    return tmp_path / "soc_top.reg.yaml"


def test_all_outputs_are_written(ip_file):
    written = generate(projects.load(ip_file))
    out = ip_file.parent / "out"
    assert len(written) == 5 + 1 + 5 + 1 + 1
    assert (out / "include/soc_top_uart_map_regs.h").is_file()
    assert (out / "rtl/timer_map_regs.sv").is_file()
    assert (out / "soc_top.csv").read_text(encoding="utf-8").startswith("Block,Offset,Register")


def test_output_is_reproducible(ip_file):
    paths = generate(projects.load(ip_file))
    first = {p: p.read_bytes() for p in paths}
    generate(projects.load(ip_file))
    assert {p: p.read_bytes() for p in paths} == first


def test_only_one_kind(ip_file):
    assert len(generate(projects.load(ip_file), only="uvm_ral")) == 1


def test_a_custom_template_replaces_the_builtin_one(ip_file):
    (ip_file.parent / "mine.j2").write_text(
        "{% for r in map.registers %}{{ r.name }}={{ r.offset }}\n{% endfor %}", encoding="utf-8"
    )
    config = ip_file.parent / "regforge.yaml"
    config.write_text(
        'outputs: [{ kind: c_header, out: "x_{map}.txt", per: map, template: mine.j2 }]\n',
        encoding="utf-8",
    )
    generate(projects.load(ip_file))
    text = (ip_file.parent / "x_dma_ch_map.txt").read_text(encoding="utf-8")
    assert text == "CFG=0\nSRC=4\n"


def test_nothing_is_written_when_the_data_has_errors(ip_file):
    shutil.copy(SMALL, ip_file)
    with pytest.raises(GenError, match="오류 4"):
        generate(projects.load(ip_file))
    assert not (ip_file.parent / "out").exists()


def test_nothing_is_written_when_one_output_fails(ip_file):
    config = ip_file.parent / "regforge.yaml"
    config.write_text(CONFIG.replace("protocol: apb", "protocol: axi"), encoding="utf-8")
    with pytest.raises(GenError, match="axi"):
        generate(projects.load(ip_file))
    assert not (ip_file.parent / "out").exists()


@pytest.mark.parametrize(
    ("outputs", "reason"),
    [("", "outputs"), ("outputs: [{ kind: nope, out: x }]", "nope"),
     ("outputs: [{ kind: c_header }]", "out"),
     ('outputs: [{ kind: c_header, out: "same.h", per: map }]', "same.h"),
     ('outputs: [{ kind: c_header, out: "{foo}.h", per: map }]', "foo"),
     ("outputs: [{ kind: csv_legacy, out: x.csv }]", "mapping")],
)  # fmt: skip
def test_bad_outputs_are_explained(ip_file, outputs, reason):
    (ip_file.parent / "regforge.yaml").write_text(f"version: 1\n{outputs}\n", encoding="utf-8")
    with pytest.raises(GenError, match=reason):
        generate(projects.load(ip_file))


# ---- 명령줄 --------------------------------------------------------------
def test_gen_command(ip_file, capsys):
    assert cli.main(["gen", str(ip_file), "--only", "c_header"]) == 0
    assert "6개" in capsys.readouterr().out
    shutil.copy(SMALL, ip_file)
    assert cli.main(["gen", str(ip_file)]) == 1
    assert "오류 4" in capsys.readouterr().err


def test_export_import_and_sample_commands(ip_file, tmp_path, capsys):
    sheet, again = tmp_path / "s.xlsx", tmp_path / "again.reg.yaml"
    assert cli.main(["export", "sheet", str(ip_file), str(sheet)]) == 0
    assert cli.main(["export", "csv", str(ip_file), str(tmp_path / "f.csv")]) == 0
    legacy = ["export", "csv_legacy", str(ip_file), str(tmp_path / "l.csv")]
    assert cli.main(legacy) == 0  # outputs의 매핑을 쓴다
    args = ["import", str(sheet), "--out", str(again), "--ip", "chip", "--base", "0x40000000"]
    assert cli.main([*args, "--dedupe"]) == 0
    project = projects.load(again)
    assert (project.name, project.top.base, len(project.maps)) == ("chip", 0x4000_0000, 5)
    assert cli.main(args) == 1  # 이미 있는 파일은 덮어쓰지 않는다
    assert "이미" in capsys.readouterr().err
    big = tmp_path / "big.reg.yaml"
    assert cli.main(["sample", str(big), "--regs", "1900"]) == 0
    assert projects.load(big).name == "soc_top"


def test_import_of_what_is_not_a_sheet_writes_nothing(tmp_path, capsys):
    sheet = tmp_path / "s.csv"
    sheet.write_text("Identifier,SW,OUT\nx,RW,\n", encoding="utf-8")
    assert cli.main(["import", str(sheet), "--out", str(tmp_path / "o.reg.yaml")]) == 1
    assert "Type" in capsys.readouterr().err and not (tmp_path / "o.reg.yaml").exists()


def test_import_keeps_wrong_cells_but_nothing_is_generated_from_them(tmp_path, capsys):
    sheet, out = tmp_path / "s.csv", tmp_path / "o.reg.yaml"
    sheet.write_text("Identifier,Type,Offset\nm,addressmap,0x0\nR,register,0xZZ\n", "utf-8")
    assert cli.main(["import", str(sheet), "--out", str(out)]) == 0
    assert "오류 1" in capsys.readouterr().out and "offset: 0xZZ" in out.read_text("utf-8")
    (tmp_path / "regforge.yaml").write_text("outputs: [{ kind: c_header, out: a.h }]\n")
    assert cli.main(["check", str(out)]) == 1
    assert "E-BAD-VALUE" in capsys.readouterr().out
    assert cli.main(["gen", str(out)]) == 1 and not (tmp_path / "a.h").exists()


def test_renamed_maps_stop_the_generator_until_saved(tmp_path):
    path = tmp_path / "chip.reg.yaml"
    maps = "maps:\n  m: { size: 4 }\n  m: { size: 4 }\n"
    path.write_text(f"ip: chip\nbase: 0\n{maps}", encoding="utf-8")
    (tmp_path / "regforge.yaml").write_text("outputs: [{ kind: csv, out: a.csv }]\n")
    with pytest.raises(GenError, match="오류 1개"):
        generate(projects.load(path))


def test_every_csv_uses_the_same_reference_columns(ip_file, tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    assert cli.main(["export", "sheet", str(ip_file), str(a)]) == 0
    assert cli.main(["export", "csv", str(ip_file), str(b)]) == 0
    (tmp_path / "regforge.yaml").write_text("outputs: [{ kind: csv, out: c.csv }]\n")
    generate(projects.load(ip_file))
    assert a.read_bytes() == b.read_bytes() == (tmp_path / "c.csv").read_bytes()


def test_export_csv_names_the_instance_without_a_map(ip_file, tmp_path, capsys):
    text = ip_file.read_text(encoding="utf-8").replace(
        "uart0: { map: uart_map", "uart0: { map: gone"
    )
    ip_file.write_text(text, encoding="utf-8")
    assert cli.main(["export", "csv", str(ip_file), str(tmp_path / "a.csv")]) == 1
    err = capsys.readouterr().err
    assert ip_file.name in err and "없는 맵을 가리키는 인스턴스: uart0" in err
