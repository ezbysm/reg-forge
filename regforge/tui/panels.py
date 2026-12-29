"""속성 패널, 글자 패널, 문제 목록, 확인 질문. TUI 사양 9.7~9.9."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.segment import Segment
from rich.style import Style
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


class PropertyPanel(ScrollView, can_focus=True, inherit_bindings=False):
    """현재 행의 속성을 묶음별로 보여 준다. K로 켜고 Tab으로 들어간다."""

    app: RegForgeApp

    def __init__(self) -> None:
        super().__init__(id="panel")
        self.index = 0
        self._items: list[tuple[str | None, str, str]] = []  # (열 또는 None, 이름, 값)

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
        self.virtual_size = Size(self.size.width, len(self._items))
        self.refresh()

    def current_key(self) -> str | None:
        return self._items[self.index][0] if self.index < len(self._items) else None

    def lines(self) -> list[str]:
        return [f"{name}: {value}" if key else f"[{name}]" for key, name, value in self._items]

    def line_position(self) -> tuple[int, int]:
        return self.region.x + 12, self.region.y + self.index - self.scroll_offset.y

    def render_line(self, y: int) -> Strip:
        n, width = self.scroll_offset.y + y, self.size.width
        back = Style(color=theme.TEXT, bgcolor=theme.BAR)
        if n >= len(self._items):
            return Strip.blank(width, back)
        key, name, value = self._items[n]
        if key is None:
            return Strip([Segment(fit(f"── {name}", width), back + theme.dim)])
        if n == self.index and self.has_focus:
            back = theme.cursor
        label = back + (theme.dim if not self.app.layout.slot(key) else Style(bold=True))
        return Strip(
            [Segment(fit(f" {name}", 11), label), Segment(fit(" " + value, width - 11), back)]
        )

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
                self.scroll_to_region_line(n)
        elif token in ("i", "<enter>"):
            self.app.edit_from_panel(self.current_key())
        elif token == "H":
            self.app.pull_column(self.current_key())
        elif token in ("<esc>", "<tab>", "q"):
            self.screen.set_focus(self.app.grid)
        elif token == "K":
            self.app.do_panel(None)
        self.refresh()

    def scroll_to_region_line(self, n: int) -> None:
        top, height = self.scroll_offset.y, self.size.height
        if not top <= n < top + height:
            y = n if n < top else n - height + 1
            self.scroll_to(y=y, animate=False, immediate=True, force=True)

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
        from rich.text import Text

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
