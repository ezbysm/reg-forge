"""HTML 레지스터 문서. 계산은 문서에 들어가는 스크립트를 그대로 돌려서 시험한다."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import ROOT, SMALL, fields_ip

from regforge import cli
from regforge.core.cellfmt import ACCESS
from regforge.core.io_yaml import loads
from regforge.core.sample import make_sample
from regforge.gen import GenError, base_header, c_header, export_html, html_doc

SCRIPT = ROOT / "regforge/gen/templates/html_doc.js"
JSC = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
ENGINE = shutil.which("node") or shutil.which(JSC)
needs_js = pytest.mark.skipif(not ENGINE, reason="JavaScript 실행기 없음")


def data_of(text):
    return json.loads(re.search(r'<script type="application/json"[^>]*>(.*?)</script>', text)[1])


def js(project, code, tmp_path):
    """문서의 데이터를 읽은 `doc`으로 code를 돌린 결과. 큰 정수는 '0x..' 글자로 온다."""
    path = tmp_path / "t.js"
    path.write_text(
        f"{SCRIPT.read_text('utf-8')}\n"
        f"const doc = prepare({json.dumps(data_of(html_doc(project)))});\n"
        "const reg = (m, r) => doc.maps[m].regs.find((x) => x.n === r);\n"
        f"const result = (() => {{ {code} }})();\n"
        "(typeof print === 'function' ? print : console.log)(JSON.stringify(result, (k, v) =>\n"
        "  typeof v === 'bigint' ? '0x' + v.toString(16) : v));\n",
        encoding="utf-8",
    )
    done = subprocess.run([ENGINE, str(path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)


def written(project, tmp_path, read="null", **edits):
    """레지스터 R의 필드에 값을 넣었을 때 (쓸 값, 안내)."""
    code = f"""
      const r = reg("m", "R"), names = {json.dumps(edits)}, edits = {{}};
      for (const n in names) edits[r.f.findIndex((f) => f.n === n)] = BigInt(names[n]);
      return writeValue(doc, r, {{ read: {read}, edits }});"""
    result = js(project, code, tmp_path)
    return int(result["value"], 16), " ".join(result["notes"])


# ---- 데이터 --------------------------------------------------------------
@needs_js
def test_addresses_and_values_match_the_c_headers(tmp_path):
    project = make_sample()
    bases = {}
    for line in base_header(project).splitlines():
        if m := re.match(r"#define (\w+)_BASE\(n\)\s+\((0x\w+?)u \+ \(n\) \* (0x\w+?)u\)", line):
            bases[m[1]] = (int(m[2], 16), int(m[3], 16))
        elif m := re.match(r"#define (\w+)_BASE\s+(0x\w+?)u", line):
            bases[m[1]] = (int(m[2], 16), 0)
    macros = {}
    for name in project.maps:
        found = re.findall(r"#define (\S+)\s+(.+)", c_header(project, name))
        macros[name] = {k: v.replace("u", "") for k, v in found}
    rows = js(project, """
      return buildRows(doc).map((row) => {
        const last = row.inst.dim - 1;
        return [row.inst.n, row.inst.m, last, row.reg.c, addressOf(row.inst, row.reg, last),
                row.reg.f.filter((f) => f.n !== "reserved").map((f) => [f.c, f.lsb, maskOf(f)]),
                writeValue(doc, row.reg, { read: null, edits: {} }).reset];
      });""", tmp_path)  # fmt: skip
    assert len(rows) > 1000 and any(last for _, _, last, *_ in rows)
    for inst, regmap, last, c_name, address, fields, reset in rows:
        base, stride = bases[inst.upper()]
        defines = macros[regmap]
        assert int(address, 16) == base + last * stride + int(defines[f"{c_name}_OFFSET"], 16)
        assert (reset is None) == (f"{c_name}_RESET" not in defines)
        assert reset is None or int(reset, 16) == int(defines[f"{c_name}_RESET"], 16)
        for name, lsb, mask in fields:
            assert int(defines[f"{name}_Pos"]) == lsb
            value, shift = re.fullmatch(r"\((0x\w+) << (\d+)\)", defines[f"{name}_Msk"]).groups()
            assert int(value, 16) << int(shift) == int(mask, 16)


def test_text_cannot_break_out_of_the_page():
    project = fields_ip('A: { bits: "0", sw: RW, description: "</script><b>x</b> <!--" }')
    text = html_doc(project)
    assert "<b>x" not in text and text.count("</script>") == 2 and "<!--" not in text
    assert data_of(text)["maps"]["m"]["regs"][0]["f"][0]["d"] == "</script><b>x</b> <!--"


def test_the_page_needs_no_network_and_is_reproducible():
    project = make_sample(1900)
    text = html_doc(project)
    assert text == html_doc(project)
    assert "http://" not in text and "https://" not in text


def test_missing_reset_is_not_zero():
    project = fields_ip('A: { bits: "0", sw: RW }', 'B: { bits: "1", sw: RW, reset: 0x0 }')
    fields = data_of(html_doc(project))["maps"]["m"]["regs"][0]["f"]
    assert [f.get("r") for f in fields] == [None, "0x0"]


def test_maps_without_an_address_are_left_out():
    project = loads("ip: x\nbase: 0\nmaps:\n  m: { size: 4, registers: {} }\n")
    assert data_of(html_doc(project))["maps"] == {}


# ---- 쓸 값 ---------------------------------------------------------------
@needs_js
def test_other_fields_keep_their_value(tmp_path):
    project = fields_ip('A: { bits: "0", sw: RW, reset: 0x1 }', 'B: { bits: "7:4", sw: RW }',
                        'C: { bits: "9:8", sw: RW, reset: 0x2 }')  # fmt: skip
    value, notes = written(project, tmp_path, C=3)
    assert value == 0x301 and "미지정" in notes and "B" in notes
    assert written(project, tmp_path, read="0xFFFF0051n", C=3) == (0xFFFF0351, "")


@needs_js
@pytest.mark.parametrize("access", ACCESS)
def test_untouched_fields_are_not_disturbed(tmp_path, access):
    """모든 접근 방식에서, 건드리지 않은 필드가 바뀌지 않거나 바뀐다고 알린다."""
    project = fields_ip('A: { bits: "0", sw: RW, reset: 0x0 }',
                        f'B: {{ bits: "7:4", sw: {access}, reset: 0x5 }}')  # fmt: skip
    value, notes = written(project, tmp_path, read="0x60n", A=1)
    rule = ACCESS[access]
    kept, sent = 0x6 if rule["read"] else 0x5, value >> 4 & 0xF
    after = {
        None: kept, "normal": sent, "clear": 0, "set": 0xF,
        "one_clear": kept & ~sent, "one_set": kept | sent, "one_toggle": kept ^ sent,
        "zero_clear": kept & sent, "zero_set": kept | (~sent & 0xF),
        "zero_toggle": kept ^ (~sent & 0xF),
    }[rule["write_function"]]  # fmt: skip
    assert value & 0xF == 1
    assert after == kept or "B" in notes
    assert "B" in notes or (rule["read_effect"] is None and not rule["write_once"])


@needs_js
def test_a_typed_value_is_written_as_is(tmp_path):
    project = fields_ip('A: { bits: "3:0", sw: W1C }', 'B: { bits: "7:4", sw: W0C }')
    assert written(project, tmp_path, A=2)[0] == 0xF2


@needs_js
def test_a_split_field_becomes_one_write_per_register(tmp_path):
    parts = "".join(
        f"      key_{n}:\n        offset: {n * 4:#x}\n        fields:\n"
        f'          "key[{n * 32 + 31}:{n * 32}]": {{ bits: "31:0", sw: RW }}\n'
        for n in range(4)
    )
    head = "ip: chip\nbase: 0x1000\ninstances:\n  a: { map: m, offset: 0x100, dim: 2 }\n"
    project = loads(f"{head}maps:\n  m:\n    size: 0x40\n    registers:\n{parts}")
    result = js(project, """
      const wide = doc.maps.m.wide[0];
      const value = 0x33333333222222221111111100000005n;
      return [wide.n, wide.w, wideWrites(doc, doc.insts[0], 1, wide, value, () => null)
        .map((w) => [w.address, w.value])];""", tmp_path)  # fmt: skip
    assert result == ["key", 128, [["0x1140", "0x5"], ["0x1144", "0x11111111"],
                                   ["0x1148", "0x22222222"], ["0x114c", "0x33333333"]]]  # fmt: skip


@needs_js
def test_a_wrong_input_blocks_only_its_own_register(tmp_path):
    """틀린 입력이 있는 레지스터는 나눠 적은 필드의 표에서도 쓸 값을 내놓지 않는다."""
    regs = "".join(
        f"      K{n}:\n        offset: {n * 4:#x}\n        fields:\n"
        f'          "key[{n * 8 + 7}:{n * 8}]": {{ bits: "7:0", sw: RW }}\n'
        for n in range(2)
    )
    head = "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0x0 }\n"
    project = loads(f"{head}maps:\n  m:\n    size: 0x8\n    registers:\n{regs}")
    result = js(project, """
      const wrong = { read: null, edits: {}, bad: new Set(["읽은 값"]) };
      const stateOf = (r) => (r.n === "K1" ? wrong : null);
      return [writeValue(doc, reg("m", "K1"), wrong).value,
              wideWrites(doc, doc.insts[0], 0, doc.maps.m.wide[0], 0x1234n, stateOf)
                .map((w) => w.value)];""", tmp_path)  # fmt: skip
    assert result == [None, ["0x34", None]]


def test_array_elements_are_separate_split_fields():
    lines = [f'"t[{n}][{b}]": {{ bits: "{n * 4 + b}", sw: RW }}' for n in range(2) for b in (0, 1)]
    whole = ['"g[0]": { bits: "18:16", sw: RW }', '"g[1]": { bits: "22:20", sw: RW }']
    wide = data_of(html_doc(fields_ip(*lines, *whole)))["maps"]["m"]["wide"]
    assert [(w["n"], w["w"], len(w["p"])) for w in wide] == [("t[0]", 2, 2), ("t[1]", 2, 2)]


# ---- 찾기 ----------------------------------------------------------------
@needs_js
def test_search_by_text_address_and_access(fixed_small, tmp_path):
    code = """
      const rows = buildRows(doc);
      const find = (query, inst = -1, sw = "") => findRows(doc, rows, query, inst, sw)
        .map((r) => label(r.inst, r.index) + "." + r.reg.n);
      return [find("uart1 parity"), find("블록 활성"), find("UART_BAUD"), find("0x40033000"),
              find("0x4001_0006"), find("0x4003401"), find("", -1, "W1C"), find("en", 3),
              find("0x50000000"), find("").length === rows.length];"""
    assert js(fixed_small, code, tmp_path) == [
        ["uart1.CTRL"], ["uart0.CTRL", "uart1.CTRL"], ["uart0.BAUD_DIV", "uart1.BAUD_DIV"],
        ["timer[1].LOAD"], ["uart0.STATUS"], [], ["uart0.INT_STAT", "uart1.INT_STAT"],
        ["dma.CTRL"], [], True,
    ]  # fmt: skip


@needs_js
def test_links_and_numbers(fixed_small, tmp_path):
    code = """
      const at = (hash) => {
        const r = findLink(doc, hash);
        return r && [label(r.inst, r.index), r.reg.n];
      };
      return [at("timer[2].LOAD"), at("uart0.CTRL"), at("timer[3].LOAD"), at("nope.CTRL"),
              ["0x1F", "0b101", "12", "1_0", "", "zz", "-1"].map((s) => {
                const n = parseNumber(s);
                return n === undefined ? "틀림" : n;
              })];"""
    assert js(fixed_small, code, tmp_path) == [
        ["timer[2]", "LOAD"], ["uart0", "CTRL"], None, None,
        ["0x1f", "0x5", "0xc", "0xa", None, "틀림", "틀림"],
    ]  # fmt: skip


@pytest.fixture
def fixed_small():
    """작은 샘플에서 일부러 넣은 오류를 고친 것."""
    text = SMALL.read_text("utf-8")
    text = text.replace("reset: 0x40", "reset: 0x10").replace('bits: "9:0"', 'bits: "7:0"')
    head, tail = text.split("      LOAD_B:")
    return loads(head + "      LOAD_B:" + tail.replace("offset: 0x000", "offset: 0x004", 1))


# ---- 내보내기 ------------------------------------------------------------
def test_export_command_needs_no_config(tmp_path, capsys):
    source, out = tmp_path / "chip.reg.yaml", tmp_path / "chip.html"
    source.write_text(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0x0 }\nmaps:\n  m:\n    size: 4\n"
        '    registers:\n      R: { offset: 0x0, fields: { A: { bits: "0", sw: RW } } }\n',
        encoding="utf-8",
    )
    assert cli.main(["export", "html", str(source), str(out)]) == 0
    assert data_of(out.read_text("utf-8"))["ip"] == "chip"
    (tmp_path / "regforge.yaml").write_text("outputs: [{ kind: html, out: 'doc/{ip}.html' }]\n")
    assert cli.main(["gen", str(source)]) == 0
    assert (tmp_path / "doc/chip.html").read_bytes() == out.read_bytes()
    source.write_text(source.read_text("utf-8").replace("RW", "R/W"), encoding="utf-8")
    assert cli.main(["export", "html", str(source), str(tmp_path / "bad.html")]) == 1
    assert "오류 1개" in capsys.readouterr().err and not (tmp_path / "bad.html").exists()


def test_a_broken_ip_is_not_exported(tmp_path):
    project = fields_ip('A: { bits: "1:0", sw: RW, reset: 0x9 }')
    with pytest.raises(GenError, match="오류 1개"):
        export_html(project, Path(tmp_path / "a.html"))
    assert not list(tmp_path.iterdir())
