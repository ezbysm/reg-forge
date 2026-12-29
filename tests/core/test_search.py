import pytest
from helpers import path_of, row, small_session

from regforge.core.io_yaml import dumps
from regforge.core.query import parse_query
from regforge.core.search import (
    CommandError,
    Pattern,
    find,
    op_substitute,
    parse_substitute,
)

COLS = ["NAME", "SW", "DESC"]


def test_smartcase_and_invalid_regex():
    assert Pattern("tx").search("TX_DONE") and not Pattern("Tx").search("TX_DONE")
    assert Pattern("^TX").search("TX_DONE") and not Pattern("^DONE").search("TX_DONE")
    assert Pattern("a[").search("xa[y")
    assert Pattern("TX", ignore_case=True).search("tx")


def test_find_moves_through_folded_rows_and_wraps():
    s = small_session()
    seen = []
    for _ in range(4):
        match = find(s, Pattern("RX_LVL"), COLS, 1)
        s.reveal(match.key)
        seen.append((path_of(s.current), match.col, match.number, match.total, match.wrapped))
    assert seen == [
        ("uart0#FIFO_LVL.RX_LVL", "NAME", 1, 2, False),
        ("uart1#FIFO_LVL.RX_LVL", "NAME", 2, 2, False),
        ("uart0#FIFO_LVL.RX_LVL", "NAME", 1, 2, True),
        ("uart1#FIFO_LVL.RX_LVL", "NAME", 2, 2, False),
    ]
    back = find(s, Pattern("RX_LVL"), COLS, -1)
    assert (back.number, back.wrapped) == (1, False)


def test_find_only_looks_at_given_columns_and_filtered_rows():
    s = small_session()
    assert find(s, Pattern("활성"), ["NAME"], 1) is None
    assert find(s, Pattern("활성"), COLS, 1).total == 2
    s.set_matcher(parse_query(s, "in:uart1"))
    assert find(s, Pattern("활성"), COLS, 1).total == 1


def test_find_exact_cell_value():
    s = small_session()
    assert find(s, Pattern.exact("LOAD"), ["NAME"], 1).total == 3  # LOAD_B는 아니다


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("s/A/B/", (False, "A", "B", "", None)),
        ("%s/A/B/gi NAME,desc", (True, "A", "B", "gi", ["NAME", "DESC"])),
        ("%s#CH0_#CH1_#g NAME", (True, "CH0_", "CH1_", "g", ["NAME"])),
        ("s/A/B", (False, "A", "B", "", None)),
        (r"s/a\/b/c\/d/", (False, "a/b", "c/d", "", None)),
        ("s/A//g", (False, "A", "", "g", None)),
        ("'<,'>s/A/B/", (False, "A", "B", "", None)),
    ],
)
def test_parse_substitute(text, expected):
    s = parse_substitute(text, small_session().project.config.registry)
    assert (s.everywhere, s.find, s.replace, s.flags, s.cols) == expected


@pytest.mark.parametrize(
    ("text", "reason"),
    [("s/A/B/z", "플래그"), ("s/A", "형식"), ("s//B/", "형식"), ("s/A/B/ NOPE", "없는 열: NOPE")],
)
def test_bad_substitute(text, reason):
    with pytest.raises(CommandError, match=reason):
        parse_substitute(text, small_session().project.config.registry)


def substitute(s, text, rows=(), cols=COLS):
    command = parse_substitute(text, s.project.config.registry)
    return s.apply(op_substitute, command, s.all_rows() if command.everywhere else rows, cols)


def test_count_only_changes_nothing():
    s = small_session()
    before = dumps(s.project)
    assert substitute(s, "%s/TX_DONE/TX_FIN/gn NAME").message == "일치 2곳 · 2칸 (바꾸지 않음)"
    assert dumps(s.project) == before


def test_substitute_everywhere_changes_each_definition_once():
    s = small_session()
    before = dumps(s.project)
    result = substitute(s, "%s/TX_DONE/TX_FIN/g NAME")
    assert result.ok == 2
    assert result.message == "바꿈 2칸 · 건너뜀 0 · 전체 · 공유 정의 수정: uart_map → 2곳"
    s.undo()
    assert dumps(s.project) == before


def test_rejected_values_leave_the_data_alone():
    s = small_session()
    before = dumps(s.project)
    result = substitute(s, "%s/RW/XX/g SW")
    assert (result.ok, result.level) == (0, "error") and "허용 값" in result.message
    assert dumps(s.project) == before


def test_groups_first_match_and_case_flag():
    s = small_session("uart0", "uart0#INT_STAT")
    target = [row(s, "uart0#INT_STAT.RX_AVAIL")]
    substitute(s, "s/(RX)_(AVAIL)/$2_$1/ NAME", target)
    assert target[0].field.name == "AVAIL_RX"
    substitute(s, "s/a/B/i NAME", target)
    assert target[0].field.name == "BVAIL_RX"
    substitute(s, "s/[AI]/x/g NAME", target)
    assert target[0].field.name == "BVxxL_RX"
    assert substitute(s, "s/zzz/y/", target).message == "일치하는 칸이 없음"


def test_substitute_everywhere_respects_the_filter():
    s = small_session()
    s.set_matcher(parse_query(s, "FIFO"))
    assert substitute(s, "%s/TX_DONE/TX_FIN/ NAME").message == "일치하는 칸이 없음"
    s.set_matcher(parse_query(s, "INT_EN acc:RW"))
    assert substitute(s, "%s/TX_DONE/TX_FIN/ NAME").ok == 1
