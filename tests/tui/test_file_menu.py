"""`:` 입력줄에서 Tab으로 파일 이름 고르기."""

import unicodedata

import pytest
from helpers import SMALL

from regforge.core import project as projects
from regforge.tui import filemenu


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """alpha, beta와 하위 폴더가 있는 폴더에서 빈 화면으로 시작한다."""
    work = tmp_path / "work"
    (work / "bus/deep").mkdir(parents=True)
    (work / "my dir").mkdir()
    (work / ".hidden").mkdir()
    text = SMALL.read_text(encoding="utf-8")
    for name in ("alpha", "beta", "bus/can", "my dir/x y"):
        (work / f"{name}.reg.yaml").write_text(text, encoding="utf-8")
    for name in ("regforge.yaml", "notes.txt", "table.csv", ".dot.reg.yaml"):
        (work / name).write_text("", encoding="utf-8")
    monkeypatch.chdir(work)
    return work


def value(d):
    return d.app.command.value


async def typed(d, text):
    """`:`를 열고 글자를 친다."""
    await d.press(":")
    d.app.command.value = text
    d.app.command.cursor_position = len(text)


# ---- 고르기 --------------------------------------------------------------
async def test_tab_walks_through_the_files_and_back_to_the_typed_text(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "e ")
        seen = []
        for _ in range(6):
            await d.press("<tab>")
            seen.append(value(d))
        first = ["e alpha.reg.yaml", "e beta.reg.yaml", "e bus/", "e my\\ dir/"]
        assert seen == [*first, "e ", first[0]]
        await d.press("<shift+tab>")
        assert value(d) == "e "
        await d.press("<shift+tab>")
        assert value(d) == first[-1]


async def test_the_menu_takes_the_status_line(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "e ")
        await d.press("<tab>", "<tab>")
        assert "alpha.reg.yaml" in d.status and "my dir/" in d.status and "2/4" in d.status
        assert "NORMAL" not in d.status and "table.csv" not in d.status
        marked = [s for s in d.app.status_bar().spans if str(s.style) == str(filemenu.PICKED)]
        text = d.status
        assert [text[s.start : s.end].strip() for s in marked] == ["beta.reg.yaml"]
        await d.press("x")  # 글자를 치면 목록이 닫힌다
        assert "NORMAL" in d.status
        await d.press("<esc>")
        assert not d.app.prompt


async def test_enter_opens_the_chosen_file(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "e b")
        await d.press("<tab>")
        assert value(d) == "e beta.reg.yaml"
        await d.press("<enter>")
        assert d.session.project.path.name == "beta.reg.yaml"


async def test_a_single_match_is_filled_without_a_menu(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "e al")
        await d.press("<tab>")
        assert value(d) == "e alpha.reg.yaml" and "NORMAL" in d.status
        await d.press("<tab>")
        assert value(d) == "e alpha.reg.yaml"


# ---- 폴더 ----------------------------------------------------------------
async def test_folders_are_entered(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "e bu")
        await d.press("<tab>")
        assert value(d) == "e bus/"
        await d.press("<tab>", "<tab>")
        assert value(d) == "e bus/deep/"
        await d.press("<shift+tab>")
        assert value(d) == "e bus/can.reg.yaml"
        await d.press("<enter>")
        assert d.session.project.path == (folder / "bus/can.reg.yaml").resolve()


@pytest.mark.parametrize("key", ["<enter>", "<down>"])
async def test_a_chosen_folder_is_entered_from_the_menu(running, folder, key):
    async with running(project=projects.blank()) as d:
        await typed(d, "e ")
        await d.press("<tab>", "<tab>", "<tab>")
        assert value(d) == "e bus/"
        await d.press(key)
        assert d.app.prompt == ":" and value(d) == "e bus/can.reg.yaml"


async def test_names_with_spaces_can_be_opened(running, folder):
    async with running(project=projects.blank()) as d:
        for start in ("e my", 'e "my d', "e my\\ d"):
            await typed(d, start)
            await d.press("<tab>", "<tab>")
            assert value(d) == "e my\\ dir/x\\ y.reg.yaml", start
            await d.press("<esc>")
        await typed(d, "e my")
        await d.press("<tab>", "<tab>", "<enter>")
        assert d.session.project.path.name == "x y.reg.yaml"


async def test_paths_are_relative_to_the_open_ip(running, folder):
    async with running(project=projects.load("bus/can.reg.yaml")) as d:
        await typed(d, "e ../al")
        await d.press("<tab>")
        assert value(d) == "e ../alpha.reg.yaml"
        await d.press("<esc>")
        await typed(d, f"e {folder}/be")
        await d.press("<tab>")
        assert value(d) == f"e {folder}/beta.reg.yaml"


async def test_home_folder(running, folder, monkeypatch):
    monkeypatch.setenv("HOME", str(folder))
    async with running(project=projects.blank()) as d:
        await typed(d, "e ~/al")
        await d.press("<tab>")
        assert value(d) == "e ~/alpha.reg.yaml"


# ---- 무엇을 보여 주나 ----------------------------------------------------
@pytest.mark.parametrize(
    ("start", "filled"),
    [("import t", "import table.csv"), ("export! t", "export! table.csv"),
     ("e! al", "e! alpha.reg.yaml"), ("e .", None), ("e .d", "e .dot.reg.yaml"),
     ("e AL", "e alpha.reg.yaml"), ("e ..", "e ../"), ("import table.csv n", "import table.csv n"),
     ("e zzz", "e zzz"), ("e nowhere/x", "e nowhere/x"), ('e "', None)],
)  # fmt: skip
async def test_what_is_offered(running, folder, start, filled):
    async with running(project=projects.blank()) as d:
        await typed(d, start)
        await d.press("<tab>")
        assert "내부 오류" not in d.message
        if filled:
            assert value(d) == filled


async def test_export_offers_html_files_too(running, folder):
    (folder / "zdoc.html").write_text("", encoding="utf-8")
    async with running(project=projects.blank()) as d:
        await typed(d, "export zd")
        await d.press("<tab>")
        assert value(d) == "export zdoc.html"


async def test_nothing_to_offer_is_told(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "e zzz")
        await d.press("<tab>")
        assert "맞는 파일이 없음" in d.message


def test_decomposed_hangul_names_match(folder):
    (folder / unicodedata.normalize("NFD", "한글.reg.yaml")).write_text("", encoding="utf-8")
    found = filemenu.candidates(folder, "한", ".reg.yaml")
    assert [unicodedata.normalize("NFC", f) for f in found] == ["한글.reg.yaml"]
    assert (folder / found[0]).exists()


async def test_a_long_list_keeps_the_choice_visible(running, folder):
    for n in range(40):
        (folder / f"ip_{n:02d}.reg.yaml").write_text("", encoding="utf-8")
    async with running(size=(80, 24), project=projects.blank()) as d:
        await typed(d, "e ip")
        for n in range(40):
            await d.press("<tab>")
            assert f"ip_{n:02d}.reg.yaml" in d.status and len(d.status) <= 80
        assert "40/40" in d.status and "<" in d.status


async def test_other_commands_still_complete_as_before(running, folder):
    async with running(project=projects.blank()) as d:
        await typed(d, "newm")
        await d.press("<tab>")
        assert value(d) == "newmap"
