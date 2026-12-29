"""인스턴스가 없는 맵도 표에 보이고 고칠 수 있다."""

import pytest
from helpers import path_of

from regforge.core import project as projects
from regforge.core.io_yaml import dumps

SHEET = """\
Identifier,Type,Offset,Position,Access,Reset Value
uart_map,addressmap,,,,
CTRL,register,0x0,,,
EN,configuration,,[0],RW,0x0
STAT,register,0x4,,,
BUSY,status,,[0],RO,
spi_map,addressmap,,,,
CTRL,register,0x0,,,
EN,configuration,,[0],RW,0x3
"""


@pytest.fixture
def lib(tmp_path):
    (tmp_path / "lib.csv").write_text(SHEET, encoding="utf-8")
    text = "ip: x\nbase: 0\ninstances: {}\nmaps: {}\n"
    (tmp_path / "x.reg.yaml").write_text(text, encoding="utf-8")
    return projects.load(tmp_path / "x.reg.yaml")


async def go_map(d, name):
    d.app.goto_row(next(n for n, r in enumerate(d.session.rows) if r.kind == "map"
                        and r.map.name == name))  # fmt: skip


async def test_a_sheet_without_offsets_can_be_unfolded(running, lib):
    async with running(project=lib) as d:
        await d.command("import lib.csv chip")
        text = "\n".join(d.lines())
        assert "▸ uart_map (배치 안 됨)" in text and "▸ spi_map (배치 안 됨)" in text
        await d.press("zR")
        assert [r.kind for r in d.session.rows] == [
            "top", "map", "reg", "field", "reg", "field", "map", "reg", "field",
        ]  # fmt: skip
        assert len({r.key for r in d.session.rows}) == 9
        assert all(word in "\n".join(d.lines()) for word in ("STAT", "BUSY"))
        await d.press("zM", "j", "<enter>")
        assert [r.kind for r in d.session.rows] == ["top", "map", "reg", "reg", "map"]


async def test_only_addresses_that_exist_are_shown(running, lib):
    async with running(size=(200, 30), project=lib) as d:
        await d.command("import lib.csv chip")
        await d.press("zR")
        await d.command("view 모두")
        for row in d.session.rows[1:]:
            from regforge.core.cells import cell

            assert cell(d.session, row, "ADDR").text == ""
            if row.kind == "map":
                assert [cell(d.session, row, k).text for k in ("OFF", "MAP", "DIM", "STRIDE")] == [
                    ""
                ] * 4
                assert cell(d.session, row, "TYPE").text == "addressmap"


async def test_contents_and_the_map_itself_can_be_edited(running, lib):
    async with running(project=lib) as d:
        await d.command("import lib.csv chip")
        await d.press("zR")
        d.app.goto_row(3)
        await d.command("set SW=RO")
        assert d.session.current.field.sw == "RO"
        await go_map(d, "uart_map")
        count = len(d.session.rows)
        d.app.col = "NAME"
        await d.press("c", "serial", "<enter>")
        assert list(d.session.project.maps) == ["serial", "spi_map"]
        assert len(d.session.rows) == count and d.session.current.map.name == "serial"
        for bad in ("spi_map", "chip", "1x"):
            await d.command(f"set NAME={bad}")
            assert d.app.message_level == "error" and "내부 오류" not in d.message
        await d.command("set SIZE=0x100")
        await d.command("set TITLE=직렬")
        assert (d.session.current.map.size, d.session.current.map.title) == (0x100, "직렬")
        await d.press("o")
        assert len(d.session.project.maps["serial"].registers) == 3
        for key in ("OFF", "DIM", "MAP", "STRIDE"):
            await go_map(d, "serial")
            await d.command(f"set {key}=1")
            assert d.app.message_level == "error" and "내부 오류" not in d.message, key
        while d.session.changes:
            await d.press("u")
        assert list(d.session.project.maps) == ["uart_map", "spi_map"]
        assert dumps(d.session.project) == d.session.project.saved_text


async def test_placing_a_map_turns_it_into_an_instance(running, lib):
    async with running(project=lib) as d:
        await d.command("import lib.csv chip")
        await d.command("inst uart_map uart0")
        assert [r.kind for r in d.session.rows] == ["top", "inst", "map"]
        assert d.here == "uart0"
        await d.press("dd")
        assert [r.kind for r in d.session.rows] == ["top", "map", "map"]
        await d.press("u", "u")
        assert [r.kind for r in d.session.rows] == ["top", "map", "map"]


async def test_deleting_an_unplaced_map(running, lib):
    async with running(project=lib) as d:
        await d.command("import lib.csv chip")
        await d.press("zR")
        await go_map(d, "uart_map")
        await d.press("V", "3j", "d")
        assert "맵 1" in d.message and list(d.session.project.maps) == ["spi_map"]
        assert [r.kind for r in d.session.rows] == ["top", "map", "reg", "field"]
        await d.press("u")
        assert list(d.session.project.maps) == ["uart_map", "spi_map"]
        await go_map(d, "uart_map")
        await d.press(">")
        assert d.app.message_level == "error" and "내부 오류" not in d.message


async def test_problems_find_and_filter_reach_unplaced_maps(running, lib):
    async with running(project=lib) as d:
        await d.command("import lib.csv chip")
        await d.press("]e")
        assert d.session.current.map.name == "uart_map" and "사용되지 않는 맵" in d.message
        await d.press("]e")
        assert d.session.current.map.name == "spi_map"
        await d.press("]e")
        assert path_of(d.session.current).endswith("EN")  # 리셋값 폭 초과
        await d.command("problems")
        await d.press("<enter>")
        assert "화면에 행이 없음" not in d.message
        await d.press("zM", "/")
        d.app.query_one("#command").value = "BUSY"
        await d.press("<enter>")
        assert d.session.current.field.name == "BUSY"
        await d.press("zM")
        for text, count in (("in:uart*", 4), ("BUSY", 4), ("ADDR:0x0", 1), ("MAP:x", 1)):
            await d.command(f"filter {text}")
            assert "내부 오류" not in d.message and len(d.session.rows) == count, text


async def test_an_empty_new_map_is_shown(running, lib):
    async with running(project=lib) as d:
        assert "▸" not in "\n".join(d.lines())
        await d.command("newmap gpio 0x100")
        assert "gpio (배치 안 됨)" in "\n".join(d.lines())
        await go_map(d, "gpio")
        await d.press("o")
        assert d.session.current.kind == "reg"
        await d.press("K")
        await d.command("gen")
        assert "내부 오류" not in d.message


async def test_dropkeys_on_a_map_leaves_the_top_alone(running, lib):
    async with running(project=lib) as d:
        await d.command("newmap gpio 0x100")
        d.session.project.top.extra.append(("a", "1"))
        d.session.project.maps["gpio"].extra.append(("b", "2"))
        await go_map(d, "gpio")
        await d.command("dropkeys")
        assert d.session.project.top.extra and not d.session.project.maps["gpio"].extra
