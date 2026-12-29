"""속성 패널, 글자 패널, 문제 목록, 확인 질문. TUI 사양 9.7~9.9."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.geometry import Size
from textual.screen import ModalScreen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Static

from regforge.core import cells

from . import theme
from .grid import fit
from .keyinput import translate

if TYPE_CHECKING:
    from .app import RegForgeApp


PANEL_WIDTH = 40
NAME_WIDTH = 11
DOWN = ("<c-d>", "<pgdn>")
VALUE_WIDTH = PANEL_WIDTH - NAME_WIDTH - 3  # 앞의 빈칸과 스크롤 막대 자리를 뺀 폭


class PropertyPanel(ScrollView, can_focus=True, inherit_bindings=False):
    """현재 행의 속성을 묶음별로 보여 준다. K로 켜고 Tab으로 들어간다."""

    app: RegForgeApp

    def __init__(self) -> None:
        super().__init__(id="panel")
        self.index = 0
        self._items: list[tuple[str | None, str, str]] = []  # (열 또는 None, 이름, 값)
        self._shown: list[tuple[int, str]] = []  # 화면의 줄마다 (항목 번호, 값의 그 줄)

    def rebuild(self) -> None:
        old = self.current_key()
        app, row = self.app, self.app.session.current
        groups: dict[str, list] = {}
        for attr in app.registry:
            shown = cells.cell(app.session, row, attr.key).text
            if shown == "" and cells.target(app.session.project, row, attr.key) is None:
                continue
            groups.setdefault(attr.group, []).append((attr.key, attr.title, shown))
        self._items = []
        for group, items in groups.items():
            self._items += [(None, group, ""), *items]
        keys = [i[0] for i in self._items]
        self.index = keys.index(old) if old in keys else 1
        self._shown = [(n, part) for n, i in enumerate(self._items) for part in self.wrap(i[2])]
        self.virtual_size = Size(self.size.width, len(self._shown))
        self.refresh()

    def wrap(self, value: str) -> list[str]:
        """값을 패널 폭에 맞춰 여러 줄로 나눈다. 값에 든 줄바꿈도 따른다."""
        if "\n" not in value and cell_len(value) <= VALUE_WIDTH:
            return [value]
        return [line.plain for line in Text(value).wrap(self.app.console, VALUE_WIDTH)] or [""]

    def span(self, item: int) -> tuple[int, int]:
        """항목이 차지하는 (첫 줄, 줄 수)."""
        lines = [y for y, (n, _) in enumerate(self._shown) if n == item]
        return (lines[0], len(lines)) if lines else (0, 1)

    def current_key(self) -> str | None:
        return self._items[self.index][0] if self.index < len(self._items) else None

    def lines(self) -> list[str]:
        return [f"{name}: {value}" if key else f"[{name}]" for key, name, value in self._items]

    def line_position(self) -> tuple[int, int]:
        return self.region.x + 12, self.region.y + self.span(self.index)[0] - self.scroll_offset.y

    def render_line(self, y: int) -> Strip:
        line, width = self.scroll_offset.y + y, self.size.width
        back = Style(color=theme.TEXT, bgcolor=theme.BAR)
        if line >= len(self._shown):
            return Strip.blank(width, back)
        n, part = self._shown[line]
        key, name, _ = self._items[n]
        if line and self._shown[line - 1][0] == n:
            name = ""  # 이어지는 줄
        if key is None:
            return Strip([Segment(fit(f"── {name}", width), back + theme.dim)])
        if n == self.index and self.has_focus:
            back = theme.cursor
        label = back + (theme.dim if not self.app.layout.slot(key) else Style(bold=True))
        value = fit(" " + part, width - NAME_WIDTH)
        return Strip([Segment(fit(f" {name}", NAME_WIDTH), label), Segment(value, back)])

    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        for token in translate(event.key, event.character):
            self.app.guard(self._handle, token)

    def _handle(self, token: str) -> None:
        if token == "z" or self.app.pending == "z":  # 접기 키는 표에서와 같다
            self.app.feed(token)
        elif token in ("j", "k", "<down>", "<up>"):
            step = 1 if token in ("j", "<down>") else -1
            n = self.index + step
            while 0 <= n < len(self._items) and self._items[n][0] is None:
                n += step
            if 0 <= n < len(self._items):
                self.index = n
                self.show_current()
        elif token in ("<c-d>", "<pgdn>", "<c-u>", "<pgup>"):
            half = max(1, self.size.height // 2)
            self.scroll_to_line(self.scroll_offset.y + (half if token in DOWN else -half))
        elif token in ("i", "<enter>"):
            self.app.edit_from_panel(self.current_key())
        elif token == "E":
            self.app.edit_from_panel(self.current_key(), long=True)
        elif token == "H":
            self.app.pull_column(self.current_key())
        elif token in ("<esc>", "<tab>", "q"):
            self.screen.set_focus(self.app.grid)
        elif token == "K":
            self.app.do_panel(None)
        self.refresh()

    def show_current(self) -> None:
        """고른 항목이 보이게 한다. 패널보다 긴 항목은 첫 줄부터 보인다."""
        (first, count), top, height = self.span(self.index), self.scroll_offset.y, self.size.height
        if first < top or count > height:
            self.scroll_to_line(first)
        elif first + count > top + height:
            self.scroll_to_line(first + count - height)

    def scroll_to_line(self, y: int) -> None:
        self.scroll_to(y=max(0, y), animate=False, immediate=True, force=True)

    def on_focus(self) -> None:
        self.refresh()

    def on_blur(self) -> None:
        self.refresh()


class ListScreen(ModalScreen, inherit_bindings=False):
    """겹치는 목록 패널. j/k로 움직이고 Esc나 q로 닫는다."""

    def __init__(self, title: str, lines: list[str], values: list | None = None):
        super().__init__()
        self.heading, self.text_lines, self.values = title, lines, values
        self.top = self.index = 0
        self.pending = ""

    def compose(self) -> ComposeResult:
        yield Static(id="list")

    def on_mount(self) -> None:
        self.draw()

    def on_resize(self) -> None:
        self.draw()

    @property
    def page(self) -> int:
        return max(1, self.app.size.height - 8)

    def draw(self) -> None:
        if self.values is not None:
            self.top = max(self.index - self.page + 1, min(self.top, self.index))
        text = Text(f"{self.heading}   (j k 이동 · Esc 닫기)\n", style=theme.dim)
        for n, line in enumerate(self.text_lines[self.top : self.top + self.page], self.top):
            is_current = self.values is not None and n == self.index
            style = theme.cursor if is_current else self.line_style(line)
            text.append(line + "\n", style)
        text.no_wrap, text.overflow = True, "crop"
        self.query_one("#list", Static).update(text)

    def line_style(self, line: str) -> Style:
        if line.startswith(("- ", "-  ")):
            return theme.error
        if line.startswith(("+ ", "+  ")):
            return Style(color=theme.GREEN)
        return Style(color=theme.TEXT)

    def move(self, amount: int) -> None:
        if self.values is not None:
            self.index = max(0, min(len(self.text_lines) - 1, self.index + amount))
        else:
            self.top = max(0, min(len(self.text_lines) - self.page, self.top + amount))
        self.draw()

    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        for token in translate(event.key, event.character):
            self.handle(token)

    def handle(self, token: str) -> None:
        pending, self.pending = self.pending, ""
        half = self.page // 2
        steps = {"j": 1, "<down>": 1, "k": -1, "<up>": -1, "<c-d>": half, "<pgdn>": half,
                 "<c-u>": -half, "<pgup>": -half, "G": len(self.text_lines)}  # fmt: skip
        if token in ("q", "<esc>"):
            self.dismiss(None)
        elif token in steps:
            self.move(steps[token])
        elif token == "g":
            if pending == "g":
                self.move(-len(self.text_lines))
            else:
                self.pending = "g"
        elif token == "<enter>" and self.values:
            self.dismiss(self.values[self.index])


class Confirm(ModalScreen[bool], inherit_bindings=False):
    """y/n 질문."""

    def __init__(self, question: str):
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        yield Static(f"{self.question}  (y/n)", id="confirm", markup=False)

    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        tokens = translate(event.key, event.character)
        if "y" in tokens:
            self.dismiss(True)
        elif "n" in tokens or "<esc>" in tokens:
            self.dismiss(False)
