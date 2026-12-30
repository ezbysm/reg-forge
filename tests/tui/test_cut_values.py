"""값이 열보다 길 때: 이름과 숫자는 자르지 않고, 나머지는 잘린 자리에 …를 붙인다(9.3)."""

import pytest
from rich.cells import cell_len

from regforge.core import cells
from regforge.core import project as projects
from regforge.core.attrs import BUILTIN

LONG = """\
ip: long_names
addr_width: 40
base: 0x40_0000_0000
instances:
  high_speed_serdes0: { map: high_speed_serdes_map, offset: 0x0001_0000, dim: 2, stride: 0x0002_0000 }
maps:
  high_speed_serdes_map:
    size: 0x0001_1004
    registers:
      RX_EQUALIZER_COEFFICIENT:
        offset: 0x0001_0000
        fields:
          rx_adaptive_eq_coefficient_tap[0][7:0]: { bits: "7:0", sw: RW, attrs: { OUT: "port: o_rx_adaptive_eq_coef[0]" } }
          rx_adaptive_eq_coefficient_tap[1][7:0]: { bits: "15:8", sw: read-write, reset: 0b1010_0101z, attrs: { OUT: "port: o_rx_adaptive_eq_coef[1]" } }
"""  # noqa: E501
WHOLE = "NAME ADDR OFF TYPE MAP SIZE DIM STRIDE BITS W SW RESET VOL RTZ".split()


@pytest.fixture
def long_names(tmp_path):
    def make(name="rx_adaptive_eq_coefficient_tap"):
        path = tmp_path / "long.reg.yaml"
        path.write_text(LONG.replace("rx_adaptive_eq_coefficient_tap", name), encoding="utf-8")
        return projects.load(path)

    return make


def line(d, text):
    return next(x for x in d.lines() if text in x)


def test_columns_that_are_never_cut():
    assert [a.key for a in BUILTIN if a.whole] == WHOLE


@pytest.mark.parametrize("width", [80, 120, 200])
async def test_names_and_numbers_are_shown_whole(running, long_names, width):
    async with running(size=(width, 30), project=long_names()) as d:
        await d.press("zR")
        for view in ("주소", "검증"):
            await d.command(f"view {view}")
            for key in d.app.columns.shown(view):
                d.app.col = key
                d.app.refresh_all()
                slot, lines = d.app.layout.slot(key), d.lines()
                assert slot, f"{key} 열이 화면에 없음"
                for n, row in enumerate(d.session.rows):
                    text = cells.cell(d.session, row, key).text
                    if key in WHOLE:
                        assert text in lines[n + 1], f"{key} 잘림: {lines[n + 1]}"


async def test_a_cut_value_ends_with_a_mark(running, long_names):
    async with running(size=(200, 30), project=long_names()) as d:
        await d.press("zR")
        await d.command("view RTL")
        found = line(d, "tap[0]")
        assert "port: o_rx_ad…" in found and "o_rx_ada" not in found


async def test_wide_letters_are_cut_at_a_whole_letter(running):
    from regforge.tui.grid import fit

    assert fit("가나다라", 8) == "가나다라"
    assert fit("가나다라", 6) == "가나 …" and fit("가나다라", 7) == "가나다…"
    assert fit("abc", 5) == "abc  " and fit("abc", 0) == ""


async def test_name_width_does_not_change_while_scrolling(running, long_names):
    async with running(size=(120, 6), project=long_names()) as d:
        await d.press("zR", "gg")
        first = d.app.layout.slot("NAME").width
        await d.press("G")
        assert d.app.layout.slot("NAME").width == first > 32


@pytest.mark.parametrize("width", [40, 60, 80])
async def test_a_name_longer_than_the_screen_leaves_room_for_the_cursor(running, long_names, width):
    async with running(size=(width, 30), project=long_names("x" * 100)) as d:
        await d.press("zR", "G")
        for view in ("기본", "RTL"):
            await d.command(f"view {view}")
            for key in d.app.columns.shown(view):
                d.app.col = key
                d.app.refresh_all()
                slot = d.app.layout.slot(key)
                assert slot and slot.x + slot.width <= width
            assert any("x…" in x for x in d.lines())


async def test_character_unit_marks_both_cut_ends(running, long_names):
    async with running(size=(200, 30), project=long_names()) as d:
        await d.press("zR")
        await d.command("view RTL")
        d.session.cursor = next(
            n for n, r in enumerate(d.session.rows) if r.field and "tap[0]" in r.field.name
        )
        d.app.col = "OUT"
        d.app.ui.unit = "char"
        value = d.session.current.field.attrs["OUT"]
        for at in range(len(value)):
            d.app.char = at
            d.app.refresh_all()
            slot = d.app.layout.slot("OUT")
            shown = "".join(s.text for s in d.app.grid.render_line(d.session.cursor))
            shown = shown[slot.x : slot.x + slot.width]
            assert cell_len(shown) == slot.width
            body = shown.strip("…")
            assert body in value
            assert shown.startswith("…") == (not value.startswith(body))
            assert shown.endswith("…") == (not value.endswith(body))
            start = value.index(body)
            assert start <= at < start + len(body)


async def test_a_narrow_width_set_by_hand_widens_for_values_that_must_be_whole(running):
    async with running(size=(160, 30)) as d:
        d.app.ui.widths = {"SW": 1, "DESC": 4}
        await d.press("zR")
        assert "W1C" in line(d, "TX_DONE")
