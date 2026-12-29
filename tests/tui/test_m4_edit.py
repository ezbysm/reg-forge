"""M4: 선택, 일괄 편집, 셀/문자 단위, 키 해석."""

import pytest
from textual import events

from regforge.core.io_yaml import dumps

STAT = ("TX_DONE", "RX_AVAIL", "OVR")


def names(d, reg="INT_STAT"):
    regs = {r.name: r for r in d.session.project.maps["uart_map"].registers}
    return [f.name for f in regs[reg].fields]


def fields(d, reg="INT_STAT"):
    regs = {r.name: r for r in d.session.project.maps["uart_map"].registers}
    return regs[reg].fields


async def test_line_selection_and_delete(running):
    async with running() as d:
        await d.go("uart0#CTRL.TX_EN", "SW")
        await d.press("V", "j")
        assert "VISUAL LINE" in d.status and "2행" in d.status
        await d.press("d")
        assert names(d, "CTRL") == ["EN", "PARITY"]
        assert d.message.startswith("삭제: 필드 2") and "NORMAL" in d.status


async def test_block_change_shows_skipped_cells(running):
    async with running() as d:
        await d.go("uart0#INT_STAT", "SW")
        await d.press("<enter>", "<ctrl+v>", "3j", "c", "RO", "<enter>")
        assert [f.sw for f in fields(d)] == ["RO"] * 3
        assert d.message == "적용 3 · 건너뜀 1 · 공유 정의 수정: uart_map → 2곳"


async def test_block_clear_and_single_undo(running):
    async with running() as d:
        for f in fields(d):
            f.description = "설명"
        await d.go("uart0#INT_STAT.TX_DONE", "DESC")
        await d.press("<ctrl+q>", "jj", "d")
        assert [f.description for f in fields(d)] == [""] * 3
        assert d.message.startswith("비움 3칸 · 건너뜀 0")
        await d.press("u")
        assert [f.description for f in fields(d)] == ["설명"] * 3


async def test_block_prefix_with_preview(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "NAME")
        await d.press("v", "jj", "I", "X_")
        assert "-- INSERT --" in d.status and "3행에 적용" in d.status
        assert any("X_RX_AVAIL" in x for x in d.lines())  # 아직 바뀌지 않은 칸의 미리보기
        assert names(d) == list(STAT)
        await d.press("<enter>")
        assert names(d) == ["X_TX_DONE", "X_RX_AVAIL", "X_OVR"]


async def test_block_copy_and_paste(running):
    async with running() as d:
        await d.go("uart0#INT_EN.TX_DONE", "SW")
        await d.go("uart0#INT_STAT.TX_DONE", "SW")
        await d.press("v", "jj", "y")
        assert d.message == "블록 복사 3행 × 1열 · 붙일 칸 맨 위 왼쪽에서 p"
        await d.go("uart0#INT_EN.TX_DONE", "SW")
        await d.press("p")
        assert [f.sw for f in fields(d, "INT_EN")] == ["W1C"] * 3


async def test_character_block_keeps_its_width_over_short_names(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "NAME")
        await d.press("<tab>", "ll", "<ctrl+v>", "4l", "jj")
        assert "문자" in d.status and "3행 × 5글자" in d.status
        await d.press("d")
        assert names(d) == ["TX", "RXL", "OV"]
        assert d.message.startswith("글자 지움 3칸 · 건너뜀 0")


async def test_character_block_change_previews_and_inserts(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "NAME")
        await d.press("<tab>", "v", "l", "jj", "c", "Z")
        assert any("Z_AVAIL" in x for x in d.lines())
        await d.press("<enter>")
        assert names(d) == ["Z_DONE", "Z_AVAIL", "ZR"]
        await d.press("u", "v", "jj", "A", "Q", "<enter>")
        assert names(d) == ["TQX_DONE", "RQX_AVAIL", "OQVR"]


async def test_character_keys(running):
    async with running() as d:
        await d.go("uart0#BAUD_DIV", "NAME")
        await d.press("<tab>", "3l", "x")
        reg = d.session.current.reg
        assert reg.name == "BAU_DIV"
        await d.press("r", "Q")
        assert reg.name == "BAUQDIV"
        await d.press("u", "u", "$", "a", "_X", "<enter>")
        assert reg.name == "BAUD_DIV_X"
        await d.press("0", "i", "Z", "<enter>")
        assert reg.name == "ZBAUD_DIV_X"
        await d.press("0", "3x")
        assert reg.name == "UD_DIV_X"


async def test_character_movement_crosses_cells_and_remembers_position(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "NAME")
        await d.press("<tab>", "$")
        assert d.app.char_at() == 6
        await d.press("jj")
        assert (d.here, d.app.char_at()) == ("uart0#INT_STAT.OVR", 2)
        await d.press("k")
        assert d.app.char_at() == 6
        await d.press("j", "l")
        assert (d.app.col != "NAME", d.app.char_at()) == (True, 0)
        await d.press("h")
        assert (d.app.col, d.app.char_at()) == ("NAME", 2)
        await d.press("w", "b")
        assert (d.app.col, d.app.char_at()) == ("NAME", 0)


async def test_character_copy_and_paste(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "NAME")
        await d.press("<tab>", "v", "l", "jj", "y", "p")
        assert names(d) == ["TTXX_DONE", "RRXX_AVAIL", "OOVVR"]


async def test_editor_covers_its_cell_and_commits_on_outside_click(running):
    async with running() as d:
        await d.go("uart0#INT_STAT.TX_DONE", "SW")
        await d.press("v", "jj", "c", "ro")
        editor, grid = d.app.editor, d.app.grid
        slot = d.app.layout.slot("SW")
        first = d.session.cursor - 2
        assert (editor.region.x + 1, editor.region.y) == (grid.region.x + slot.x,
                                                          grid.region.y + first)  # fmt: skip
        assert d.lines()[first + 2].count("ro") == 1
        await d.pilot.click(grid, offset=(5, 0))
        await d.pilot.pause()
        assert [f.sw for f in fields(d)] == ["RO"] * 3
        assert d.here == "soc_top"


async def test_row_copy_paste_shift_and_repeat(running):
    async with running() as d:
        await d.go("uart0#STATUS", "NAME")
        await d.press("yy", "p")
        assert d.session.current.reg.name == "STATUS_2"
        await d.press("dd", "k")
        await d.go("uart0#FIFO_LVL")
        await d.press("4>")
        assert d.session.current.reg.offset == 0x34
        await d.press(".")
        assert d.session.current.reg.offset == 0x44
        await d.press("<")
        assert d.session.current.reg.offset == 0x40
        await d.press("o")
        assert d.session.current.reg.name == "NEW_REG" and d.app.col == "NAME"


async def test_commands_on_a_selection(running):
    async with running() as d:
        await d.go("uart0#STATUS", "NAME")
        await d.press("V", "j")
        await d.command("seq 0x100 8")
        regs = {r.name: r.offset for r in d.session.project.maps["uart_map"].registers}
        assert (regs["STATUS"], regs["BAUD_DIV"]) == (0x100, 0x108)
        await d.command("shift +0x40")
        await d.command("set OFF=0x200")
        assert d.session.current.reg.offset == 0x200
        await d.command("inst uart_map uart4 @0x5000 dim=2 stride=0x1000")
        inst = d.session.project.top.instances[-1]
        assert (inst.name, inst.offset, inst.dim, inst.stride) == ("uart4", 0x5000, 2, 0x1000)
        await d.command("newmap spi_map 4K")
        assert d.session.project.maps["spi_map"].size == 0x1000


@pytest.mark.parametrize(
    "command", ["set SW", "set NOPE=1", "shift x", "seq", "inst uart_map", "inst uart_map a @zz",
                "inst uart_map a foo=1", "newmap x", "view 없음"],
)  # fmt: skip
async def test_bad_commands_explain_and_change_nothing(running, command):
    async with running() as d:
        before = dumps(d.session.project)
        await d.press("j")
        await d.command(command)
        assert d.message and dumps(d.session.project) == before
        assert "내부 오류" not in d.message


async def test_hangul_keyboard_state(running):
    async with running() as d:
        await d.press("ㅓ", "ㅓ", "ㅏ")
        assert d.here == "uart0"
        await d.press("<ctrl+ㅍ>")
        assert "VISUAL BLOCK" in d.status
        await d.press("<esc>", "ㅋㄲ")
        assert len(d.session.rows) > 100
        await d.press("zM", "gg", "ㅓ", "캐")  # j zo: 조합된 글자로 들어와도 풀어서 읽는다
        assert len(d.session.rows) == 13


async def test_paste_event_starts_a_block_once(running):
    async with running() as d:
        d.app.grid.post_message(events.Paste("아무 글자"))
        await d.pilot.pause()
        assert "VISUAL BLOCK" in d.status
        await d.press("<esc>", "<ctrl+v>")
        d.app.grid.post_message(events.Paste("아무 글자"))
        await d.pilot.pause()
        assert "VISUAL BLOCK" in d.status  # 방금 처리한 Ctrl-v와 같은 입력


async def test_unit_is_remembered(running, ip_file):
    async with running() as d:
        await d.press("<tab>")
        await d.command("q")
    async with running() as d:
        assert "문자" in d.status


async def test_mouse(running):
    async with running() as d:
        await d.pilot.click(d.app.grid, offset=(d.app.layout.slot("ADDR").x + 1, 2))
        assert (d.here, d.app.col) == ("uart1", "ADDR")
        await d.pilot.click(d.app.grid, offset=(6, 1), times=2)
        assert "uart0#CTRL" in [p for p in map(_path, d.session.rows)]


def _path(row):
    from helpers import path_of

    return path_of(row)
