"""SSH처럼 키가 한꺼번에 몰려 들어와도 순서대로 처리한다."""

from textual import events

NAMES = {
    "\r": "enter",
    "\x1b": "escape",
    ":": "colon",
    "/": "slash",
    " ": "space",
    "\x7f": "backspace",
}


async def burst(d, text):
    """사이에 아무것도 기다리지 않고 키를 모두 보낸다."""
    for char in text:
        printable = char if char.isprintable() else None
        d.app.post_message(events.Key(NAMES.get(char, char), printable))
    for _ in range(3):
        await d.pilot.pause()


async def test_command_typed_at_once(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "SW")
        await burst(d, ":set SW=RO\rj")
        assert d.app.session.project.maps["uart_map"].registers[0].fields[0].sw == "RO"
        assert d.here == "uart0#CTRL.TX_EN"  # Enter 뒤의 j는 표가 받는다


async def test_edits_typed_at_once(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "NAME")
        await burst(d, "iABX\x7fLE\rjcFOO\rjcBAR\x1bk")
        names = [f.name for f in d.session.project.maps["uart_map"].registers[0].fields]
        assert names[:3] == ["ENABLE", "FOO", "RX_EN"] and d.here == "uart0#CTRL.FOO"


async def test_long_text_typed_at_once(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "DESC")
        await d.command("set DESC=")
        await burst(d, "Eabc def\rj")
        field = d.session.project.maps["uart_map"].registers[0].fields[0]
        assert field.description == "abc def" and d.here == "uart0#CTRL.TX_EN"


async def test_find_and_popup_typed_at_once(running):
    async with running() as d:
        await burst(d, "/SCL_LO\rnzMgg")
        assert d.here == "soc_top"
        await d.press("gc")
        await burst(d, "/SW\r \x1bj")
        assert "SW" in d.app.columns.hidden(d.app.view) and d.here == "uart0"
