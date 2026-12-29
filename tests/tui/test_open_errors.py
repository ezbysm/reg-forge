"""오류가 있는 IP 파일을 열어 화면에서 고치기."""

import pytest

from regforge.core import project as projects

TEXT = """\
ip: chip
base: 0x000
instances:
  u0: { map: m, offset: 0x000 }
  u0: { map: m, offset: 0xZZ }
maps:
  m:
    size: 0x40
    registers:
      A:
        offset: 0x000
        fields:
          EN: { bits: "x", sw: RW, rst: 0x0 }
          EN: { bits: "1", sw: RW }
      B:
        offset: here
        fields:
          F: { bits: "0", sw: RW, reset: 0xG }
"""


@pytest.fixture
def broken(tmp_path):
    path = tmp_path / "chip.reg.yaml"
    path.write_text(TEXT, encoding="utf-8")
    return path


def messages(d):
    return {i.message for i in d.session.issues.all if i.level == "error"}


async def fix(d, number, col, value):
    """행 번호로 옮겨 칸 하나를 고친다."""
    d.app.goto_row(number)
    d.app.col = col
    d.app.refresh_all()
    await d.press("c", value, "<enter>")


async def test_a_broken_file_opens_and_can_be_fixed_on_screen(running, broken):
    async with running(size=(160, 40), project=projects.load(broken)) as d:
        assert "읽지 못한 곳 9개" in d.message and len(d.message) <= 70
        await d.press("zR")
        kinds = [(r.kind, r.depth) for r in d.session.rows]
        assert kinds[:7] == [("top", 0), ("inst", 1), ("reg", 2), ("field", 3), ("field", 3),
                             ("reg", 2), ("field", 3)]  # fmt: skip
        assert len({r.key for r in d.session.rows}) == len(d.session.rows)
        text = "\n".join(d.lines())
        assert all(word in text for word in ("0xZZ", "here", "0xG"))

        await fix(d, 3, "BITS", "0")
        await fix(d, 3, "NAME", "GO")
        assert "겹치" not in "".join(messages(d)) and "이름 중복 EN" not in messages(d)
        await d.command("dropkeys")
        assert "1개 지움" in d.message
        await fix(d, 5, "OFF", "0x4")
        await fix(d, 6, "RESET", "1")
        second = next(n for n, r in enumerate(d.session.rows) if r.kind == "inst" and n > 1)
        await fix(d, second, "NAME", "u1")
        await fix(d, second, "OFF", "0x40")
        assert messages(d) == set()
        await d.command("w")
    saved = broken.read_text(encoding="utf-8")
    assert "rst" not in saved and "u1: { map: m, offset: 0x040 }" in saved


async def test_undo_brings_the_wrong_value_back(running, broken):
    async with running(project=projects.load(broken)) as d:
        await d.press("zR")
        before = messages(d)
        await fix(d, 3, "BITS", "0")
        await d.command("dropkeys")
        await d.press("u", "u")
        assert messages(d) == before and d.session.changes == 0
        await d.press("<ctrl+r>")
        assert "형식 오류 BITS" not in messages(d)


async def test_saving_halfway_keeps_the_rest_as_written(running, broken):
    async with running(project=projects.load(broken)) as d:
        await d.press("zR")
        await fix(d, 5, "OFF", "0x4")
        await d.command("w")
    saved = broken.read_text(encoding="utf-8")
    assert all(s in saved for s in ("offset: 0xZZ", 'bits: "x"', "rst: 0x0", "reset: 0xG"))
    assert "here" not in saved


async def test_next_problem_visits_rows_with_the_same_name(running, broken):
    async with running(project=projects.load(broken)) as d:
        seen = []
        for _ in range(8):
            await d.press("]e")
            seen.append(d.session.current.key)
        assert len(set(seen)) >= 6 and any("~2" in key for key in seen)


async def test_renaming_one_of_two_keeps_both_open(running, broken):
    async with running(project=projects.load(broken)) as d:
        await d.press("zR")
        count = len(d.session.rows)
        await fix(d, 7, "NAME", "u1")
        assert len(d.session.rows) == count
        await d.press("u")
        assert len(d.session.rows) == count
        await fix(d, 1, "NAME", "u9")
        assert len(d.session.rows) == count


async def test_wrong_input_does_not_replace_a_wrong_value(running, broken):
    async with running(project=projects.load(broken)) as d:
        await d.press("zR")
        await fix(d, 5, "OFF", "0xYY")
        assert d.session.current.reg.bad == {"OFF": "here"} and d.session.changes == 0
        await d.press("<esc>")
        await d.command("shift 4")
        assert d.app.message_level == "error"
        await d.command("seq 0x8")
        assert d.session.current.reg.offset == 8 and not d.session.current.reg.bad


async def test_a_map_can_be_renamed(running, ip_file):
    async with running() as d:
        await d.go("uart0")
        await d.command("renmap serial")
        assert "uart_map" not in d.session.project.maps and "serial" in d.message
        assert d.session.issues.errors == 4 and d.session.project.usage()["serial"] >= 1
        await d.press("u")
        assert "uart_map" in d.session.project.maps and d.session.issues.errors == 4
        for name in ("timer_map", "soc_top", "1x", "a b", ""):
            await d.command(f"renmap {name}")
            assert d.app.message_level == "error" and "내부 오류" not in d.message, name
        await d.command("dropkeys")
        assert "없음" in d.message


async def test_a_renamed_map_is_an_error_until_saved(running, ip_file):
    path = ip_file.parent / "twice.reg.yaml"
    path.write_text("base: 0\nmaps:\n  m: { size: 4 }\n  m: { size: 8 }\n", encoding="utf-8")
    async with running() as d:
        await d.command("e twice.reg.yaml")
        assert d.session.project.name == "twice" and "읽지 못한 곳 2개" in d.message
        assert d.session.changes == 0
        await d.command("w")
        assert "저장" in d.message and d.session.issues.errors == 0
    assert "m_2:" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(("data", "reason"), [(b"ip: [", "줄"), (b"ip: \xb0\xa1", "UTF-8")])
async def test_what_is_not_yaml_still_says_why(running, ip_file, data, reason):
    (ip_file.parent / "bad.reg.yaml").write_bytes(data)
    async with running() as d:
        await d.command("e bad.reg.yaml")
        assert reason in d.message and d.session.project.name == "soc_top"
