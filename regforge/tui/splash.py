"""빈 화면의 로고. 여덟 글자가 4비트씩 32비트 레지스터 하나를 이룬다."""

from functools import lru_cache

from rich.cells import cell_len
from rich.color import Color
from rich.segment import Segment
from rich.style import Style
from textual.strip import Strip

from . import theme

LARGE = (
    "31   28 27   24 23    20 19   16 15    12 11    8 7      4 3     0",
    "├─────┤ ├─────┤ ├──────┤ ├─────┤ ├──────┤ ├─────┤ ├──────┤ ├─────┤",
    "██████╗ ███████╗ ██████╗ ███████╗ ██████╗ ██████╗  ██████╗ ███████╗",
    "██╔══██╗██╔════╝██╔════╝ ██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝",
    "██████╔╝█████╗  ██║  ███╗█████╗  ██║   ██║██████╔╝██║  ███╗█████╗",
    "██╔══██╗██╔══╝  ██║   ██║██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝",
    "██║  ██║███████╗╚██████╔╝██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗",
    "╚═╝  ╚═╝╚══════╝ ╚═════╝ ╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝",
)
SMALL = (
    "31    27    23    19    15    11    7     3",
    "┏━━━━━┳━━━━━┳━━━━━┳━━━━━┳━━━━━┳━━━━━┳━━━━━┳━━━━━┓",
    "┃  R  ┃  E  ┃  G  ┃  F  ┃  O  ┃  R  ┃  G  ┃  E  ┃",
    "┗━━━━━┻━━━━━┻━━━━━┻━━━━━┻━━━━━┻━━━━━┻━━━━━┻━━━━━┛",
)
NAME_ONLY = ("REGFORGE",)
HINTS = (
    (":e 파일", "IP 파일 열기 · Tab 으로 고르기"),
    (":newmap 이름 크기", "새로 시작 · 예: :newmap uart 0x1000"),
    (":import 파일.csv", "CSV로 새 IP 만들기"),
    (":help", "도움말"),
    (":q", "종료"),
)
BARS = 2  # 위와 아래의 막대가 차지하는 줄 수
SHADOW = 0.5  # 큰 글자의 그림자 선을 배경에 섞는 비율


def _mix(a: str, b: str, amount: float) -> str:
    pairs = zip(Color.parse(a).triplet, Color.parse(b).triplet, strict=True)
    return "#" + "".join(f"{round(x + (y - x) * amount):02X}" for x, y in pairs)


def _logo(width: int, height: int) -> tuple[str, ...]:
    """창에 들어가는 가장 큰 로고. 화면 가운데에 놓아도 막대와 겹치지 않아야 한다."""
    for logo in (LARGE, SMALL):
        room = (height - len(logo)) // 2 - BARS
        if max(map(len, logo)) + 2 <= width and room >= 0:
            return logo
    return NAME_ONLY


def _style(logo: tuple[str, ...], line: int, char: str, place: float) -> Style:
    """왼쪽 청록에서 오른쪽 보라로 이어진다. 비트 번호와 선은 흐리게 한다."""
    if char.isdigit():
        return theme.dim
    if char in "├─┤┏┳┓┃┗┻┛━":
        return theme.fold_line
    color = _mix(theme.CYAN, theme.PURPLE, place)
    if logo is LARGE and char != "█":
        color = _mix(color, theme.BG, SHADOW)
    return Style(color=color, bold=logo is not LARGE)


@lru_cache(maxsize=4)
def picture(width: int, height: int) -> dict[int, Strip]:
    """화면 줄 번호 → 그 줄 전체. 로고가 화면의 정가운데에 온다."""
    logo = _logo(width, height)
    size = max(map(len, logo))
    top, left = (height - len(logo)) // 2, max(0, (width - size) // 2)
    lines = {}
    for n, text in enumerate(logo):
        letters = [
            Segment(c, theme.base + _style(logo, n, c, x / size)) for x, c in enumerate(text)
        ]
        lines[top + n] = [Segment(" " * left, theme.base), *letters]
    lead = max(cell_len(command) for command, _ in HINTS) + 3
    wide = lead + max(cell_len(text) for _, text in HINTS)
    below = top + len(logo)
    first = below + (2 if below + 2 + len(HINTS) <= height - BARS else 1)
    if wide <= width:
        for n, (command, text) in enumerate(HINTS):
            if first + n < height - BARS:
                gap = " " * (lead - cell_len(command))
                lines[first + n] = [
                    Segment(" " * ((width - wide) // 2), theme.base),
                    Segment(command, theme.base + Style(color=theme.CYAN)),
                    Segment(gap + text, theme.base + theme.dim),
                ]
    return {
        y: Strip(segments).adjust_cell_length(width, theme.base) for y, segments in lines.items()
    }


def line(y: int, x: int, width: int, screen: tuple[int, int]) -> Strip:
    """화면 (x, y)에서 시작하는 width칸."""
    strip = picture(*screen).get(y)
    return strip.crop(x, x + width) if strip else Strip.blank(width, theme.base)
