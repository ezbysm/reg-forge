"""편집 화면의 CSV 내보내기와 불러오기(:export, :import)."""

import pytest

from regforge.core import io_table
from regforge.core import project as projects
from regforge.core.io_yaml import dumps
from regforge.tui import commands

SHEET = """\
Identifier,Type,Offset,Position,Access,Description
uart0,addressmap,0x1000,,,
CTRL,register,0x0,,,제어
EN,configuration,,[0],RW,
uart1,addressmap,0x2000,,,
CTRL,register,0x0,,,제어
EN,configuration,,[0],RW,
"""


@pytest.fixture
def folder(ip_file):
    (ip_file.parent / "chip.csv").write_text(SHEET, encoding="utf-8")
    return ip_file.parent


async def edit(d):
    await d.go("uart0#CTRL.EN", "SW")
    await d.press("c", "RO", "<enter>")


def rows_of(path):
    header, *rows = io_table.read_rows(path)
    return [dict(zip(header, r, strict=True)) for r in rows]


# ---- 내보내기 ------------------------------------------------------------
async def test_export_writes_unsaved_edits_next_to_the_ip_file(running, folder):
    async with running() as d:
        await edit(d)
        await d.command("export out.csv")
        assert "out.csv" in d.message and "내보냄" in d.message
        assert d.session.changes == 1  # 내보내기는 저장이 아니다
    assert next(r for r in rows_of(folder / "out.csv") if r["Identifier"] == "EN")["Access"] == "RO"


async def test_export_overwrites_only_when_forced(running, folder):
    async with running() as d:
        await d.command("export chip.csv")
        assert "이미 있는 파일" in d.message and ":export!" in d.message
        assert (folder / "chip.csv").read_text(encoding="utf-8") == SHEET
        await d.command("export! chip.csv")
        assert "내보냄" in d.message
    assert any(r["Identifier"] == "timer_2" for r in rows_of(folder / "chip.csv"))


@pytest.mark.parametrize("command", ["export", "export!", "import"])
async def test_only_csv_names_are_accepted(running, ip_file, command):
    before = ip_file.read_bytes()
    async with running() as d:
        for rest in ("", " soc_top.reg.yaml", " a b.csv c d", ' "a.csv'):
            await d.command(command + rest)
            assert d.app.message_level == "error" and "내부 오류" not in d.message, rest
    assert ip_file.read_bytes() == before


async def test_export_takes_columns_and_flat_names(running, folder):
    async with running() as d:
        await d.command("export a.csv cols=NAME,SW,OUT")
        assert "내보냄" in d.message
        await d.command('export b.csv flat cols="Load Enable,name"')
        assert "내보냄" in d.message
        await d.command("export m.csv maps")
        assert "내보냄" in d.message
        for wrong in ("cols=NAME,NOPE", "cols=", "colour=1", "flat=1", "cols=NAME cols=SW"):
            await d.command(f"export c.csv {wrong}")
            assert d.app.message_level == "error" and "내부 오류" not in d.message, wrong
            assert len(d.message) <= 70, d.message
        await d.command("export c.html flat")
        assert d.app.message_level == "error" and ".csv" in d.message
    assert list(rows_of(folder / "a.csv")[0]) == ["Identifier", "Access", "Output Port"]
    assert list(rows_of(folder / "b.csv")[0]) == ["Load Enable", "Identifier"]
    tops = [r["Identifier"] for r in rows_of(folder / "m.csv") if r["Type"] == "addressmap"]
    assert tops.count("uart_map") == 1 and "uart0" not in tops
    assert not (folder / "c.csv").exists() and not (folder / "c.html").exists()


async def test_export_writes_an_html_document(running, folder):
    async with running() as d:
        await d.command("export doc.html")
        assert "오류 4개" in d.message and not (folder / "doc.html").exists()
        for path, col, value in (("uart0#FIFO_LVL.RX_LVL", "RESET", "0x10"),
                                 ("i2c0#TIMING.SCL_HI", "BITS", "7:0"),
                                 ("timer[0]#LOAD_B", "OFF", "0x4")):  # fmt: skip
            await d.go(path, col)
            await d.press("c", value, "<enter>")
        await d.command("export doc.html")
        assert "내보냄" in d.message
        assert "0x40010000" in (folder / "doc.html").read_text(encoding="utf-8")
        await d.command("export doc.html")
        assert ":export!" in d.message
        await d.command("import doc.html")
        assert d.app.message_level == "error"


async def test_quoted_and_absolute_paths(running, folder, tmp_path_factory):
    other = tmp_path_factory.mktemp("other") / "a.csv"
    async with running() as d:
        await d.command('export "내 표.csv"')
        await d.command(f"export {other}")
    assert (folder / "내 표.csv").is_file() and other.is_file()


async def test_export_explains_failures(running, folder):
    async with running() as d:
        await d.command("export nowhere/a.csv")
        assert d.app.message_level == "error" and "내부 오류" not in d.message
        d.session.project.top.instances[0].map = "gone"
        await d.command("export a.csv")
        assert "없는 맵" in d.message and "uart0" in d.message
    assert not (folder / "a.csv").exists()


# ---- 불러오기 ------------------------------------------------------------
async def test_import_creates_and_opens_a_new_ip(running, ip_file, folder):
    before = ip_file.read_bytes()
    async with running() as d:
        await d.command("import chip.csv")
        project = d.session.project
        assert project.path == (folder / "chip.reg.yaml").resolve()
        assert (project.name, project.top.base) == ("chip", 0)
        assert project.usage() == {"uart0": 2}  # 내용이 같은 맵은 합친다
        assert "chip.reg.yaml" in d.message and d.session.changes == 0
        assert " uart1 " in "\n".join(d.lines())
        await edit(d)
        await d.command("w")
        assert "저장" in d.message
    assert "sw: RO" in (folder / "chip.reg.yaml").read_text(encoding="utf-8")
    assert ip_file.read_bytes() == before


async def test_import_takes_a_name_and_a_base(running, folder):
    async with running() as d:
        await d.command("import chip.csv peri base=0x4000_0000")
        assert d.session.project.top.base == 0x4000_0000
        await d.command("import chip.csv base=zz")
        assert "숫자가 아님" in d.message
        await d.command("import chip.csv odd base=-4")
        assert d.app.message_level == "error" and "내부 오류" not in d.message
    assert not (folder / "odd.reg.yaml").exists()
    assert projects.load(folder / "peri.reg.yaml").name == "peri"


async def test_import_stops_when_something_would_be_lost(running, ip_file):
    (ip_file.parent / "chip.csv").write_text(SHEET, encoding="utf-8")
    before = ip_file.read_bytes()
    async with running() as d:
        await d.command("import chip.csv soc_top")
        assert "이미 있는 파일" in d.message
        await edit(d)
        await d.command("import chip.csv")
        assert "저장하지 않은 변경" in d.message and d.session.changes == 1
    assert ip_file.read_bytes() == before
    assert not (ip_file.parent / "chip.reg.yaml").exists()


async def test_import_of_what_is_not_a_sheet_creates_nothing(running, folder):
    (folder / "bad.csv").write_text("Identifier,SW\nx,RW\n", encoding="utf-8")
    async with running() as d:
        await d.command("import bad.csv")
        assert "Type" in "\n".join(d.app.screen.text_lines)
        await d.press("<esc>")
        assert d.session.project.name == "soc_top"
        await d.command("import missing.csv")
        assert d.app.message_level == "error" and "내부 오류" not in d.message
    assert not (folder / "bad.reg.yaml").exists()


async def test_import_opens_wrong_cells_to_be_fixed(running, folder):
    text = SHEET.replace("0x0,,,제어", "10,,,제어", 1).replace("[0],RW", "[x],R/W", 1)
    (folder / "chip.csv").write_text(text, encoding="utf-8")
    async with running() as d:
        await d.command("import chip.csv")
        assert "오류 3" in d.message and len(d.app.screen_stack) == 1
        await d.go("uart0#CTRL.EN", "BITS")
        assert "[x]" in d.line("EN") and "R/W" in d.line("EN")
        await d.press("c", "0", "<enter>")
        await d.command("set SW=RW")
        await d.go("uart0#CTRL", "OFF")
        await d.press("c", "0x0", "<enter>")
        assert d.session.issues.errors == 0
        await d.command("w")
    assert projects.load(folder / "chip.reg.yaml").maps["uart0"].registers[0].offset == 0


@pytest.mark.parametrize("file", ["uart0.csv", "my-chip.csv"])
async def test_unusable_default_name_tells_how_to_give_one(running, folder, file):
    (folder / file).write_text(SHEET, encoding="utf-8")
    async with running() as d:
        await d.command(f"import {file}")
        if len(d.app.screen_stack) > 1:
            assert "IP 이름을 다르게" in d.app.screen.text_lines[0]
            await d.press("<esc>")
        else:
            assert ":import 파일.csv 이름" in d.message
        await d.command(f"import {file} chip")
        assert d.session.project.name == "chip"


async def test_dropped_values_are_listed(running, folder):
    text = SHEET.replace("uart0,addressmap,0x1000,,,", "uart0,addressmap,0x1000,,RW,")
    (folder / "chip.csv").write_text(text, encoding="utf-8")
    async with running() as d:
        await d.command("import chip.csv")
        assert "2행 Access" in "\n".join(d.app.screen.text_lines)
        assert d.session.project.name == "chip"


async def test_screen_settings_stay_with_their_ip(running, ip_file, folder):
    async with running() as d:
        await d.press("<tab>")  # 문자 단위
        await d.command("import chip.csv")
        assert d.app.ui.ip == "chip" and d.app.ui.unit == "cell"
        await d.command("q")
    async with running() as d:
        assert d.app.ui.ip == "soc_top" and d.app.ui.unit == "char"


async def test_messages_fit_the_status_line(running, folder):
    async with running() as d:
        for text in ("export", "export out.csv", "export out.csv", "import chip.csv soc_top",
                     "import chip.csv"):  # fmt: skip
            await d.command(text)
            assert 0 < len(d.message) <= 70, d.message


async def test_exported_file_can_be_imported(running, folder):
    async with running() as d:
        await d.command("export all.csv")
        await d.command("import all.csv again base=0x40000000")
        first = d.session.project
        assert len(first.maps) == 5 and len(first.top.instances) == 15
        await d.command("export all2.csv")
        await d.command("import all2.csv again2 base=0x40000000")
        assert dumps(d.session.project) == dumps(first).replace("ip: again", "ip: again2")


async def test_tab_completes_the_command_but_not_the_file(running):
    async with running() as d:
        assert commands.complete(d.app, "exp") == "export"
        assert commands.complete(d.app, "import o") == "import o"


async def test_preview_shows_exactly_what_export_writes(running, folder):
    async with running() as d:
        await edit(d)
        await d.command("export out.csv")
        await d.command("csv")
        shown = d.app.screen.text_lines
        assert shown == (folder / "out.csv").read_text(encoding="utf-8").splitlines()
        await d.press("<esc>")
        d.session.project.top.instances[0].map = "gone"
        await d.command("csv")
        assert "없는 맵" in d.message and len(d.app.screen_stack) == 1
