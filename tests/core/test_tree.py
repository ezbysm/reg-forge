from helpers import SMALL, row, small_session

from regforge.core import project as projects
from regforge.core import tree


def names(session):
    return [f"{'  ' * r.depth}{tree.label(r)}" for r in session.rows]


def test_only_the_top_is_open_at_first():
    assert names(small_session()) == [
        "soc_top",
        "  uart0 : uart_map",
        "  uart1 : uart_map",
        "  i2c0 : i2c_map",
        "  dma : dma_map",
        "  dma_ch[0:7] : dma_ch_map",
        "  timer[0:2] : timer_map",
    ]


def test_opening_an_array_shows_elements_then_registers_then_fields():
    session = small_session("timer", "timer[1]", "timer[1]#LOAD")
    shown = names(session)
    start = shown.index("  timer[0:2] : timer_map")
    assert shown[start:] == [
        "  timer[0:2] : timer_map",
        "    timer[0] : timer_map",
        "    timer[1] : timer_map",
        "      LOAD",
        "        VAL",
        "      LOAD_B",
        "    timer[2] : timer_map",
    ]


def test_row_keys():
    session = small_session("uart0", "uart0#INT_EN", "timer")
    uid = row(session, "uart0#INT_EN").reg.uid
    keys = [r.key for r in session.rows]
    assert "soc_top" in keys and "soc_top/uart0" in keys and "soc_top/timer[1]" in keys
    assert f"soc_top/uart0#r{uid}" in keys and f"soc_top/uart0#r{uid}.TX_DONE" in keys
    assert len(set(keys)) == len(keys)


def test_reserved_rows_have_distinct_keys():
    from helpers import fields_ip

    project = fields_ip("reserved:", '  - { bits: "0", sw: RO }', '  - { bits: "8:4", sw: RO }')
    rows = tree.build_rows(project, tree.all_open(project))
    assert [r.key.rpartition(".")[2] for r in rows[-2:]] == ["reserved@0", "reserved@4"]


def test_ancestors():
    assert tree.ancestors("t/a[1]#r5.test[3][4:0]") == ["t", "t/a", "t/a[1]", "t/a[1]#r5"]
    assert tree.ancestors("t/a#r5") == ["t", "t/a"]
    assert tree.ancestors("t") == []


def test_expand_all_and_registers_sorted_by_offset():
    project = projects.load(SMALL)
    project.maps["uart_map"].registers.reverse()
    rows = tree.build_rows(project, tree.all_open(project))
    regs = [r.reg.offset for r in rows if r.kind == "reg" and r.inst.name == "uart0"]
    assert regs == sorted(regs)
    # 최상위 1 + 인스턴스 4 + 배열 2 + 요소 11 + 레지스터와 필드
    per_map = {n: len(m.registers) + sum(len(r.fields) for r in m.registers)
               for n, m in project.maps.items()}  # fmt: skip
    usage = project.usage()
    assert len(rows) == 18 + sum(per_map[n] * usage[n] for n in per_map)


def test_instance_with_a_missing_map_is_a_leaf():
    project = projects.load(SMALL)
    project.top.instances[0].map = "nope"
    rows = tree.build_rows(project, tree.all_open(project))
    assert [r.kind for r in rows if r.inst is project.top.instances[0]] == ["inst"]
