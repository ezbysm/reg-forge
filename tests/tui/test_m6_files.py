"""M6: 저장 보호, 미리보기 패널, 생성."""

import os

from regforge.core import autosave
from regforge.core import project as projects


async def edit(d, value="RO"):
    await d.go("uart0#CTRL.EN", "SW")
    await d.press("c", value, "<enter>")


async def test_outside_change_blocks_saving_until_forced(running, ip_file):
    async with running() as d:
        await edit(d)
        ip_file.write_text(ip_file.read_text(encoding="utf-8") + "# 밖에서\n", encoding="utf-8")
        os.utime(ip_file, ns=(1, 1))
        await d.command("w")
        assert ":w!" in d.message and ":e!" in d.message and d.session.changes == 1
        await d.command("w!")
        assert "저장" in d.message and "# 밖에서" not in ip_file.read_text(encoding="utf-8")


async def test_reload_discards_changes(running, ip_file):
    async with running() as d:
        await edit(d)
        ip_file.write_text(
            ip_file.read_text(encoding="utf-8").replace("0x4000_0000", "0x5000_0000"),
            encoding="utf-8",
        )
        await d.command("e!")
        assert d.session.project.top.base == 0x5000_0000 and d.session.changes == 0


async def test_autosave_is_offered_at_the_next_start(running, ip_file):
    async with running() as d:
        await edit(d)
        d.app.autosave()
    async with running() as d:  # 정상 종료하지 않았으므로 임시 저장이 남아 있다
        assert "복구" in d.app.screen.question
        await d.press("y")
        assert d.session.changes == 1 and "복구" in d.message
        await d.command("wq")
    assert 'EN: { bits: "0", sw: RO' in ip_file.read_text(encoding="utf-8")
    assert autosave.find(projects.load(ip_file)) is None


async def test_declining_recovery_discards_it(running, ip_file):
    async with running() as d:
        await edit(d)
        d.app.autosave()
    async with running() as d:
        await d.press("n")
        assert d.session.changes == 0
    async with running() as d:
        assert d.app.focused is d.app.grid


async def test_preview_panels(running):
    async with running() as d:
        await edit(d)
        for command, expected in [
            ("diff", "uart_map · CTRL"), ("w?", "ip: soc_top"), ("csv", "Identifier,Type,Offset"),
            ("gen", "#define UART_CTRL_OFFSET"), ("problems", "E-REG-DUP-ADDR"),
        ]:  # fmt: skip
            await d.command(command)
            assert expected in "\n".join(d.app.screen.text_lines), command
            await d.press("j", "<esc>")
            assert d.app.focused is d.app.grid


async def test_problem_list_jumps_to_the_row(running):
    async with running() as d:
        await d.command("problems")
        lines = d.app.screen.text_lines
        at = next(n for n, x in enumerate(lines) if "SCL_LO" in x)
        await d.press("j" * at, "<enter>")
        assert d.here == "i2c0#TIMING.SCL_LO" and "겹침 SCL_HI" in d.message


async def test_generate_command_explains_what_is_missing(running, ip_file):
    async with running() as d:
        await d.command("gen!")
        assert "오류 4" in d.message
        d.session.project.config.checks = dict.fromkeys(
            ["E-REG-DUP-ADDR", "E-FLD-OVERLAP", "E-RESET-WIDTH"], "off"
        )
        await d.command("gen!")
        assert "outputs" in d.message
        out = {"kind": "c_header", "out": "{map}.h", "per": "map"}
        d.session.project.config.outputs = [out]
        await d.command("gen!")
        assert "5개" in d.message and (ip_file.parent / "uart_map.h").is_file()
