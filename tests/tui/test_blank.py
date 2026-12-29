"""파일 없이 실행한 빈 화면: 로고, :e, :w 이름."""

import pytest
from helpers import SMALL
from rich.cells import cell_len

from regforge import cli
from regforge.core import project as projects
from regforge.tui import splash
from regforge.tui.app import RegForgeApp


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """실행한 폴더. 샘플 IP 파일은 그 위 폴더에 있다."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def screen(d):
    """표 자리에 보이는 (화면 줄 번호, 글자)."""
    app, found = d.app, []
    for widget in (app.header, app.grid):
        for y in range(widget.size.height):
            text = "".join(s.text for s in widget.render_line(y))
            found.append((widget.region.y + y, " " * widget.region.x + text))
    return found


def art(d, mark="█"):
    return [(y, line) for y, line in screen(d) if mark in line]


# ---- 실행 ----------------------------------------------------------------
@pytest.mark.parametrize("args", [[], ["open"]])
def test_starting_without_a_file_opens_a_blank_ip(folder, monkeypatch, args):
    (folder / "regforge.yaml").write_text("jump_each_instance: true\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(RegForgeApp, "run", lambda self: seen.append(self.session.project))
    assert cli.main(args) == 0
    project = seen[0]
    assert (project.path, project.maps, project.top.instances) == (None, {}, [])
    assert project.config.jump_each_instance  # 실행한 폴더의 공용 설정을 쓴다


# ---- 로고 ----------------------------------------------------------------
@pytest.mark.parametrize("size", [(120, 40), (100, 30), (80, 24), (81, 25), (200, 60)])
async def test_logo_is_in_the_exact_center(running, folder, size):
    async with running(size=size, project=projects.blank()) as d:
        width, height = size
        logo = splash.LARGE
        top = (height - len(logo)) // 2
        left = (width - 67) // 2
        lines = dict(screen(d))
        for n, expected in enumerate(logo):
            assert lines[top + n].rstrip() == (" " * left + expected).rstrip()
        text = "\n".join(lines.values())
        assert all(h in text for h in (":e ", ":newmap ", ":import ", ":help", ":q"))
        assert "NAME" not in text and "untitled" not in text
        assert abs((width - left - 67) - left) <= 1


def test_logo_lines_are_well_formed():
    assert max(map(cell_len, splash.LARGE)) == 67 and max(map(cell_len, splash.SMALL)) == 49


async def test_smaller_windows_get_smaller_logos(running, folder):
    async with running(size=(60, 24), project=projects.blank()) as d:
        assert not art(d) and art(d, "┃  R  ┃")
        await d.pilot.resize_terminal(30, 12)
        await d.pilot.pause()
        assert not art(d, "┃") and art(d, "REGFORGE")
        await d.pilot.resize_terminal(120, 40)
        await d.pilot.pause()
        assert len(art(d)) == 5
        await d.pilot.resize_terminal(10, 5)
        await d.pilot.pause()
        assert d.app.is_running


async def test_logo_leaves_and_returns_with_the_first_map(running, folder):
    async with running(project=projects.blank()) as d:
        await d.command("newmap uart 0x100")
        assert not art(d) and "untitled" in "\n".join(d.lines())
        await d.press("u")
        assert art(d)
        await d.press("<ctrl+r>")
        assert not art(d)


async def test_an_opened_empty_ip_shows_the_table(running, folder):
    assert cli.main(["new", "spi.reg.yaml"]) == 0
    async with running(project=projects.load("spi.reg.yaml")) as d:
        assert not art(d) and "spi" in d.lines()[1]


async def test_keys_do_not_edit_what_is_not_shown(running, folder):
    async with running(project=projects.blank()) as d:
        for keys in ("i", "o", "dd", "x", "p", "v", "l", "<tab>", "K", "<ctrl+v>"):
            await d.press(keys)
            assert d.session.changes == 0 and d.app.mode == "normal" and art(d), keys
            assert ":newmap" in d.message or keys == "<ctrl+v>", keys
        await d.pilot.click("Grid", offset=(5, 0))
        await d.press("?")
        assert any(":e " in x for x in d.app.screen.text_lines)


# ---- 저장 ----------------------------------------------------------------
@pytest.mark.parametrize("name", ["chip", "chip.reg.yaml"])
async def test_write_with_a_name_names_the_ip(running, folder, name):
    async with running(project=projects.blank()) as d:
        await d.command("newmap uart 0x100")
        await d.command("inst uart uart0")
        await d.command("set OFF=0x4000")
        await d.command("w")
        assert ":w 이름" in d.message and d.app.message_level == "error"
        await d.command(f"w {name}")
        assert "chip.reg.yaml" in d.message and d.session.changes == 0
        assert "chip" in d.app.top_text() and "chip.reg.yaml" in d.app.top_text()
        await d.press("u")
        assert d.session.project.name == d.session.project.top.name == "chip"
        assert d.session.rows[0].key == "chip" and len(d.session.rows) == 2
        await d.command("w")
        await d.command("w other")
        assert d.app.message_level == "error"
    project = projects.load(folder / "chip.reg.yaml")
    assert project.name == "chip" and project.top.instances[0].offset == 0
    assert [p.name for p in folder.glob("*.reg.yaml")] == ["chip.reg.yaml"]


async def test_undoing_an_edit_of_the_top_keeps_the_new_name(running, folder):
    async with running(project=projects.blank()) as d:
        await d.command("newmap uart 0x100")
        await d.command("set OFF=0x40000000")
        await d.command("w chip")
        await d.press("u", "u")
        assert d.session.project.top.base == 0 and d.session.project.maps == {}
        assert d.session.project.name == d.session.project.top.name == "chip"
        assert not art(d)  # 이름이 있으면 빈 화면이 아니다


async def test_bad_names_are_refused(running, folder):
    (folder / "old.reg.yaml").write_text("keep", encoding="utf-8")
    async with running(project=projects.blank()) as d:
        await d.command("newmap uart 0x100")
        for name in ("old", "1x", "a.yaml", "uart", "no/where", "a b"):
            await d.command(f"w {name}")
            assert d.app.message_level == "error" and "내부 오류" not in d.message, name
            assert d.session.project.path is None and d.session.project.name == "untitled", name
            assert d.session.changes == 1 and len(d.message) <= 70, d.message
    assert (folder / "old.reg.yaml").read_text(encoding="utf-8") == "keep"
    assert [p.name for p in folder.iterdir()] == ["old.reg.yaml"]


async def test_write_quit_with_a_name(running, folder):
    async with running(project=projects.blank()) as d:
        await d.command("newmap uart 0x100")
        await d.command("q")
        assert ":wq 이름" in d.message
        await d.command("wq")
        assert d.app.is_running and ":w 이름" in d.message
        await d.command("wq chip")
    assert projects.load(folder / "chip.reg.yaml").maps.keys() == {"uart"}
    assert [p.name for p in folder.iterdir()] == ["chip.reg.yaml"]


async def test_screen_settings_follow_the_new_name(running, folder):
    async with running(project=projects.blank()) as d:
        await d.command("newmap uart 0x100")
        await d.press("<tab>")
        await d.command("wq chip")
    async with running(project=projects.load(folder / "chip.reg.yaml")) as d:
        assert d.app.ui.unit == "char"


async def test_leaving_a_blank_screen_leaves_no_files(running, folder):
    async with running(project=projects.blank()) as d:
        await d.command("e!")
        assert d.app.message_level == "error" and "내부 오류" not in d.message
        await d.command("q")
    assert list(folder.iterdir()) == []


# ---- 열기 ----------------------------------------------------------------
async def test_edit_opens_a_file(running, ip_file, folder):
    async with running(project=projects.blank()) as d:
        await d.command("e ../soc_top.reg.yaml")
        assert d.session.project.path == ip_file.resolve() and not art(d)
        assert "soc_top.reg.yaml" in d.message and "uart0" in "\n".join(d.lines())
        for bad in ("e", "e nope.reg.yaml", "e a b", 'e "a'):
            await d.command(bad)
            assert d.app.message_level == "error" and "내부 오류" not in d.message, bad
        assert d.session.project.name == "soc_top"


async def test_edit_protects_unsaved_changes(running, ip_file, folder):
    assert cli.main(["new", "spi.reg.yaml"]) == 0
    async with running() as d:
        await d.go("uart0#CTRL.EN", "SW")
        await d.press("c", "RO", "<enter>")
        await d.command("e work/spi.reg.yaml")
        assert "저장하지 않은 변경" in d.message and d.session.project.name == "soc_top"
        await d.command("e! work/spi.reg.yaml")
        assert d.session.project.name == "spi" and d.session.changes == 0
    assert ip_file.read_bytes() == SMALL.read_bytes()


async def test_edit_offers_the_recovery_of_the_opened_file(running, ip_file, folder):
    async with running() as d:
        await d.go("uart0#CTRL.EN", "SW")
        await d.press("c", "RO", "<enter>")
        d.app.autosave()
    async with running(project=projects.blank()) as d:
        await d.command("e ../soc_top.reg.yaml")
        assert "복구" in d.app.screen.question
        await d.press("y")
        assert d.session.changes == 1


async def test_import_works_from_the_blank_screen(running, folder):
    (folder / "chip.csv").write_text(
        "Identifier,Type,Offset,Position,Access\nm,addressmap,0x0,,\nR,register,0x0,,\n"
        "F,configuration,,[0],RW\n",
        encoding="utf-8",
    )
    async with running(project=projects.blank()) as d:
        await d.command("import chip.csv")
        assert d.session.project.name == "chip" and not art(d)
    assert (folder / "chip.reg.yaml").is_file()
