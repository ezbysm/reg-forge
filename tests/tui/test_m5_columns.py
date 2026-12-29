"""M5: 뷰와 열, 속성 패널, 필터, 찾기, 문제 이동."""

import pytest
from helpers import path_of

from regforge.core import project as projects
from regforge.core.io_yaml import dumps
from regforge.core.query import parse_query
from regforge.core.sample import make_sample


async def test_switching_views(running):
    async with running(size=(220, 40)) as d:
        await d.press("]v")
        assert d.app.view == "주소" and "주소" in d.app.view_text()
        await d.press("[v", "[v")
        assert d.app.view == "모두"
        await d.command("view RTL")
        await d.press("zR")
        assert d.app.view == "RTL" and "LOAD" in d.lines()[0]


async def test_hiding_and_showing_columns(running, ip_file):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "TYPE")
        await d.press("zh")
        assert d.message == "TYPE 숨김 · zs 로 다시 표시"
        assert "⋮1" in d.lines()[0] and "TYPE" not in d.lines()[0]
        assert "숨김 1" in d.app.view_text() and "*" in d.app.view_text()
        await d.press("zh")
        assert "⋮2" in d.lines()[0]
        await d.command("q")
    async with running() as d:
        await d.go("uart0#CTRL.EN", "W")
        assert "TYPE" not in d.lines()[0]  # 다시 열어도 유지
        await d.press("zs")
        assert "TYPE" in d.lines()[0]


async def test_fold_marks_add_up_to_the_hidden_columns(running):
    async with running(size=(200, 30)) as d:
        await d.command("view RTL")
        await d.press("j")
        marks = [int(x[1:]) for x in d.lines()[0].split() if x.startswith("⋮")]
        shown = {s.key for s in d.app.layout.slots if s.key}
        assert sum(marks) == len(d.app.columns.of(d.app.view)) - len(shown)


async def test_empty_columns_fold_and_follow_the_visible_rows(running):
    async with running(size=(160, 30)) as d:
        assert "RESET" not in d.lines()[0]  # 인스턴스만 보일 때 RESET은 모두 비어 있다
        await d.press("zR")
        assert "RESET" in d.lines()[0]


USER_COLUMNS = "version: 1\ncolumns:\n" + "".join(
    f"  - {{ key: USER_{n}, levels: F, type: text, width: 8 }}\n" for n in range(30)
)


async def test_column_popup_with_thirty_user_columns(running, ip_file):
    (ip_file.parent / "regforge.yaml").write_text(USER_COLUMNS, encoding="utf-8")
    async with running(size=(200, 45)) as d:
        await d.go("uart0#CTRL.EN")
        d.app.ui.auto_fold = False
        await d.press("gc")
        popup = d.app.screen
        assert len(popup.items()) == 25 + 30
        await d.press("/", "USER_29", "<enter>")
        assert popup.current_key() == "USER_29"
        await d.press("<space>")
        assert d.app.columns.of("기본")[-1] == "USER_29"
        await d.press("K")
        assert d.app.columns.of("기본")[-2] == "USER_29"
        await d.press("s", "<esc>")
        assert "USER_29" in d.lines()[0]
        await d.command("q")
    async with running(size=(200, 45)) as d:
        assert d.app.columns.of("기본")[-2] == "USER_29"
        await d.press("gc", "/", "SW", "<enter>", "<space>", "<esc>")
        assert " SW " not in d.lines()[0]


async def test_popup_width_auto_fold_and_reset(running):
    async with running(size=(160, 40)) as d:
        await d.go("uart0#CTRL.EN")
        await d.press("gc", "/", "SW", "<enter>", "w", "20", "<enter>")
        assert d.app.ui.widths["SW"] == 20
        await d.press("G", "<space>", "<esc>")  # 마지막 줄은 되돌리기
        assert d.app.ui.widths == {}


async def test_team_view_is_saved_after_confirmation(running, ip_file):
    shared = ip_file.parent / "regforge.yaml"
    shared.write_text(
        "# 우리 팀\nversion: 1\nviews:\n  FW: [NAME, SW]  # 펌웨어\n", encoding="utf-8"
    )
    async with running() as d:
        await d.go("uart0#CTRL.EN")
        await d.press("gc", "/", "W", "<enter>", "<space>", "S", "n")
        assert "기본" not in shared.read_text(encoding="utf-8")
        await d.press("S", "y", "<esc>")
    text = shared.read_text(encoding="utf-8")
    assert "# 우리 팀" in text and "# 펌웨어" in text
    views = projects.load_config(shared).views
    assert "W" not in views["기본"] and views["FW"] == ["NAME", "SW"]


async def test_property_panel(running):
    async with running(size=(140, 40)) as d:
        await d.go("uart0#INT_STAT.TX_DONE")
        await d.press("K")
        text = "\n".join(d.app.panel.lines())
        assert "LOAD" in text and "port:" in text and "STRIDE" not in text
        assert d.app.panel.region.width == 40
        await d.press("j")
        assert "RX_AVAIL" in "\n".join(d.app.panel.lines())
        await d.press("<tab>")
        assert d.app.focused is d.app.panel
        while d.app.panel.current_key() != "LOAD":
            await d.press("j")
        await d.press("H")
        assert "LOAD" in d.lines()[0]
        await d.press("i")
        d.app.editor.value = "port: ld"
        await d.press("<enter>")
        assert d.session.current.field.attrs["LOAD"] == "port: ld"
        await d.press("<esc>", "K")
        assert not d.app.panel.display


async def test_panel_is_an_overlay_on_a_narrow_screen(running):
    async with running(size=(90, 30)) as d:
        await d.press("K")
        assert d.app.grid.region.width == 90 and d.app.panel.region.right == 90
        await d.pilot.resize_terminal(140, 30)
        await d.pilot.pause(0.1)
        assert d.app.grid.region.width == 100 and d.app.panel.region.right == 140


async def test_filter(running):
    async with running() as d:
        await d.press("\\")
        await d.press("acc:W1C", "<enter>")
        d2 = projects.load(d.session.project.path)
        from regforge.core.session import Session

        expected = Session(d2)
        expected.set_matcher(parse_query(expected, "acc:W1C"))
        assert [path_of(r) for r in d.session.rows] == [path_of(r) for r in expected.rows]
        assert "필터 acc:W1C" in d.app.view_text()
        assert f"{len(expected.rows)}행" in d.message
        await d.command("nofilter")
        assert len(d.session.rows) == 7
        await d.command("filter NOPE:1")
        assert "없는 열" in d.message and len(d.session.rows) == 7
        await d.command("f in:uart0")
        assert d.session.rows[-1].inst.name == "uart0"
        await d.press("\\", "<enter>")
        assert len(d.session.rows) == 7


async def test_find_opens_folded_rows_and_wraps(running):
    async with running(project=make_sample()) as d:
        names = [r.name for r in d.session.project.maps["ddrc_map"].registers]
        await d.press("/")
        await d.press(names[1234], "<enter>")
        assert d.session.current.reg.name == names[1234]
        assert d.session.current.inst.name == "ddrc0"
        assert "1/2행" in d.message
        await d.press("n")
        assert d.session.current.inst.name == "ddrc1"
        await d.press("n")
        assert d.session.current.inst.name == "ddrc0" and "처음부터 다시" in d.message
        await d.press("N")
        assert d.session.current.inst.name == "ddrc1"


async def test_find_word_under_cursor_and_highlight(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "NAME")
        await d.press("*")
        assert d.here == "uart0#INT_EN.TX_DONE"
        assert "/TX_DONE" in d.app.view_text()
        await d.command("noh")
        assert "/TX_DONE" not in d.app.view_text()
        await d.press("n")
        assert "찾을 말이 없음" in d.message


async def test_substitute_commands(running):
    async with running() as d:
        before = dumps(d.session.project)
        await d.command("%s/TX_DONE/TX_FIN/gn NAME")
        assert d.message == "일치 2곳 · 2칸 (바꾸지 않음)"
        await d.command("%s/TX_DONE/TX_FIN/g NAME")
        assert dumps(d.session.project).count("TX_FIN") == 2
        await d.press("u")
        assert dumps(d.session.project) == before
        await d.command("%s/RW/XX/g SW")
        assert dumps(d.session.project) == before and "허용 값" in d.message


async def test_substitute_in_a_block_uses_only_its_columns(running):
    async with running() as d:
        await d.go("uart0#INT_EN.TX_DONE", "SW")
        await d.press("v", "j")
        await d.command("s/R/W/")
        regs = {r.name: r for r in d.session.project.maps["uart_map"].registers}
        assert [f.name for f in regs["INT_EN"].fields][:1] == ["TX_DONE"]
        assert "허용 값" in d.message


async def test_jumping_between_issues(running):
    async with running() as d:
        seen = []
        for _ in range(5):
            await d.press("]e")
            seen.append(d.here)
        assert seen == ["uart0#FIFO_LVL.RX_LVL", "i2c0#TIMING.SCL_LO", "timer[0]#LOAD",
                        "timer[0]#LOAD_B", "uart0#FIFO_LVL.RX_LVL"]  # fmt: skip
        assert "리셋값 폭 초과" in d.message
        await d.press("[e")
        assert d.here == "timer[0]#LOAD_B"


@pytest.mark.parametrize("key", ["?"])
async def test_help_lists_every_key(running, key):
    from regforge.tui.keymap import KEYS

    async with running() as d:
        await d.press(key)
        text = "\n".join(d.app.screen.text_lines)
        assert all(k.help in text for k in KEYS)
        await d.press("q")
        assert d.app.focused is d.app.grid
