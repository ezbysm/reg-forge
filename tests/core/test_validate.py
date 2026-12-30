import random
from itertools import product
from time import perf_counter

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
    assert len(table) == 39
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


ONE, TWO = "port: tx_sel[1:0]", "port: tx_sel1[1:0], port: tx_sel0[2:0]"


@pytest.mark.parametrize(
    ("mux", "missing", "expected"),
    [(ONE, [], []), (TWO, [], []), (ONE, [(3, 4)], ["출력 비트 빠짐 test[3][4]"]),
     (TWO, [(3, 4)], []), (TWO, [(0, 0)], []),
     (ONE, [(0, b) for b in range(5)], []), (ONE, [(0, 0)], ["출력 비트 빠짐 test[0][0]"])],
)  # fmt: skip
def test_array_fields(mux, missing, expected):
    assert [i.message for i in validate(array(mux, *missing)).all] == expected


def test_one_bit_fields_and_a_range_mean_the_same():
    lines = [f'"t[{n}][3:0]": {{ bits: "{n * 4 + 3}:{n * 4}", sw: RW, attrs: {{ MUX: "%s" }} }}'
             for n in range(2)]  # fmt: skip
    assert ids(fields_ip(*(x % "port: a[0:0]" for x in lines))) == []
    assert ids(fields_ip(*(x % "port: a[0:0], port: b[1:0]" for x in lines))) == []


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
    assert group.shape == (2, 3)
    assert [group.span(f) for _, f in group.members] == [(2, 0), (5, 3)]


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
        ([("t[0][0]", "2:0"), ("t[1][1]", "5:3")],
         [("E-SLICE-GAP", "m/R.t[0][0]", "배열 번호 빠짐 t[0][1] 외 1")]),
        ([("t[0][1:0]", "1:0"), ("t[1][3:0]", "7:4")],
         [("E-SLICE-GAP", "m/R.t[0][1:0]", "구간 빈틈 t[0][3:2]")]),
        ([("t[0][0][1:0]", "1:0"), ("t[1][1:0]", "3:2"), ("t[0][1][1:0]", "5:4")],
         [("E-GROUP-DIFF", "m/R.t[0][0][1:0]", "대괄호 수 다름 t[1][1:0]")]),
    ],
)  # fmt: skip
def test_mistakes_in_a_numbered_array(members, expected):
    assert [(i.id, i.path, i.message) for i in validate(gear(*members)).all] == expected


SHAPES = [
    # (번호들의 크기, 구간, 폭, 선택 신호 폭들) → 출력 포트의 모양
    ((2,), "", 3, (), (2, 3)),
    ((2, 3), "", 3, (), (2, 3, 3)),
    ((2, 3), "[2:0]", 3, (), (2, 3, 3)),
    ((2, 2, 2), "", 2, (), (2, 2, 2, 2)),
    ((2, 3), "", 1, (), (2, 3)),
    ((2, 2, 3), "", 1, (), (2, 2, 3)),
    ((2, 3), "[2:0]", 3, (2,), (2, 3)),
    ((2, 3), "", 3, (2,), (2, 3)),
    ((2, 3), "", 3, (1, 2), (3,)),
    ((2, 2, 2), "", 3, (1,), (2, 2, 3)),
    ((2, 2, 3), "", 1, (1,), (2, 3)),  # 1비트면 마지막 번호는 비트다
    ((2, 2, 3), "", 1, (1, 1), (3,)),
    ((2, 2, 3), "", 1, (1, 1, 2), ()),
]


def shaped(sizes, tail, width, selectors, attrs=""):
    names = ["t" + "".join(f"[{i}]" for i in n) + tail for n in product(*map(range, sizes))]
    if selectors:
        attrs += (
            'MUX: "' + ", ".join(f"port: s{i}[{w - 1}:0]" for i, w in enumerate(selectors)) + '"'
        )
    return gear(*((n, f"{i * width + width - 1}:{i * width}") for i, n in enumerate(names)),
                attrs=f"{{ {attrs} }}")  # fmt: skip


@pytest.mark.parametrize("case", SHAPES, ids=str)
def test_numbers_left_by_the_mux_are_port_dimensions(case):
    project = shaped(*case[:4])
    assert ids(project) == []
    assert groups_of(project.maps["m"])["t"].shape == case[4]


def eight(lane, mux, count=8):
    """8비트 필드 test[lane][0], test[lane][1], …"""
    return [(f"test[{lane}][{n}]", mux) for n in range(count)]


def bytes_ip(*fields):
    """8비트 필드들을 레지스터에 네 개씩 채운다."""
    regs = ""
    for n, (name, mux) in enumerate(fields):
        if n % 4 == 0:
            regs += f"      R{n // 4}:\n        offset: {n}\n        fields:\n"
        attrs = f'{{ MUX: "{mux}" }}' if mux else "{}"
        regs += f'          "{name}": {{ bits: "{n % 4 * 8 + 7}:{n % 4 * 8}", sw: RW, '
        regs += f"attrs: {attrs} }}\n"
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        f"    size: 0x100\n    registers:\n{regs}"
    )


TX0, TX1 = "port: tx[0][2:0]", "port: tx[1][2:0]"


@pytest.mark.parametrize(
    "fields",
    [
        eight(0, TX0),
        eight(0, TX0) + eight(1, TX1),
        eight(0, TX1) + eight(1, TX0),  # 선택 신호의 번호와 필드의 번호는 관계없다
        eight(0, TX0) + eight(1, TX0),
        eight(0, TX0) + eight(1, TX1, 5),  # 고르는 번호는 앞 번호마다 달라도 된다
        eight(0, TX0) + eight(1, TX1)[1:],  # 0번이 없어도 된다
        eight(0, "port: a[2:0]") + eight(1, "port: b[3:0]"),
    ],
)
def test_each_leading_number_has_its_own_mux(fields):
    project = bytes_ip(*fields)
    assert ids(project) == []
    group = groups_of(project.maps["m"])["test"]
    assert group.shape == (1 + (len(fields) > 8), 8)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (eight(0, TX0) + eight(1, TX1, 7) + [("test[1][7]", TX0)],
         ("E-GROUP-DIFF", "test[1][0]", "묶음 값 다름 MUX")),
        (eight(0, TX0, 7) + [("test[0][7]", "")],
         ("E-GROUP-DIFF", "test[0][0]", "묶음 값 다름 MUX")),
        (eight(0, TX0) + eight(1, ""), ("E-GROUP-DIFF", "test[0][0]", "묶음 값 다름 MUX")),
        (eight(0, TX0) + eight(2, TX1), ("E-MUX-GAP", "test[0][0]", "배열 번호 빠짐 test[1]")),
        (eight(0, "port: a[2:0]") + eight(1, "port: b[1:0]"),
         ("E-MUX-WIDTH", "test[1][0]", "선택 신호 폭 부족 · b는 3비트 이상")),
    ],
)  # fmt: skip
def test_mux_mistakes_point_at_the_leading_number(fields, expected):
    rule, name, message = expected
    found = [(i.id, i.path.partition(".")[2], i.message) for i in validate(bytes_ip(*fields)).all]
    assert found == [(rule, name, message)]


def test_one_bit_fields_with_different_muxes_are_still_an_error():
    names = [(a, b) for a in range(2) for b in range(4)]
    muxes = [f'{{ MUX: "port: s{a}[1:0]" }}' for a, _ in names]
    lines = [f'"t[{a}][{b}]": {{ bits: "{a * 4 + b}", sw: RW, attrs: {mux} }}'
             for (a, b), mux in zip(names, muxes, strict=True)]  # fmt: skip
    assert ids(fields_ip(*lines)) == ["E-GROUP-DIFF"]


def test_selector_mistakes_are_found_before_generating():
    narrow = shaped((3, 2), "[2:0]", 3, (1, 1))
    assert [(i.id, i.path, i.message) for i in validate(narrow).all] == [
        ("E-MUX-WIDTH", "m/R.t[0][0][2:0]", "선택 신호 폭 부족 · s0는 2비트 이상")
    ]
    twice = gear(*((f"t[{a}][{b}]", f"{a * 6 + b * 3 + 2}:{a * 6 + b * 3}")
                   for a in range(2) for b in range(2)),
                 attrs='{ MUX: "port: s[0:0], port: s[0:0]" }')  # fmt: skip
    assert [(i.id, i.message) for i in validate(twice).all] == [
        ("E-MUX-DUP", "같은 선택 신호 반복 s")
    ]


@pytest.mark.parametrize(
    "name", ["k[99999999:0]", "t[0][99999999:0]", "t[99999999][0]", "t[99999999]"]
)
@pytest.mark.parametrize("attrs", ["{}", '{ MUX: "port: s[1:0]" }'])
def test_a_huge_number_in_a_name_does_not_stall(name, attrs):
    begin = perf_counter()
    assert validate(gear((name, "2:0"), attrs=attrs)).errors
    assert perf_counter() - begin < 0.5


def test_a_reference_to_a_whole_array_uses_its_full_width():
    def seen(bits):
        attrs = '{ OVR_EN: "port: e", OVR_VAL: "field: t" }'
        names = enumerate(product(range(2), range(2)))
        return fields_ip(
            *(f'"t[{a}][{b}]": {{ bits: "{n * 2 + 1}:{n * 2}", sw: RW }}' for n, (a, b) in names),
            f'S: {{ bits: "{bits}", sw: RW, attrs: {attrs} }}',
        )

    assert ids(seen("23:16")) == []
    assert ids(seen("22:16")) == ["E-OVR-WIDTH"]


def test_an_array_is_overridden_and_referenced_as_a_whole():
    attrs = '{ OVR_EN: "port: e", OVR_VAL: "port: v[%d:0]" }'
    members = [("t[0]", "2:0"), ("t[1]", "5:3")]
    assert ids(gear(*members, attrs=attrs % 5)) == []
    assert set(ids(gear(*members, attrs=attrs % 2))) == {"E-OVR-WIDTH"}


def test_members_of_an_array_share_their_clock():
    lines = [f'"t[{n}]": {{ bits: "{n * 3 + 2}:{n * 3}", sw: RW, attrs: {{ CLK: "port: {p}" }} }}'
             for n, p in enumerate("ab")]  # fmt: skip
    assert ids(fields_ip(*lines)) == ["E-GROUP-DIFF"]


# ---- 배열로 적은 선택 신호 ------------------------------------------------
def lanes(*muxes):
    """MUX마다 1비트 필드 두 개짜리 배열 l0, l1, … 을 하나씩 만든다."""
    return fields_ip(*(
        f'"l{i}[{n}]": {{ bits: "{i * 2 + n}", sw: RW, attrs: {{ MUX: "port: {mux}" }} }}'
        for i, mux in enumerate(muxes)
        for n in range(2)
    ))  # fmt: skip


@pytest.mark.parametrize(
    "muxes",
    [
        ("s[0][2:0]", "s[1][2:0]"),
        ("s[1][2:0]", "s[0][2:0]", "s[1][2:0]"),  # 순서는 상관없고 함께 써도 된다
        ("s[0][0][1:0]", "s[0][1][1:0]", "s[1][0][1:0]", "s[1][1][1:0]"),
        ("s[1:0]", "s[1:0]"),
        ("s[0][0:0]",),
    ],
)
def test_selectors_may_be_elements_of_one_port(muxes):
    assert ids(lanes(*muxes)) == []


@pytest.mark.parametrize(
    ("muxes", "path", "message"),
    [
        (("s[0][2:0]", "s[2][2:0]"), "l0[0]", "선택 신호 빠짐 s[1]"),
        (("s[1][2:0]",), "l0[0]", "선택 신호 빠짐 s[0]"),
        (("s[0][0][1:0]", "s[1][1][1:0]"), "l0[0]", "선택 신호 빠짐 s[0][1] 외 1"),
        (("s[0][2:0]", "s[1][1:0]"), "l1[0]", "선택 신호 모양 다름 s[1][1:0] · 앞은 s[0][2:0]"),
        (("s[0][2:0]", "s[2:0]"), "l1[0]", "선택 신호 모양 다름 s[2:0] · 앞은 s[0][2:0]"),
        (("s[1:0]", "s[2:0]"), "l1[0]", "선택 신호 모양 다름 s[2:0] · 앞은 s[1:0]"),
        (("s[99999999][2:0]",), "l0[0]", "선택 신호 빠짐 s[0] 외 99999998"),
    ],
)
def test_selector_arrays_must_be_complete_and_even(muxes, path, message):
    found = [(i.id, i.path, i.message) for i in validate(lanes(*muxes)).all]
    assert found == [("E-MUX-PORT", f"m/R.{path}", message)]


def test_one_mux_may_use_two_elements_but_not_one_twice():
    def grid(mux):
        names = enumerate(product(range(2), range(3)))
        return gear(*((f"t[{a}][{b}]", f"{n * 2 + 1}:{n * 2}") for n, (a, b) in names),
                    attrs=f'{{ MUX: "port: {mux}" }}')  # fmt: skip

    assert ids(grid("s[0][1:0], port: s[1][1:0]")) == []
    assert ids(grid("s[0][1:0], port: s[0][1:0]")) == ["E-MUX-DUP"]
    assert [(i.id, i.message) for i in validate(grid("s[0][0:0], port: s[1][0:0]")).all] == [
        ("E-MUX-WIDTH", "선택 신호 폭 부족 · s[1]는 2비트 이상")
    ]


def test_a_mistyped_mux_does_not_make_the_other_elements_look_missing():
    assert set(ids(lanes("s[1][2:0]", "s[0][2:0"))) == {"E-VALUE-FORMAT"}


# ---- 같은 레지스터 안의 필드 참조 ----------------------------------------
def two_registers(first, second):
    """레지스터 R과 S의 필드 줄들."""
    body = "".join(
        f"      {name}:\n        offset: {n * 4}\n        fields:\n"
        + "".join(f"          {line}\n" for line in lines)
        for n, (name, lines) in enumerate((("R", first), ("S", second)))
    )
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        f"    size: 0x40\n    registers:\n{body}"
    )


def rw(name, bits, attrs="{}"):
    return f'"{name}": {{ bits: "{bits}", sw: RW, attrs: {attrs} }}'


@pytest.mark.parametrize("key", ["IN", "LOAD"])
@pytest.mark.parametrize("kind", ["field", "field activelow"])
def test_a_field_of_the_same_register_needs_no_register_name(key, kind):
    attrs = {"IN": "port:", key: f"{kind}: B"}
    text = ", ".join(f'{k}: "{v}"' for k, v in attrs.items())
    lines = [f'A: {{ bits: "0", sw: RO, attrs: {{ {text} }} }}', rw("B", "1")]
    assert ids(fields_ip(*lines)) == []


def test_an_override_may_name_fields_of_the_same_register():
    def ip(value):
        attrs = '{ OVR_EN: "field: E", OVR_VAL: "field: V" }'
        return fields_ip(rw("A", "3:0", attrs), rw("E", "4"), rw("V", value))

    assert ids(ip("8:5")) == []
    assert ids(ip("7:5")) == ["E-OVR-WIDTH"]


def test_a_field_of_another_register_still_needs_its_register_name():
    def found(ref):
        line = f'A: {{ bits: "0", sw: RO, attrs: {{ IN: "field: {ref}" }} }}'
        return [(i.id, i.message) for i in validate(two_registers([line], [rw("B", "1")])).all]

    assert found("B") == [("E-REF-NOFIELD", "없는 필드 B")]
    assert found("S.B") == []


def override_by(ref, s_lines, r_lines=()):
    """R.A를 S의 필드로 덮어쓴다."""
    attrs = f'{{ OVR_EN: "field: {ref}", OVR_VAL: "port: v" }}'
    project = two_registers([rw("A", "0", attrs), *r_lines], s_lines)
    return [(i.id, i.path, i.message) for i in validate(project).all]


def test_an_override_may_name_any_field_of_the_map():
    attrs = '{ OVR_EN: "field: E", OVR_VAL: "field: V" }'

    def found(value):
        return ids(two_registers([rw("A", "3:0", attrs)], [rw("E", "0"), rw("V", value)]))

    assert found("7:4") == []
    assert found("6:4") == ["E-OVR-WIDTH"]
    assert override_by("none", [rw("E", "0")]) == [("E-REF-NOFIELD", "m/R.A", "없는 필드 none")]


def test_a_name_used_by_two_registers_needs_its_register_name():
    three = """\
ip: chip
base: 0
instances:
  a: { map: m, offset: 0 }
maps:
  m:
    size: 0x40
    registers:
      R: { offset: 0, fields: { A: { bits: "0", sw: RW, attrs: %s } } }
      S: { offset: 4, fields: { E: { bits: "0", sw: RW } } }
      T: { offset: 8, fields: { E: { bits: "0", sw: RW } } }
"""

    def found(ref):
        project = loads(three % f'{{ OVR_EN: "field: {ref}", OVR_VAL: "port: v" }}')
        return [(i.id, i.path, i.message) for i in validate(project).all]

    assert found("E") == [("E-REF-NOFIELD", "m/R.A", "같은 이름이 둘 이상 E · S.E처럼 적기")]
    assert found("T.E") == []


def test_an_override_looks_in_its_own_register_first():
    assert override_by("E", [rw("E", "1:0")], [rw("E", "1")]) == []  # S.E라면 폭 오류다


def test_a_split_field_keeps_its_short_name():
    """나눠 적은 필드 전체는 이름만으로만 적을 수 있다. 다른 레지스터의 같은 이름보다 앞선다."""
    attrs = '{ OVR_EN: "port: e", OVR_VAL: "field: key" }'
    split = [rw("key[0]", "4"), rw("key[1]", "5")]
    project = two_registers([rw("A", "1:0", attrs), *split], [rw("key", "0")])
    assert ids(project) == []


def test_a_muxed_array_does_not_hide_a_field_with_its_name():
    mux = '{ MUX: "port: s[0:0]" }'
    attrs = '{ OVR_EN: "field: t", OVR_VAL: "port: v" }'
    project = two_registers(
        [rw("A", "0", attrs), rw("t[0]", "2", mux), rw("t[1]", "3", mux)], [rw("t", "0")]
    )
    assert ids(project) == []


def test_members_in_two_registers_may_share_a_field_of_the_map():
    attrs = '{ OVR_EN: "field: E", OVR_VAL: "port: v" }'
    lines = [rw("t[0]", "2:0", attrs), rw("E", "8")], [rw("t[1]", "2:0", attrs)]
    assert ids(two_registers(*lines)) == []


def test_a_short_name_that_means_two_things_is_an_error():
    line = 'A: { bits: "0", sw: RO, attrs: { IN: "field: %s" } }'
    split = [rw("key[0]", "0"), rw("key[1]", "1")]

    def found(ref):
        project = two_registers([line % ref, rw("key", "1")], split)
        return [(i.id, i.path, i.message) for i in validate(project).all]

    assert found("key") == [
        ("E-REF-NOFIELD", "m/R.A", "필드와 묶음의 이름이 같음 key · R.key처럼 적기")
    ]
    assert found("R.key") == []


def test_members_in_two_registers_cannot_share_a_short_name():
    """글자는 같아도 레지스터마다 다른 필드를 가리킨다. 출력 포트는 하나뿐이다."""

    def ip(enable):
        attrs = f'{{ OVR_EN: "field: {enable}", OVR_VAL: "port: v" }}'
        return two_registers([rw("t[0]", "2:0", attrs), rw("E", "8")],
                             [rw("t[1]", "2:0", attrs), rw("E", "8")])  # fmt: skip

    assert [(i.id, i.message) for i in validate(ip("E")).all] == [
        ("E-GROUP-DIFF", "묶음 값 다름 OVR_EN")
    ]
    assert ids(ip("R.E")) == []


def test_members_may_mix_the_short_and_the_full_name():
    lines = [rw("t[0]", "2:0", '{ OVR_EN: "field: E", OVR_VAL: "port: v" }'),
             rw("t[1]", "5:3", '{ OVR_EN: "field: R.E", OVR_VAL: "port: v" }'),
             rw("E", "8")]  # fmt: skip
    assert ids(fields_ip(*lines)) == []


# ---- 비트 구간을 적은 포트 -----------------------------------------------
def pins(key, *members, sw="RO"):
    """(BITS, 포트)마다 필드 하나. key 열에 `port: …`를 적는다."""
    extra = {"LOAD": 'IN: "port:", ', "OVR_VAL": 'OVR_EN: "port: e", '}.get(key, "")
    return fields_ip(*(
        f'F{n}: {{ bits: "{bits}", sw: {sw}, attrs: {{ {extra}{key}: "port: {port}" }} }}'
        for n, (bits, port) in enumerate(members)
    ))  # fmt: skip


@pytest.mark.parametrize(
    ("key", "members"),
    [
        ("OUT", [("3:0", "x[3:0]"), ("7:4", "x[7:4]")]),
        ("OUT", [("3:0", "x[7:4]"), ("7:4", "x[3:0]"), ("8", "x[8]")]),
        ("IN", [("3:0", "x[3:0]"), ("7:4", "x[7:4]")]),
        ("IN", [("7:0", "x[7:0]"), ("11:8", "x[5:2]")]),  # 입력은 같은 비트를 함께 받아도 된다
        ("LOAD", [("3:0", "x[0]"), ("7:4", "x[1:1]"), ("9:8", "x[1]")]),
        ("OVR_VAL", [("3:0", "x[3:0]"), ("7:4", "x[7:4]")]),
        ("OUT", [("3:0", "x[3:0]"), ("7:4", "y[3:0]")]),
    ],
)
def test_bit_ranges_share_one_port(key, members):
    assert ids(pins(key, *members)) == []


@pytest.mark.parametrize(
    ("key", "members", "expected"),
    [
        ("OUT", [("3:0", "x[3:0]"), ("7:4", "x[9:6]")],
         ("E-PORT-BITS", "F0", "포트 비트 빠짐 x[5:4]")),
        ("IN", [("3:0", "x[4:1]")], ("E-PORT-BITS", "F0", "포트 비트 빠짐 x[0]")),
        ("OUT", [("3:0", "x[3:0]"), ("7:4", "x[5:2]")],
         ("E-PORT-BITS", "F1", "포트 비트 겹침 x[3:2]")),
        ("OUT", [("3:0", "x[3:0]"), ("7:4", "x")],
         ("E-PORT-BITS", "F1", "구간 없이 적은 곳이 있음 x · x[3:0]처럼 적기")),
        ("OUT", [("3:0", "x[3:0]"), ("6:4", "x[7:4]")],
         ("E-PORT-WIDTH", "F1", "포트 구간과 폭 다름 x[7:4] · 3비트여야 함")),
        ("LOAD", [("3:0", "x[1:0]")],
         ("E-PORT-WIDTH", "F0", "포트 구간과 폭 다름 x[1:0] · 1비트여야 함")),
        ("OVR_VAL", [("3:0", "x[2:0]")], ("E-OVR-WIDTH", "F0", "OVR_VAL 폭 다름 · 4비트 필요")),
        ("IN", [("3:0", "x[99999999:0]")],
         ("E-PORT-WIDTH", "F0", "포트 구간과 폭 다름 x[99999999:0] · 4비트여야 함")),
    ],
)  # fmt: skip
def test_mistakes_in_port_ranges(key, members, expected):
    found = [(i.id, i.path.partition(".")[2], i.message) for i in validate(pins(key, *members)).all]
    assert found == [expected]


@pytest.mark.parametrize(
    ("key", "members"),
    [
        ("IN", [("7:0", "x[0]"), ("15:8", "x[1]")]),
        ("IN", [("7:0", "x[1]"), ("15:8", "x[0]"), ("23:16", "x[1]")]),  # 입력은 함께 받아도 된다
        ("IN", [("7:0", "x[0]"), ("15:8", "x[1][7:0]")]),  # 구간까지 적은 것과 같다
        ("IN", [("7:0", "x[0]")]),
        ("OUT", [("3:0", "x[0][0]"), ("7:4", "x[0][1]"), ("11:8", "x[1][0]"),
                 ("15:12", "x[1][1]")]),
        ("OUT", [("7:0", "x[1]"), ("11:8", "x[0][3:0]"), ("15:12", "x[0][7:4]")]),
        ("OUT", [("0", "x[0][0]"), ("1", "x[0][1]"), ("2", "x[1][0]"), ("3", "x[1][1]")]),
        ("OVR_VAL", [("7:0", "x[0]"), ("15:8", "x[1]")]),
        ("IN", [("0", "x[0]"), ("1", "x[1]")]),  # 1비트면 전과 같이 비트 번호다
    ],
)  # fmt: skip
def test_numbers_on_a_port_are_elements_of_one_array(key, members):
    assert ids(pins(key, *members)) == []


@pytest.mark.parametrize(
    ("key", "members", "expected"),
    [
        ("IN", [("7:0", "x[0]"), ("15:8", "x[2]")],
         ("E-PORT-BITS", "F0", "포트 번호 빠짐 x[1]")),
        ("IN", [("7:0", "x[3]")], ("E-PORT-BITS", "F0", "포트 번호 빠짐 x[0] 외 2")),
        ("IN", [("7:0", "x[99999999]")],
         ("E-PORT-BITS", "F0", "포트 번호 빠짐 x[0] 외 99999998")),
        ("IN", [("7:0", "x[0]"), ("11:8", "x[1]")],
         ("E-PORT-BITS", "F1", "포트 모양 다름 x[1][3:0] · 앞은 x[0][7:0]")),
        ("IN", [("7:0", "x[0]"), ("15:8", "x[15:8]")],
         ("E-PORT-BITS", "F1", "포트 모양 다름 x[15:8] · 앞은 x[0][7:0]")),
        ("IN", [("7:0", "x[0]"), ("8", "x[1]")],
         ("E-PORT-BITS", "F1", "포트 모양 다름 x[1] · 앞은 x[0][7:0]")),
        ("IN", [("7:0", "x[0]"), ("15:8", "x")],
         ("E-PORT-BITS", "F1", "구간 없이 적은 곳이 있음 x · x[0][7:0]처럼 적기")),
        ("OUT", [("7:0", "x[0]"), ("15:8", "x[0]")],
         ("E-PORT-BITS", "F1", "포트 비트 겹침 x[0][7:0]")),
        ("OUT", [("7:0", "x[0]"), ("11:8", "x[1][7:4]")],
         ("E-PORT-BITS", "F1", "포트 비트 빠짐 x[1][3:0]")),
        ("IN", [("7:0", "x[0][3:0]")],
         ("E-PORT-WIDTH", "F0", "포트 구간과 폭 다름 x[0][3:0] · 8비트여야 함")),
    ],
)  # fmt: skip
def test_mistakes_in_port_arrays(key, members, expected):
    found = [(i.id, i.path.partition(".")[2], i.message) for i in validate(pins(key, *members)).all]
    assert found == [expected]


def test_a_field_with_unreadable_bits_does_not_blame_the_port():
    lines = ['A: { bits: "7:0", sw: RO, attrs: { IN: "port: x[0]" } }',
             'B: { bits: oops, sw: RO, attrs: { IN: "port: x[1]" } }',
             'C: { bits: "31:24", sw: RO, attrs: { IN: "port: x[2]" } }']  # fmt: skip
    assert not {"E-PORT-BITS", "E-PORT-WIDTH"} & set(ids(fields_ip(*lines)))


def test_a_split_field_can_be_one_element_of_a_port():
    """모든 조각에 같은 번호를 적으면 전체가 원소 하나다."""

    def ip(low, high):
        lines = (
            [rw("test[31:0]", "31:0", f'{{ {LOADED}IN: "port: {low}" }}')],
            [rw("test[47:32]", "15:0", f'{{ {LOADED}IN: "port: {high}" }}')],
        )
        return two_registers(*lines)

    assert ids(ip("x[0]", "x[0]")) == []
    assert [i.message for i in validate(ip("x[0]", "x[1]")).all] == [
        "포트 모양 다름 x[1][15:0] · 앞은 x[0][31:0]"
    ]


def test_one_bit_pieces_may_still_take_the_same_bit():
    line = '"t[%d]": { bits: "%d", sw: RO, attrs: { IN: "port: x[0]" } }'
    assert ids(fields_ip(line % (0, 0), line % (1, 1))) == []


def test_inputs_of_different_columns_can_share_a_port():
    line = 'A: { bits: "3:0", sw: RW, attrs: { IN: "port: x[3:0]", LOAD: "port: x[4]" } }'
    assert ids(fields_ip(line)) == []


def test_a_group_uses_its_range_once_and_as_a_whole():
    def ip(port):
        return gear(
            ("t[0]", "2:0"), ("t[1]", "5:3"), ("a", "6"), attrs=f'{{ OUT: "port: {port}" }}'
        )

    split = gear(("t[0]", "2:0"), ("t[1]", "5:3"), attrs='{ OUT: "port: x[5:0]" }')
    assert ids(split) == []
    assert ids(gear(("t[0]", "2:0"), ("t[1]", "5:3"), attrs='{ OUT: "port: x[2:0]" }')) == [
        "E-PORT-BITS"  # 조각마다 폭은 맞지만 출력이 겹친다
    ]
    assert "E-PORT-BITS" not in ids(ip("x"))  # 구간이 하나도 없으면 전과 같다


def test_a_clock_cannot_have_a_range():
    line = 'A: { bits: "0", sw: RW, attrs: { CLK: "port: c[0]" } }'
    assert ids(fields_ip(line)) == ["E-VALUE-FORMAT"]


def test_a_mistyped_port_does_not_make_the_other_bits_look_missing():
    assert ids(pins("OUT", ("3:0", "x[7:4]"), ("7:4", "x[3:0"))) == ["E-VALUE-FORMAT"]


# ---- 조각마다 다른 연결 --------------------------------------------------
def wide(key, low, high, extra=""):
    """test[31:0]은 레지스터 R에, test[47:32]는 S에 있다. key 열에 low, high를 적는다."""

    def line(name, bits, value):
        return rw(name, bits, f'{{ {extra}{key}: "{value}" }}' if value else "{}")

    return two_registers([line("test[31:0]", "31:0", low)], [line("test[47:32]", "15:0", high)])


LOADED = 'LOAD: "port: ld", '


@pytest.mark.parametrize(
    ("key", "low", "high", "extra"),
    [
        ("IN", "port: in[31:0]", "port: in[47:32]", LOADED),
        ("IN", "port: in[47:16]", "port: in[15:0]", LOADED),  # 위치는 달라도 된다
        ("IN", "port: in[31:0]", "port: in[15:0]", LOADED),  # 입력은 함께 받아도 된다
        ("IN", "port: a[31:0]", "port: b[15:0]", LOADED),
        ("IN", "port: a", "port: b", LOADED),
        ("IN", "port: in[31:0]", "number: 3", LOADED),
        ("IN", "port: in[47:0]", "port: in[47:0]", LOADED),  # 모두 전체를 적은 것
        ("IN", "port:", "port:", LOADED),
        ("LOAD", "port: ld[0]", "port: ld[1]", 'IN: "port:", '),
        ("LOAD", "port: ld[0]", "port activelow: other", 'IN: "port:", '),
        ("OUT", "port: out[47:16]", "port: out[15:0]", ""),
        ("OUT", "port: a", "port: b", ""),
    ],
)
def test_pieces_of_a_field_may_connect_differently(key, low, high, extra):
    assert ids(wide(key, low, high, extra)) == []


@pytest.mark.parametrize(
    ("key", "low", "high", "expected"),
    [
        ("IN", "port: in[31:0]", "port: in[40:32]",
         ("E-PORT-WIDTH", "S.test[47:32]", "포트 구간과 폭 다름 in[40:32] · 16비트여야 함")),
        ("IN", "port: in[47:0]", "port: in[47:32]",
         ("E-PORT-WIDTH", "R.test[31:0]", "포트 구간과 폭 다름 in[47:0] · 32비트여야 함")),
        ("IN", "port: in[31:0]", "port: in[48:33]",
         ("E-PORT-BITS", "R.test[31:0]", "포트 비트 빠짐 in[32]")),
        ("IN", "port: in[31:0]", "", ("E-GROUP-DIFF", "R.test[31:0]", "묶음 값 다름 IN")),
        ("OUT", "port: out[31:0]", "port: out[31:16]",
         ("E-PORT-BITS", "S.test[47:32]", "포트 비트 겹침 out[31:16]")),
    ],
)  # fmt: skip
def test_mistakes_when_pieces_connect_differently(key, low, high, expected):
    project = wide(key, low, high, LOADED if key == "IN" else "")
    found = [(i.id, i.path.partition("/")[2], i.message) for i in validate(project).all]
    assert found == [expected]


def test_pieces_with_a_mux_still_share_their_output():
    attrs = '{ MUX: "port: s[0:0]", OUT: "port: %s" }'
    lines = [rw(f"t[{n}]", f"{n * 3 + 2}:{n * 3}", attrs % p) for n, p in enumerate("ab")]
    assert ids(fields_ip(*lines)) == ["E-GROUP-DIFF"]


# ---- 인스턴스의 주소 겹침 ------------------------------------------------
def placed(*instances):
    """크기 0x100인 맵을 (offset, dim, stride)마다 a, b, c … 로 놓은 것에서 겹친다고 나온 것."""
    lines = "".join(
        f"  {name}: {{ map: m, offset: {offset:#x}, dim: {dim}, stride: {stride:#x} }}\n"
        for name, (offset, dim, stride) in zip("abcdef", instances, strict=False)
    )
    project = loads(
        f"ip: chip\nbase: 0\ninstances:\n{lines}maps:\n  m: {{ size: 0x100, registers: {{}} }}\n"
    )
    return {
        i.path.partition("/")[2]: i.message
        for i in validate(project).all
        if i.id == "E-INST-OVERLAP"
    }


@pytest.mark.parametrize(
    "instances",
    [
        [(0, 2, 0x1000), (0x100, 2, 0x1000)],  # 번갈아 놓임
        [(0, 2, 0x1000), (0x100, 2, 0x1000), (0x200, 2, 0x1000)],
        [(0, 2, 0x1000), (0x800, 1, 0)],  # 요소 사이의 빈 곳
        [(0, 2, 0x1000), (0x400, 2, 0)],
        [(0, 2, 0x1000), (0xF00, 1, 0), (0x1100, 1, 0)],  # 요소에 딱 붙음
        [(0, 3, 0x300), (0x100, 4, 0x300)],
        [(0, 0x10_0000, 0x200), (0x100, 0x10_0000, 0x200)],
    ],
)
def test_the_gaps_of_an_instance_array_are_free(instances):
    assert placed(*instances) == {}


@pytest.mark.parametrize(
    ("instances", "names"),
    [
        ([(0, 2, 0x1000), (0x800, 2, 0x800)], {"a": "b", "b": "a"}),
        ([(0, 2, 0x1000), (0xF01, 1, 0)], {"a": "b", "b": "a"}),
        ([(0, 2, 0x1000), (0x10FF, 1, 0)], {"a": "b", "b": "a"}),
        ([(0, 2, 0x1000), (0x100, 1, 0), (0x1000, 1, 0)], {"a": "c", "c": "a"}),
        ([(0, 4, 0x300), (0x100, 2, 0x500)], {"a": "b", "b": "a"}),  # a[2]와 b[1]만
    ],
)
def test_overlapping_elements_name_each_other(instances, names):
    assert placed(*instances) == {name: f"주소 겹침 {other}" for name, other in names.items()}


def test_overlap_matches_every_element_compared_one_by_one():
    rng = random.Random(1)
    for _ in range(500):
        instances = [
            (rng.randrange(0x40) * 0x40, dim, rng.choice([0, 0x100, 0x180, 0x240, 0x800]))
            for dim in (rng.randint(1, 5) for _ in range(3))
        ]
        ranges = {
            name: [offset + n * (stride or 0x100) for n in range(dim)]
            for name, (offset, dim, stride) in zip("abc", instances, strict=True)
        }
        expected = {
            x
            for x, y in product("abc", repeat=2)
            if x != y and any(abs(p - q) < 0x100 for p in ranges[x] for q in ranges[y])
        }
        assert set(placed(*instances)) == expected, instances
