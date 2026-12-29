"""M3: 기본 화면, 접기, 이동, 편집, 저장."""

import pytest
from helpers import SMALL
from rich.cells import cell_len

from regforge.core.sample import make_sample


async def test_first_screen(running):
    async with running() as d:
        lines = d.lines()
        assert "NAME" in lines[0] and "ADDR" in lines[0] and "CHK" in lines[0]
        assert "▾ soc_top" in lines[1] and "0x4000_0000" in lines[1]
        assert "▸ uart0 : uart_map" in lines[2]
        assert "▸ timer[0:2] : timer_map" in lines[7]
        top = d.app.top_text()
        assert "soc_top" in top and "오류 4" in top and "경고 0" in top
        assert d.status.startswith(" NORMAL  셀 ") and "1/7" in d.status


async def test_movement(running):
    async with running() as d:
        await d.press("jj")
        assert d.here == "uart1"
        await d.press("k", "G")
        assert d.here == "timer"
        await d.press("gg", "3j")
        assert d.here == "i2c0"
        await d.press("5G")
        assert d.here == "dma"
        await d.press("<down>", "<up>", "<up>")
        assert d.here == "i2c0"
        await d.press("$")
        assert d.app.col == "CHK"
        await d.press("h", "0")
        assert d.app.col == "NAME"
        await d.press("l")
        assert d.app.col == "ADDR"


async def test_folding(running):
    async with running() as d:
        await d.press("j", "<enter>")
        assert "▾ uart0" in d.line("uart0") and "▸ CTRL" in d.lines()[3]
        await d.press("j", "zo", "j")
        assert d.here == "uart0#CTRL.EN"
        await d.press("zo", "<enter>")
        assert d.here == "uart0#CTRL.EN"
        await d.press("zc")
        assert d.here == "uart0#CTRL" and "▸ CTRL" in d.lines()[3]
        await d.press("zR")
        total = len(d.session.rows)
        assert total > 100 and f"/{total}" in d.status
        await d.press("zM")
        assert len(d.session.rows) == 7 and d.here == "uart0"
        await d.press("za")
        assert len(d.session.rows) == 13


async def test_scrolling_keeps_the_cursor_on_screen(running):
    async with running(size=(120, 16)) as d:
        await d.press("zR", "G")
        assert d.lines()[-1].strip().startswith(str(len(d.session.rows)))
        await d.press("gg")
        assert "soc_top" in d.lines()[1]
        await d.press("<ctrl+d>")
        assert 0 < d.session.cursor < 16
        await d.press("<ctrl+u>")
        assert d.session.cursor == 0


async def test_editing_a_name_in_place_saving_and_undo(running, ip_file):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "NAME")
        await d.press("i")
        editor = d.app.editor
        assert editor.display and editor.value == "EN" and "-- INSERT --" in d.status
        assert editor.region.y == d.app.grid.region.y + d.session.cursor
        await d.press("ABLE", "<enter>")
        assert d.here == "uart0#CTRL.ENABLE" and not editor.display
        assert "변경 1" in d.app.top_text()
        await d.command("w")
        assert "ENABLE:" in ip_file.read_text(encoding="utf-8")
        assert "저장" in d.message and "변경 0" in d.app.top_text()
        await d.press("u")
        assert d.here == "uart0#CTRL.EN" and d.message == "실행 취소: NAME=ENABLE"
        await d.press("<ctrl+r>")
        assert d.here == "uart0#CTRL.ENABLE"


async def test_escape_cancels_an_edit(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "SW")
        await d.press("c", "RO", "<esc>")
        assert d.session.current.field.sw == "RW" and d.message == "편집 취소"
        assert d.app.focused is d.app.grid


async def test_quit_is_refused_with_unsaved_changes(running, ip_file):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "SW")
        await d.press("c", "RO", "<enter>")
        await d.command("q")
        assert d.app.is_running and ":wq" in d.message and ":q!" in d.message
        await d.command("q!")
        assert ip_file.read_bytes() == SMALL.read_bytes()
    assert d.app.return_code == 0


@pytest.mark.parametrize("command", ["foo", "123x"])
async def test_unknown_command(running, command):
    async with running() as d:
        await d.command(command)
        assert d.message == f"모르는 명령: {command} · :help"


async def test_wide_characters_keep_columns_aligned(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "DESC")
        await d.press("zR")
        start = d.lines()[0].index("DESC")
        header = cell_len(d.lines()[0][:start])
        shown = next(x for x in d.lines() if "블록 활성" in x)
        assert cell_len(shown[: shown.index("블록 활성")]) == header
        width = d.app.grid.size.width
        for y in range(d.app.grid.size.height):
            assert d.app.grid.render_line(y).cell_length == width


async def test_long_wide_text_is_cut_to_the_column(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "DESC")
        d.session.current.field.description = "가나다라마바사아자차카타파하" * 5
        d.app.refresh_all()
        for y in range(d.app.grid.size.height):
            assert d.app.grid.render_line(y).cell_length == d.app.grid.size.width


async def test_narrow_screen_scrolls_columns(running):
    async with running(size=(60, 20)) as d:
        assert "›" in d.lines()[0]
        await d.press("$")
        assert d.app.col in d.lines()[0] and "«" in d.lines()[0]
        assert "NAME" in d.lines()[0]


async def test_twenty_thousand_rows_only_draw_what_is_visible(running):
    async with running(project=make_sample()) as d:
        await d.press("zR", "G")
        assert len(d.session.rows) > 19_000
        assert str(len(d.session.rows)) in d.lines()[-1]


async def test_internal_errors_do_not_kill_the_program(running, monkeypatch, ip_file):
    async with running() as d:

        def broken(*_):
            raise RuntimeError("깨짐")

        monkeypatch.setattr(d.app, "do_fold_toggle", broken)
        await d.press("za")
        assert d.app.is_running and "내부 오류" in d.message
        assert "깨짐" in (ip_file.parent / ".regforge/log.txt").read_text(encoding="utf-8")


SNAPSHOTS = {
    "initial": [],
    "expanded": ["z", "R"],
    "rename": ["j", "enter", "j", "enter", "j", "i", "X", "enter"],
    "char_unit": ["j", "enter", "j", "tab", "l", "l"],
    "block": ["j", "enter", "j", "enter", "j", "l", "v", "j", "l"],
}


@pytest.mark.parametrize("name", SNAPSHOTS)
def test_screens(name, snap_compare, ip_file):
    from regforge.core import project as projects
    from regforge.tui.app import RegForgeApp

    app = RegForgeApp(projects.load(ip_file))
    assert snap_compare(app, press=SNAPSHOTS[name], terminal_size=(110, 30))
