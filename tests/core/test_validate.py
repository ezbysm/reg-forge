import pytest
from helpers import ERRORS, SMALL, fields_ip

from regforge.core import project as projects
from regforge.core.io_yaml import LoadError, loads
from regforge.core.validate import FIXED_RULES, RULES, groups_of, validate


def ids(project):
    return [i.id for i in validate(project).all]


def test_rule_table_matches_the_spec():
    import re

    spec = (SMALL.parents[3] / "regforge-tui-spec.html").read_text(encoding="utf-8")
    part = spec[spec.index('id="s10-2"') : spec.index('id="s10-3"')]
    table = re.findall(r"<tr>\s*<td>(?:<[^>]+>)?([EW]-[A-Z0-9-]+)", part)
    assert len(table) == 35
    assert set(RULES) == set(table)


@pytest.mark.parametrize("path", sorted(ERRORS.glob("*.yaml")), ids=lambda p: p.name[:-9])
def test_each_rule_has_a_file_that_triggers_only_it(path):
    rule = path.name.removesuffix(".reg.yaml")
    text = path.read_text(encoding="utf-8")
    issues = validate(loads(text)).all
    assert {i.id for i in issues} == {rule}
    assert {i.level for i in issues} == {"error" if rule[0] == "E" else "warning"}


def test_small_sample_has_the_documented_issues():
    project = projects.load(SMALL)
    issues = validate(project)
    assert sorted((i.id, i.path, i.message) for i in issues.all) == [
        ("E-FLD-OVERLAP", "i2c_map/TIMING.SCL_LO", "겹침 SCL_HI"),
        ("E-REG-DUP-ADDR", "timer_map/LOAD", "주소 중복 LOAD_B"),
        ("E-REG-DUP-ADDR", "timer_map/LOAD_B", "주소 중복 LOAD"),
        ("E-RESET-WIDTH", "uart_map/FIFO_LVL.RX_LVL", "리셋값 폭 초과"),
    ]
    assert (issues.errors, issues.warnings) == (4, 0)


CLEAN = {
    "넓은 필드": [
        '"key[15:0]": { bits: "15:0", sw: RW }',
        '"key[31:16]": { bits: "31:16", sw: RW }',
    ],
    "reserved 반복": ["reserved:", '  - { bits: "0", sw: RO }', '  - { bits: "1", sw: RO }'],
    "최대 리셋": ['A: { bits: "31:0", sw: RW, reset: 0xFFFFFFFF }'],
    "LOAD가 있는 입력": ['A: { bits: "0", sw: RW, attrs: { IN: "port:", LOAD: "port:" } }'],
    "읽기 전용 입력": ['A: { bits: "0", sw: RO, attrs: { IN: "port:" } }'],
    "참조": ['A: { bits: "0", sw: RO, attrs: { IN: "field: R.B" } }', 'B: { bits: "1", sw: RW }'],
    "전체 참조": [
        'A: { bits: "8", sw: RO, attrs: { IN: "field: key" } }',
        '"key[7:0]": { bits: "7:0", sw: RW }',
    ],
    "override": [
        'A: { bits: "4:0", sw: RW, attrs: { OVR_EN: "field: R.B", OVR_VAL: "port: v[4:0]" } }',
        'B: { bits: "5", sw: RW }',
    ],
    "대소문자": ['A: { bits: "0", type: STATUS, sw: ro, attrs: { VOL: CALCULATE, IN: "PORT:" } }'],
    "대괄호 하나를 고르는 mux": [
        '"t[0]": { bits: "0", sw: RW, attrs: { MUX: "port: s[0:0]" } }',
        '"t[1]": { bits: "1", sw: RW, attrs: { MUX: "port: s[0:0]" } }',
    ],
}


@pytest.mark.parametrize("lines", CLEAN.values(), ids=CLEAN)
def test_valid_fields_have_no_issue(lines):
    assert ids(fields_ip(*lines)) == []


def array(mux, *missing):
    """test[3][4]~test[0][0] 1비트 필드 20개에서 일부를 뺀다."""
    names = [(n, b) for n in range(4) for b in range(5) if (n, b) not in missing]
    return fields_ip(*(
        f'"test[{n}][{b}]": {{ bits: "{n * 5 + b}", sw: RW, attrs: {{ MUX: "{mux}" }} }}'
        for n, b in names
    ))  # fmt: skip


ONE, TWO = "port: tx_sel[1:0]", "port: tx_sel1[1:0], tx_sel0[2:0]"


@pytest.mark.parametrize(
    ("mux", "missing", "expected"),
    [(ONE, [], []), (TWO, [], []), (ONE, [(3, 4)], ["출력 비트 빠짐 test[3][4]"]),
     (TWO, [(3, 4)], []), (TWO, [(0, 0)], ["선택 번호 0 필드 없음"])],
)  # fmt: skip
def test_array_fields(mux, missing, expected):
    assert [i.message for i in validate(array(mux, *missing)).all] == expected


def test_one_bit_fields_and_a_range_mean_the_same():
    lines = [f'"t[{n}][3:0]": {{ bits: "{n * 4 + 3}:{n * 4}", sw: RW, attrs: {{ MUX: "%s" }} }}'
             for n in range(2)]  # fmt: skip
    assert ids(fields_ip(*(x % "port: a[0:0]" for x in lines))) == []
    assert ids(fields_ip(*(x % "port: a[0:0], b[1:0]" for x in lines))) == []


def test_override_width_follows_the_whole_output():
    def key(width):
        attrs = f'{{ OVR_EN: "port: e", OVR_VAL: "port: v[{width - 1}:0]" }}'
        return fields_ip(
            f'"key[7:0]": {{ bits: "7:0", sw: RW, attrs: {attrs} }}',
            f'"key[15:8]": {{ bits: "15:8", sw: RW, attrs: {attrs} }}',
        )

    assert ids(key(16)) == []
    messages = {i.message for i in validate(key(8)).all}
    assert messages == {"OVR_VAL 폭 다름 · 16비트 필요"}


def test_overlapping_slices_are_reported():
    project = fields_ip(
        '"key[7:0]": { bits: "7:0", sw: RW }', '"key[11:4]": { bits: "15:8", sw: RW }'
    )
    assert [i.message for i in validate(project).all] == ["구간 겹침 key[7:4]"]


def test_group_issue_is_reported_once_on_the_first_field():
    issues = validate(array(ONE, (3, 4), (2, 0))).all
    assert [(i.path, i.message) for i in issues] == [
        ("m/R.test[0][0]", "출력 비트 빠짐 test[2][0] 외 1")
    ]


def test_levels_can_be_changed_or_turned_off():
    project = projects.load(SMALL)
    project.config.checks = {"E-REG-DUP-ADDR": "off", "E-FLD-OVERLAP": "warning"}
    issues = validate(project)
    assert (issues.errors, issues.warnings) == (1, 1)


@pytest.mark.parametrize("rule", FIXED_RULES)
def test_rules_for_broken_files_cannot_be_configured(tmp_path, rule):
    (tmp_path / "regforge.yaml").write_text(f"checks: {{ {rule}: off }}\n", encoding="utf-8")
    with pytest.raises(LoadError, match=rule):
        projects.load_config(tmp_path / "regforge.yaml")


def test_unknown_rule_in_checks_is_rejected(tmp_path):
    (tmp_path / "regforge.yaml").write_text("checks: { E-NOPE: off }\n", encoding="utf-8")
    with pytest.raises(LoadError, match="E-NOPE"):
        projects.load_config(tmp_path / "regforge.yaml")


def test_issues_are_found_by_object():
    project = projects.load(SMALL)
    issues = validate(project)
    load = project.maps["timer_map"].registers[0]
    assert [i.message for i in issues.of(load)] == ["주소 중복 LOAD_B"]
    assert issues.of(project.maps["uart_map"].registers[0]) == []
    assert issues.in_map("timer_map") == 2


def test_revalidating_changed_maps_equals_full_validation():
    project = projects.load(SMALL)
    first = validate(project)
    project.maps["timer_map"].registers[1].offset = 4
    partial = validate(project, previous=first, changed={"timer_map"})
    assert [vars(i) for i in partial.all] == [vars(i) for i in validate(project).all]
    assert partial.errors == 2


def test_unread_values_do_not_trigger_other_rules():
    """임시값으로 겹침이나 범위를 따지지 않는다."""
    head = "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\n  b: { map: m, offset: x }\n"
    text = head + (
        "maps:\n  m:\n    size: big\n    registers:\n"
        "      R:\n        offset: 0\n        fields:\n"
        '          A: { bits: "0", sw: RW }\n          "k[3:0]": { bits: "?", sw: RW }\n'
        '      S: { offset: x, fields: { B: { bits: "0", sw: RW } } }\n'
    )
    issues = validate(loads(text))
    assert [(i.id, i.path) for i in issues.all] == [
        ("E-BAD-VALUE", "chip/b"),
        ("E-BAD-VALUE", "m"),
        ("E-BAD-VALUE", "m/R.k[3:0]"),
        ("E-BAD-VALUE", "m/S"),
    ]
    assert issues.unread == 4


def test_declared_columns_check_their_type(tmp_path):
    config = "columns: [{ key: DEPTH, levels: R, type: int }]\n"
    (tmp_path / "regforge.yaml").write_text(config, encoding="utf-8")
    text = (
        "ip: chip\nbase: 0\nmaps:\n"
        "  m: { size: 4, registers: { R: { offset: 0, attrs: { DEPTH: %s } } } }\n"
    )
    loaded = projects.load_config(tmp_path / "regforge.yaml")
    assert "E-VALUE-FORMAT" not in ids(loads(text % "8", loaded))
    assert "E-VALUE-FORMAT" in ids(loads(text % "deep", loaded))


# ---- 여러 비트짜리 배열(MUX 없음) ----------------------------------------
def gear(*members, attrs="{}"):
    """(이름, BITS)들로 만든 필드 줄."""
    return fields_ip(*(f'"{n}": {{ bits: "{b}", sw: RW, attrs: {attrs} }}' for n, b in members))


def test_numbered_fields_of_several_bits_form_an_array():
    project = gear(("tx[0]", "2:0"), ("tx[1]", "5:3"))
    assert ids(project) == []
    group = groups_of(project.maps["m"])["tx"]
    assert (group.element, group.width) == (3, 6)
    assert [n for (n,), *_ in group.bits()] == [0, 1, 2, 3, 4, 5]


def test_one_bit_numbered_fields_are_still_slices():
    project = gear(("k[0]", "0"), ("k[1]", "1"))
    group = groups_of(project.maps["m"])["k"]
    assert ids(project) == [] and (group.element, group.width) == (0, 2)


@pytest.mark.parametrize(
    ("members", "expected"),
    [
        ([("t[0]", "2:0"), ("t[1]", "5:3"), ("t[2]", "9:6")],
         [("E-SLICE-WIDTH", "m/R.t[2]", "배열 폭 다름 · 3비트여야 함")]),
        ([("t[0]", "2:0"), ("t[2]", "5:3")], [("E-SLICE-GAP", "m/R.t[0]", "배열 번호 빠짐 t[1]")]),
        ([("t[1]", "2:0")], [("E-SLICE-GAP", "m/R.t[1]", "배열 번호 빠짐 t[0]")]),
        ([("t[0:0]", "2:0")], [("E-SLICE-WIDTH", "m/R.t[0:0]", "구간과 비트 폭 다름")]),
        ([("t[7:0]", "7:0"), ("t[8]", "10:8")],
         [("E-SLICE-WIDTH", "m/R.t[8]", "구간과 비트 폭 다름")]),
        ([("t[0][2:0]", "2:0")], [("E-ARR-NOMUX", "m/R.t[0][2:0]", "선택 신호 부족")]),
    ],
)  # fmt: skip
def test_mistakes_in_a_numbered_array(members, expected):
    assert [(i.id, i.path, i.message) for i in validate(gear(*members)).all] == expected


def test_a_mux_still_needs_the_bit_range_in_the_name():
    project = gear(("t[0]", "2:0"), ("t[1]", "5:3"), attrs='{ MUX: "port: s[0:0]" }')
    assert ids(project) == ["E-SLICE-WIDTH"] * 2


def test_an_array_is_overridden_and_referenced_as_a_whole():
    attrs = '{ OVR_EN: "port: e", OVR_VAL: "port: v[%d:0]" }'
    members = [("t[0]", "2:0"), ("t[1]", "5:3")]
    assert ids(gear(*members, attrs=attrs % 5)) == []
    assert set(ids(gear(*members, attrs=attrs % 2))) == {"E-OVR-WIDTH"}


def test_members_of_an_array_share_their_port():
    lines = [f'"t[{n}]": {{ bits: "{n * 3 + 2}:{n * 3}", sw: RW, attrs: {{ OUT: "port: {p}" }} }}'
             for n, p in enumerate("ab")]  # fmt: skip
    assert ids(fields_ip(*lines)) == ["E-GROUP-DIFF"]
