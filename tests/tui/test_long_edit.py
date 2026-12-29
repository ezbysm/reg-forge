"""긴 내용을 고치는 편집 창과 속성 패널의 줄 넘김. TUI 사양 9.7, 9.14."""

import pytest
from helpers import row

from regforge.core.io_yaml import dumps, loads

FIELD = "uart0#CTRL.EN"


def value(d, key="DESC"):
    field = row(d.session, FIELD).field
    return field.description if key == "DESC" else field.attrs.get(key)


def panel_text(d):
    """속성 패널에 실제로 그려진 줄들."""
    panel = d.app.panel
    lines = ["".join(s.text for s in panel.render_line(y)) for y in range(panel.size.height)]
    return [line.rstrip() for line in lines]


async def test_window_opens_with_the_value_and_enter_commits(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.command("set DESC=hello")
        await d.press("E")
        window = d.app.window
        assert window.display and window.has_focus and window.text == "hello"
        assert "DESC" in str(window.border_title) and "-- INSERT --" in d.status
        assert window.region.height > 5 and window.region.width > 60
        await d.press("!", "<enter>")
        assert not window.display and d.app.grid.has_focus
        assert value(d) == "hello!"
        await d.press("u")
        assert value(d) == "hello"


@pytest.mark.parametrize("key", ["<shift+enter>", "<ctrl+j>"])
async def test_line_break_keys(running, key):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.command("set DESC=")
        await d.press("E", "one", key, key, "두 줄", "<enter>")
        assert value(d) == "one\n\n두 줄"
        text = dumps(d.session.project)
        assert dumps(loads(text)) == text
        await d.press("E")
        assert d.app.window.text == "one\n\n두 줄"


async def test_escape_discards(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        before = value(d)
        await d.press("E", "x", "<ctrl+j>", "y", "<esc>")
        assert value(d) == before and d.message == "편집 취소"
        assert not d.app.window.display


async def test_keys_move_inside_the_window_only(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.command("set DESC=")
        cursor = d.session.cursor
        await d.press("E", "ab", "<ctrl+j>", "cd", "<up>", "X", "<home>", "Y", "<tab>", "<enter>")
        assert value(d) == "YabX\ncd" and d.session.cursor == cursor


async def test_leaving_the_window_commits_like_the_cell_editor(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.command("set DESC=")
        await d.press("E", "kept")
        d.app.screen.set_focus(d.app.grid)
        await d.pilot.pause()
        assert value(d) == "kept" and not d.app.window.display


async def test_other_columns_stay_on_one_line(running):
    async with running() as d:
        await d.command("view 문서")
        await d.go(FIELD, "TITLE")
        await d.press("E", "<ctrl+j>", "a", "<ctrl+j>", "b", "<enter>")
        assert row(d.session, FIELD).field.title.endswith("ab")
        await d.press("E")
        assert "줄바꿈" not in str(d.app.window.border_subtitle)
        d.app.window.load_text("a\nb")  # 붙여넣은 줄바꿈
        await d.press("<enter>")
        assert row(d.session, FIELD).field.title == "a b"


async def test_a_wrong_value_is_refused_as_usual(running):
    async with running() as d:
        await d.command("view RTL")
        await d.go(FIELD, "MUX")
        await d.press("E", "port: a", "<enter>")
        assert "형식 오류" in d.message and value(d, "MUX") is None


async def test_uneditable_cells_do_not_open(running):
    async with running() as d:
        await d.go(FIELD, "CHK")
        await d.press("E")
        assert not d.app.window.display and "편집할 수 없는 칸" in d.message


async def test_i_opens_the_window_for_a_value_with_line_breaks(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.command("set DESC=")
        await d.press("E", "a", "<ctrl+j>", "b", "<enter>", "i")
        assert d.app.window.display and not d.app.editor.display
        await d.press("c", "<enter>")
        assert value(d) == "a\nbc"
        await d.press("c", "z", "<enter>")  # 빈 칸에서 시작하면 그 자리에서 고친다
        assert value(d) == "z"


async def test_window_follows_the_screen_size(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.press("E")
        await d.pilot.resize_terminal(50, 14)
        await d.pilot.pause()
        region = d.app.window.region
        assert region.right <= 50 and region.bottom <= 14 and region.x >= 0 and region.y >= 0


async def test_panel_wraps_long_values_and_line_breaks(running):
    async with running() as d:
        await d.go(FIELD, "DESC")
        await d.command("set DESC=")
        long = "가나다라 마바사아 자차카타 파하 abcdefg hijklmn opqrstu"
        await d.press("E", long, "<ctrl+j>", "끝줄", "<enter>", "K")
        text = panel_text(d)
        at = next(n for n, line in enumerate(text) if line.startswith(" DESC "))
        joined = " ".join(line[11:].strip() for line in text[at:])
        assert joined.startswith(long + " 끝줄")
        assert all("␤" not in line and "…" not in line for line in text[at:])
        assert text[at + 1][:11].strip() == ""
        assert not d.app.panel.show_horizontal_scrollbar


async def test_panel_cursor_and_editor_follow_the_wrapped_lines(running):
    async with running() as d:
        await d.go(FIELD)
        await d.command("set TITLE=" + "제목 " * 30)
        await d.press("K", "<tab>")
        panel = d.app.panel
        while panel.current_key() != "DESC":
            before = panel.index
            await d.press("j")
            assert panel.index != before
        await d.press("i")
        assert d.app.editor.display
        line = panel_text(d)[d.app.editor.region.y - panel.region.y]
        assert line.startswith(" DESC ")
        await d.press("<esc>", "E", "창에서", "<enter>")
        assert value(d).endswith("창에서") and panel.has_focus


async def test_a_value_taller_than_the_panel_can_be_scrolled(running):
    async with running(size=(120, 20)) as d:
        await d.go(FIELD, "DESC")
        row(d.session, FIELD).field.description = "\n".join(f"줄{n}" for n in range(60))
        await d.press("K", "<tab>")
        seen = set()
        for _ in range(12):
            seen |= {line[11:].strip() for line in panel_text(d)}
            await d.press("<ctrl+d>")
        assert {f"줄{n}" for n in range(60)} <= seen
        await d.press(*["<ctrl+u>"] * 14)
        assert panel_text(d)[0].startswith("──")
