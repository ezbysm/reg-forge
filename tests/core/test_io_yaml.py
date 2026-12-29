import copy
import html
import random
import re
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from regforge.core.attrs import AttrDef, Registry
from regforge.core.io_yaml import LoadError, dumps, loads
from regforge.core.model import Field, ProjectConfig

ROOT = Path(__file__).parents[2]
SPEC = (ROOT / "regforge-tui-spec.html").read_text(encoding="utf-8")
SMALL = (ROOT / "tests/fixtures/small/soc_top.reg.yaml").read_text(encoding="utf-8")


def spec_blocks(section, next_section):
    part = SPEC[SPEC.index(f'id="{section}"') : SPEC.index(f'id="{next_section}"')]
    blocks = re.findall(r"<pre[^>]*>(.*?)</pre>", part, re.S)
    return [html.unescape(re.sub("<[^>]+>", "", b)).strip("\n") + "\n" for b in blocks]


def ip(fields="", *, registers=None, top="", maps=""):
    """필드 줄만 바꿔 가며 쓰는 최소 IP 파일."""
    body = registers or f"      R:\n        offset: 0x000\n        fields:\n{fields}"
    return (
        f"ip: chip\nbase: 0x000\n{top}instances:\n  a: {{ map: m, offset: 0x000 }}\n"
        f"maps:\n  m:\n    size: 0x40\n    registers:\n{body}{maps}"
    )


def field_line(text):
    return f"          {text}\n"


def error(text):
    with pytest.raises(LoadError) as info:
        loads(text)
    return info.value


# ---- 왕복 ----------------------------------------------------------------
def test_fixture_is_the_spec_sample():
    assert spec_blocks("app-a", "app-b")[1] == SMALL


def test_small_sample_round_trips_byte_for_byte():
    assert dumps(loads(SMALL)) == SMALL


def test_ip_file_example_in_spec_round_trips():
    text = spec_blocks("s6-3", "s6-4")[0]
    kept = text.replace("addr_width: 32                # 선택", "# 선택")
    assert dumps(loads(text)) == kept  # 기본값인 addr_width만 빠지고 주석은 남는다


def test_changing_one_reset_changes_only_that_line():
    text = SMALL.replace("  uart_map:\n", "  # UART 블록\n\n  uart_map:   # 네 군데서 쓴다\n")
    project = loads(text)
    project.maps["timer_map"].registers[0].fields[0].reset = 0x10
    before, after = text.splitlines(), dumps(project).splitlines()
    changed = [(b, a) for b, a in zip(before, after, strict=True) if b != a]
    assert changed == [
        (
            '          VAL: { bits: "31:0", sw: RW }',
            '          VAL: { bits: "31:0", sw: RW, reset: 0x10 }',
        )
    ]


def test_same_data_gives_same_text_whatever_the_source_layout():
    messy = """\
maps:
    m:
        registers:
            B: {offset: 4, fields: {}}
            A:
                fields:
                    HI: {sw: rw, bits: '7:4', type: configuration,
                         attrs: {OUT: 'port:', IN: 'port:'}}
                    LO: {bits: [3:0], sw: RO}
                offset: 0
        size: 64
base: 0
instances: {a: {offset: 0, map: m, dim: 1}}
ip: chip
""".replace("[3:0]", "'[3:0]'")
    assert dumps(loads(messy)) == ip(
        registers="""\
      A:
        offset: 0x000
        fields:
          LO: { bits: "3:0", sw: RO }
          HI: { bits: "7:4", sw: RW, attrs: { IN: "port:", OUT: "port:" } }
      B:
        offset: 0x004
        fields: {}
"""
    )


# ---- 이름 ----------------------------------------------------------------
@pytest.mark.parametrize("name", ["ON", "y", "No", "null", "True", "OFF"])
def test_yaml_words_are_quoted_as_names(name):
    text = ip(field_line(f'{name}: {{ bits: "0", sw: RW }}'))
    project = loads(text)
    assert project.maps["m"].registers[0].fields[0].name == name
    saved = dumps(project)
    assert f'"{name}": {{' in saved
    assert dumps(loads(saved)) == saved


def test_bracketed_names_are_quoted():
    text = ip(field_line('"key[31:0]": { bits: "31:0", sw: RW }'))
    project = loads(text)
    assert project.maps["m"].registers[0].fields[0].name == "key[31:0]"
    assert dumps(project) == text


def test_reserved_is_a_list_and_keeps_its_order():
    text = ip(
        field_line('EN: { bits: "4", sw: RW }')
        + field_line("reserved:")
        + field_line('  - { bits: "3:0", sw: RO }')
        + field_line('  - { bits: "31:5", sw: RO }')
    )
    project = loads(text)
    assert [(f.name, f.lsb) for f in project.maps["m"].registers[0].fields] == [
        ("reserved", 0),
        ("EN", 4),
        ("reserved", 5),
    ]
    assert dumps(project) == text


def test_single_reserved_is_also_saved_as_a_list():
    project = loads(ip(field_line('EN: { bits: "0", sw: RW }')))
    project.maps["m"].registers[0].fields.append(Field("reserved", 31, 1, "RO"))
    assert '          reserved:\n            - { bits: "31:1", sw: RO }\n' in dumps(project)


# ---- 값 ------------------------------------------------------------------
def test_unset_reset_and_zero_reset_stay_different():
    text = ip(
        field_line('A: { bits: "0", sw: RW }') + field_line('B: { bits: "1", sw: RW, reset: 0x0 }')
    )
    project = loads(text)
    assert [f.reset for f in project.maps["m"].registers[0].fields] == [None, 0]
    assert dumps(project) == text


def test_defaults_are_not_saved():
    text = ip(
        field_line(
            'A: { bits: "0", type: configuration, sw: RW, title: "", attrs: { RTZ: false } }'
        ),
        top="addr_width: 32\n",
    )
    assert dumps(loads(text)) == ip(field_line('A: { bits: "0", sw: RW }'))


def test_long_description_switches_the_field_to_block_style():
    short, long = "가" * 60, "가" * 61
    project = loads(ip(field_line(f'A: {{ bits: "0", sw: RW, description: {short} }}')))
    assert f"description: {short} }}" in dumps(project)
    project.maps["m"].registers[0].fields[0].description = long
    block = ip(
        field_line("A:")
        + field_line('  bits: "0"')
        + field_line("  sw: RW")
        + field_line(f"  description: {long}")
    )
    assert dumps(project) == block
    assert dumps(loads(block)) == block


def test_long_description_in_reserved_list_round_trips():
    project = loads(ip(field_line("reserved:") + field_line('  - { bits: "0", sw: RO }')))
    project.maps["m"].registers[0].fields[0].description = "x" * 61
    saved = dumps(project)
    assert '            - bits: "0"\n              sw: RO\n              description: xxx' in saved
    assert dumps(loads(saved)) == saved


def test_empty_containers():
    text = "ip: chip\nbase: 0x000\ninstances: {}\nmaps:\n  m:\n    size: 0x40\n    registers: {}\n"
    assert dumps(loads(text)) == text
    assert dumps(loads("ip: chip\nbase: 0\n")) == "ip: chip\nbase: 0x000\ninstances: {}\nmaps: {}\n"


def test_undeclared_attributes_survive_unchanged():
    attrs = (
        "{ FOO: 0x10, GOO: 007, HOO: 1.50, IOO: true, JOO: null, "
        "KOO: [a, 1], LOO: { x: 2020-01-01 } }"
    )
    text = ip(field_line(f'A: {{ bits: "0", sw: RW, attrs: {attrs} }}'))
    assert dumps(loads(text)) == text


def test_declared_columns_use_their_own_type_and_order():
    config = ProjectConfig(registry=Registry([
        AttrDef("ZED", "ZED", None, "F", "hex", 6, "사용자", builtin=False),
        AttrDef("ABC", "ABC", None, "F", "text", 6, "사용자", default="d", builtin=False),
    ]))  # fmt: skip
    text = ip(
        field_line('A: { bits: "0", sw: RW, attrs: { ABC: d, UNKNOWN: 1, ZED: 255, IN: "port:" } }')
    )
    saved = dumps(loads(text, config=config))
    assert '{ IN: "port:", ZED: 0xFF, UNKNOWN: 1 }' in saved


def test_values_that_only_validation_rejects_still_load():
    text = ip(field_line('A: { bits: "40:35", type: odd, sw: R/W, attrs: { MUX: "bad" } }'))
    assert dumps(loads(text)) == text


def test_random_text_round_trips_and_is_standard_yaml():
    rng = random.Random(7)
    alphabet = list("ab 가:#,-?[]{}'\"\\&*!|>%@`~=<.01_\n\t\u2028\u0085\x07") + [
        "yes",
        "null",
        "- ",
        ": ",
        " #",
    ]
    for _ in range(1500):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 7)))
        project = loads(ip(field_line('A: { bits: "0", sw: RW }')))
        register = project.maps["m"].registers[0]
        register.description = register.fields[0].title = register.fields[0].attrs["FOO"] = text
        saved = dumps(project)
        again = loads(saved).maps["m"].registers[0]
        assert [again.description, again.fields[0].title, again.fields[0].attrs["FOO"]] == [
            text
        ] * 3
        plain = YAML(typ="safe", pure=True).load(saved)["maps"]["m"]["registers"]["R"]
        assert [plain["description"], plain["fields"]["A"]["title"]] == [text] * 2


# ---- 주석 ----------------------------------------------------------------
def test_comments_follow_their_object_when_it_moves():
    text = ip(registers="""\
      # 첫째
      A:   # a
        offset: 0x000   # 자리
        fields: {}

      # 둘째
      B:
        offset: 0x004
        fields: {}
""")  # fmt: skip
    project = loads(text)
    assert dumps(project) == text
    project.maps["m"].registers[0].offset = 0x8
    assert dumps(project) == ip(registers="""\

      # 둘째
      B:
        offset: 0x004
        fields: {}
      # 첫째
      A:   # a
        offset: 0x008   # 자리
        fields: {}
""")  # fmt: skip


def test_deleting_an_object_drops_only_its_own_comments():
    text = SMALL.replace("      LOAD_B:\n", "      # B 설명\n      LOAD_B:\n")
    text = text.replace("  i2c_map:\n", "  # I2C 설명\n  i2c_map:\n")
    project = loads(text)
    del project.maps["timer_map"].registers[1]
    saved = dumps(project)
    assert "B 설명" not in saved and "E-REG-DUP-ADDR" not in saved
    assert "# I2C 설명" in saved and "E-FLD-OVERLAP" in saved


def test_comments_inside_a_split_flow_mapping_are_kept():
    text = ip(
        field_line("A: {")
        + field_line('  bits: "0",  # 한 비트')
        + field_line("  # 접근")
        + field_line("  sw: RW")
        + field_line("}")
    )
    saved = dumps(loads(text))
    assert "# 한 비트" in saved and "# 접근" in saved
    assert dumps(loads(saved)) == saved


def test_file_header_and_tail_comments_are_kept():
    text = "# 머리말\n\n" + ip(field_line('A: { bits: "0", sw: RW }')) + "\n# 끝\n"
    assert dumps(loads(text)) == text


def test_hash_inside_values_is_not_a_comment():
    text = ip(field_line('A: { bits: "0", sw: RW, description: "a # b", title: c#d }   # 진짜'))
    project = loads(text)
    assert project.maps["m"].registers[0].fields[0].description == "a # b"
    assert dumps(project).count("# 진짜") == 1
    assert dumps(loads(dumps(project))) == dumps(project)


def test_comments_anywhere_in_a_saved_file_round_trip():
    rng = random.Random(3)
    source = spec_blocks("s6-3", "s6-4")[0].replace("addr_width: 32 ", "addr_width: 40 ")
    for _ in range(300):
        lines = []
        for n, line in enumerate(rng.choice([SMALL, source]).splitlines()):
            if rng.random() < 0.1:
                lines.append(rng.choice(["", "# 줄 " + str(n), "      # 들여쓴 줄 'x\" " + str(n)]))
            if rng.random() < 0.1 and "#" not in line and line:
                line += rng.choice([" ", "    "]) + f"# 끝 {n}"
            lines.append(line)
        text = "\n".join([*lines, *rng.choice([[], ["", "# 꼬리"]])]) + "\n"
        assert dumps(loads(text)) == text


def test_comments_survive_switching_to_block_style_and_back():
    text = ip(field_line("# 위") + field_line('A: { bits: "0", sw: RW }   # 옆'))
    project = loads(text)
    fld = project.maps["m"].registers[0].fields[0]
    fld.description = "x" * 61
    block = dumps(project)
    assert "# 위" in block and "# 옆" in block
    again = loads(block.replace("sw: RW", "sw: RW  # 접근"))
    again.maps["m"].registers[0].fields[0].description = ""
    saved = dumps(again)
    assert all(saved.count(c) == 1 for c in ("# 위", "# 옆", "# 접근"))


def test_comments_survive_a_deep_copy():
    project = loads(SMALL)
    project.maps = copy.deepcopy(project.maps)
    assert dumps(project) == SMALL


# ---- 로드 거부 -----------------------------------------------------------
def test_instances_inside_a_map_are_rejected():
    err = error(ip(field_line('A: { bits: "0", sw: RW }'), maps="    instances: {}\n"))
    assert (err.id, err.line) == ("E-MAP-INST", 13)


def test_duplicate_register_name_is_rejected_with_its_line():
    err = error(ip(registers="      CTRL: { offset: 0, fields: {} }\n" * 2))
    assert (err.id, err.line) == ("E-DUP-NAME", 10)
    assert "이름 중복 CTRL (10줄)" in str(err)


def test_duplicate_field_name_compares_brackets_too():
    line = field_line('"key[0]": { bits: "0", sw: RW }')
    assert error(ip(line * 2)).id == "E-DUP-NAME"
    loads(ip(line + field_line('"key[1]": { bits: "1", sw: RW }')))


def test_registers_at_top_level_are_rejected():
    assert error("ip: chip\nbase: 0\nregisters: {}\n").id == "E-TOP-REG"


def test_map_named_like_the_ip_is_rejected():
    err = error("ip: chip\nbase: 0\nmaps:\n  chip: { size: 4, registers: {} }\n")
    assert (err.id, err.line) == ("E-TOP-DUP", 4)


@pytest.mark.parametrize(
    ("text", "message", "line"),
    [
        ("base: 0\n", "IP 이름 없음", None),
        ("ip: chip\n", "base 없음", None),
        ("ip: chip\nbase: 0\nsettings: {}\n", "settings", 3),
        ("ip: chip\nbase: zero\n", "숫자가 아님", 2),
        ("ip: chip\nbase: -4\n", "음수", 2),
        ("ip: [\n", "YAML", None),
        ("", "비어", None),
        ("- a\n", "이름: 값", 1),
        (ip(field_line('A: { bits: "0" }')), "sw 없음", 12),
        (ip(field_line('A: { bits: "x", sw: RW }')), "비트", 12),
        (ip(field_line('A: { bits: "[7:0", sw: RW }')), "비트", 12),
        ("ip: c\nbase: 0\ninstances:\n  a: { map: m, offset: 0, dim: 0 }\n", "dim", 4),
        (ip(field_line('A: { bits: "0", sw: RW, name: B }')), "name", 12),
        (ip(field_line('A: [{ bits: "0", sw: RW }]')), "reserved", 12),
        (ip(field_line('reserved: { bits: "0", sw: RW }')), "목록", 12),
        (ip(registers="      R: { fields: {} }\n"), "offset 없음", 9),
        (ip(registers="      R: 5\n"), "이름: 값", 9),
    ],
)
def test_malformed_files_are_rejected_with_a_reason(text, message, line):
    err = error(text)
    assert message in err.message
    if line:
        assert err.line == line
