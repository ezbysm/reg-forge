"""명령줄에서 위아래 화살표로 전에 쓴 명령을 다시 부른다."""


def line(d):
    return d.app.query_one("#command").value


async def seen(d, *keys):
    """키를 하나 누를 때마다 입력줄에 보이는 글자."""
    found = []
    for key in keys:
        await d.press(key)
        found.append(line(d))
    return found


async def test_arrows_walk_through_earlier_commands(running):
    async with running() as d:
        for text in ("noh", "view RTL", "check"):
            await d.command(text)
        await d.press(":")
        assert await seen(d, "<up>", "<up>", "<up>", "<up>") == ["check", "view RTL", "noh", "noh"]
        assert await seen(d, "<down>", "<down>", "<down>") == ["view RTL", "check", ""]
        assert d.app.prompt == ":"


async def test_a_failed_command_can_be_fixed_and_run_again(running):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "SW")
        await d.command("sett SW=RO")
        assert "모르는 명령" in d.message
        await d.press(":", "<up>")
        assert line(d) == "sett SW=RO"
        assert d.app.command.cursor_position == len("sett SW=RO")
        await d.press("<home>", "<right>", "<right>", "<right>", "<delete>", "<enter>")
        assert d.app.session.project.maps["uart_map"].registers[0].fields[0].sw == "RO"
        await d.press(":")
        assert await seen(d, "<up>", "<up>") == ["set SW=RO", "sett SW=RO"]


async def test_the_unfinished_line_comes_back(running):
    async with running() as d:
        await d.command("check")
        await d.press(":", "view F")
        assert await seen(d, "<up>", "<down>") == ["check", "view F"]


async def test_each_command_line_starts_from_the_latest(running):
    async with running() as d:
        await d.command("noh")
        await d.command("check")
        await d.press(":", "<up>", "<up>", "<esc>", ":")
        assert line(d) == ""
        assert await seen(d, "<up>") == ["check"]


async def test_a_repeated_command_is_kept_once_and_blank_ones_are_not(running):
    async with running() as d:
        for text in ("noh", "check", "noh", "  "):
            await d.command(text)
        await d.press(":")
        assert await seen(d, "<up>", "<up>", "<up>") == ["noh", "check", "check"]


async def test_only_the_last_100_commands_are_kept(running):
    async with running() as d:
        for n in range(1, 102):
            d.app.command.remember(str(n))
        await d.command("102")  # 상한을 넘기는 마지막 하나는 실제로 실행한다
        await d.press(":")
        await d.pilot.press(*["up"] * 100)
        assert line(d) == "3"
        assert await seen(d, "<up>") == ["3"]


async def test_find_and_filter_lines_do_not_mix_with_commands(running):
    async with running() as d:
        await d.command("check")
        await d.press("/", "CTRL", "<enter>")
        await d.press("/", "<up>")
        assert line(d) == ""
        await d.press("<esc>", ":", "<up>")
        assert line(d) == "check"
