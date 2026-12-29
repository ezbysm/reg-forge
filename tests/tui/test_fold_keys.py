"""접기 키(za zo zc zM zR)가 어느 상태에서든 듣는지 확인한다."""

import pytest

from regforge.core import project as projects
from regforge.tui.keyinput import translate

ALL = 117  # 작은 샘플을 모두 펼친 행 수


@pytest.mark.parametrize("select", ["V", "v"])
async def test_fold_keys_work_while_selecting(running, select):
    async with running() as d:
        await d.go("uart1")
        await d.press(select, "j")
        first, last = d.app.row_range()
        chosen = [r.key for r in d.session.rows[first : last + 1]]
        await d.press("zR")
        assert len(d.session.rows) == ALL and d.app.mode != "normal"
        # 선택의 양 끝은 번호가 아니라 원래 행에 남는다
        a, b = d.app.row_range()
        assert [d.session.rows[a].key, d.session.rows[b].key] == [chosen[0], chosen[-1]]
        await d.press("zM")
        assert [r.key for r in d.app.target_rows()] == chosen


async def test_selection_start_moves_to_the_row_that_hides_it(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN")
        await d.press("V", "gg")
        await d.press("zM")
        assert [r.key for r in d.app.target_rows()] == ["soc_top", "soc_top/uart0"]


async def test_enter_still_does_nothing_while_selecting(running):
    async with running() as d:
        await d.go("uart0")
        count = len(d.session.rows)
        await d.press("V", "<enter>")
        assert len(d.session.rows) == count and d.app.mode == "line"


async def test_fold_keys_work_inside_the_property_panel(running):
    async with running() as d:
        await d.go("uart0")
        await d.press("K", "<tab>", "j")
        assert d.app.panel.has_focus
        await d.press("zR")
        assert len(d.session.rows) == ALL and d.app.panel.has_focus
        before = d.app.panel.index
        await d.press("j")
        assert d.app.panel.index == before + 1 and d.here == "uart0"
        await d.press("zc")
        assert len(d.session.rows) < ALL
        await d.press("z", "<esc>", "k")
        assert d.app.pending == "" and d.app.panel.index == before


@pytest.mark.parametrize(
    ("key", "character", "tokens"),
    [
        ("shift+r", None, ["R"]),
        ("shift+R", None, ["R"]),
        ("shift+ㄱ", None, ["R"]),
        ("shift+ㄲ", None, ["R"]),
        ("shift+ㅍ", None, ["V"]),
        ("z", None, ["z"]),
        ("shift+semicolon", None, [":"]),
        ("shift+slash", None, ["?"]),
        ("shift+4", None, ["$"]),
        ("shift+full_stop", None, [">"]),
        ("R", "R", ["R"]),
        ("shift+tab", None, []),
        ("left_shift", None, []),
        ("f1", None, []),
    ],
)
def test_keys_reported_without_a_character(key, character, tokens):
    """Shift를 글자 없이 신호로만 알려 주는 단말."""
    assert translate(key, character) == tokens


async def test_rows_without_children_have_no_fold_mark(running, tmp_path):
    path = tmp_path / "chip.reg.yaml"
    path.write_text(
        "ip: chip\nbase: 0\ninstances:\n  gone: { map: none, offset: 0 }\n"
        "  empty: { map: e, offset: 0x100 }\n  full: { map: m, offset: 0x200 }\nmaps:\n"
        "  e: { size: 4 }\n  m:\n    size: 8\n    registers:\n      BARE: { offset: 0 }\n"
        '      R: { offset: 4, fields: { F: { bits: "0", sw: RW } } }\n',
        encoding="utf-8",
    )
    async with running(project=projects.load(path)) as d:
        assert "▸" in d.line("full")
        await d.press("zR")
        text = "\n".join(d.lines())
        assert "▸" not in text and "BARE" in text and "F " in text and "▾ full" in text
        assert d.line("gone").index("gone") == d.line("full").index("full")
