"""화면 색. TUI 사양 9.2."""

from rich.style import Style

BG = "#0B0D10"
BAR = "#1B2029"
TEXT = "#C8CDD4"
DIM = "#7F8894"
CYAN = "#5FD7E8"
PURPLE = "#C792EA"
RED = "#FF7B72"
YELLOW = "#E5C07B"
GREEN = "#98C379"
GRAY = "#3A414C"
WHITE = "#FFFFFF"

CURSOR_ROW = "#1E2A3A"
LINE_ROW = "#24365A"

base = Style(color=TEXT, bgcolor=BG)
bar = Style(color=TEXT, bgcolor=BAR)
header = Style(color=WHITE, bgcolor=GRAY)
header_mark = Style(color=YELLOW, bgcolor=GRAY)
fold_line = Style(color=GRAY)
dim = Style(color=DIM)
cursor = Style(color=BG, bgcolor=CYAN)
block = Style(color=WHITE, bgcolor="#2D4470")
found = Style(color="#FFE9A8", bgcolor="#5C4A12")
preview = Style(color=YELLOW, bgcolor="#2A2414", italic=True)
insert_mode = Style(color=WHITE, bgcolor="#2F6B47")
unit_cell = Style(color=WHITE, bgcolor="#2A3342")
unit_char = Style(color=WHITE, bgcolor="#6B3FA0")
error = Style(color=RED)
warning = Style(color=YELLOW)
reverse_bar = Style(color=BAR, bgcolor=TEXT)

NAME = {
    "I": Style(color=PURPLE, bold=True),
    "R": Style(color=WHITE, bold=True),
    "F": Style(color=TEXT),
    "top": Style(color=CYAN, bold=True),
}
SW = {
    "RW": Style(color=GREEN),
    "RO": Style(color=CYAN),
    "W1C": Style(color=PURPLE),
    "WO": Style(color=YELLOW),
}

EDITOR_BG = "#13243A"
