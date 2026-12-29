import pytest
from helpers import path_of, small_session

from regforge.core import ops
from regforge.core.ops import Selection
from regforge.core.query import QueryError, parse_query
from regforge.core.tree import all_open, build_rows


def shown(session, text):
    session.set_matcher(parse_query(session, text))
    return [path_of(r) for r in session.rows]


def test_name_text_ignores_case_and_shows_the_register():
    assert shown(small_session(), "fifo") == ["soc_top", "uart0", "uart0#FIFO_LVL",
                                              "uart1", "uart1#FIFO_LVL"]  # fmt: skip


def test_access_condition_opens_registers_with_only_matching_fields():
    s = small_session()
    s.project.maps["uart_map"].registers[3].fields[1].sw = "RO"
    rows = shown(s, "acc:W1C in:uart0")
    assert rows == ["soc_top", "uart0", "uart0#INT_STAT", "uart0#INT_STAT.TX_DONE",
                    "uart0#INT_STAT.OVR"]  # fmt: skip


def test_conditions_combine_register_and_field():
    rows = shown(small_session(), "INT_EN acc:RW,RO in:uart1")
    assert rows[1:] == ["uart1", "uart1#INT_EN", "uart1#INT_EN.TX_DONE",
                        "uart1#INT_EN.RX_AVAIL", "uart1#INT_EN.OVR"]  # fmt: skip


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        ("TYPE:status in:uart0 FIFO", ["TX_LVL", "RX_LVL"]),
        ("RESET:0x40", ["RX_LVL", "RX_LVL"]),
        ("RESET:64", ["RX_LVL", "RX_LVL"]),
        ("DESC~활성", ["EN", "EN"]),
        ("has:LOAD in:uart0", ["TX_DONE", "RX_AVAIL", "OVR"]),
        ("SW!=RW in:uart0 STATUS", ["TX_FULL", "RX_EMPTY"]),
        ("empty:RESET in:i2c0", []),
    ],
)
def test_column_conditions(text, fields):
    s = small_session()
    s.set_matcher(parse_query(s, text))
    assert [r.field.name for r in s.rows if r.kind == "field"] == fields


def test_register_columns_do_not_open_the_register():
    assert shown(small_session(), "OFF:0x1C in:uart0") == ["soc_top", "uart0", "uart0#INT_EN"]


def test_elements_can_be_named():
    assert shown(small_session(), "in:timer[1] LOAD_B") == [
        "soc_top", "timer", "timer[1]", "timer[1]#LOAD_B",
    ]  # fmt: skip
    assert len(shown(small_session(), "in:timer LOAD_B")) == 2 + 3 * 2


def test_error_and_changed_conditions():
    s = small_session("uart0", "uart0#CTRL")
    assert [p for p in shown(s, "err: in:uart*") if "#" in p] == [
        "uart0#FIFO_LVL", "uart0#FIFO_LVL.RX_LVL", "uart1#FIFO_LVL", "uart1#FIFO_LVL.RX_LVL",
    ]  # fmt: skip
    assert shown(s, "chg:") == ["soc_top"]
    s.set_matcher(None)
    en = next(r for r in s.rows if path_of(r) == "uart0#CTRL.EN")
    s.apply(ops.op_set, Selection([en], ["SW"]), "RO")
    s.apply(ops.op_add, next(r for r in s.rows if path_of(r) == "uart0#STATUS"))
    rows = shown(s, "chg: in:uart0")
    assert rows[2:] == ["uart0#CTRL", "uart0#CTRL.EN", "uart0#NEW_REG"]


def test_clearing_the_filter_restores_the_fold_state():
    s = small_session("uart0")
    before = [r.key for r in s.rows]
    shown(s, "acc:W1C")
    s.set_matcher(None)
    assert [r.key for r in s.rows] == before


@pytest.mark.parametrize("text", ["NOPE:1", "has:NOPE", "empty:", "FOO~x", "FOO!=x"])
def test_unknown_columns_are_errors(text):
    with pytest.raises(QueryError, match="없는 열"):
        parse_query(small_session(), text)


def test_empty_query_is_no_filter():
    assert parse_query(small_session(), "  ") is None


def test_filter_follows_edits_made_while_it_is_on():
    s = small_session()
    s.set_matcher(parse_query(s, "acc:RW in:uart0"))
    en = next(r for r in s.rows if path_of(r) == "uart0#CTRL.EN")
    s.apply(ops.op_set, Selection([en], ["SW"]), "RO")
    assert "uart0#CTRL.EN" not in [path_of(r) for r in s.rows]
    s.apply(ops.op_delete, [r for r in s.rows if path_of(r) == "uart0#CTRL.TX_EN"])
    assert [path_of(r) for r in s.rows][2:5] == [
        "uart0#CTRL", "uart0#CTRL.RX_EN", "uart0#CTRL.PARITY",
    ]  # fmt: skip


def test_changed_filter_is_updated_by_later_edits():
    s = small_session()
    s.set_matcher(parse_query(s, "chg:"))
    en = s.project.maps["uart_map"].registers[0]
    rows = [r for r in build_rows(s.project, all_open(s.project)) if r.reg is en and not r.field]
    s.apply(ops.op_shift, rows, 1)
    assert "uart0#CTRL" in [path_of(r) for r in s.rows]
