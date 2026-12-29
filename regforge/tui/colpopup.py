"""열 설정 팝업(gc). TUI 사양 9.6."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from . import theme
from .grid import fit
from .keyinput import translate
from .panels import Confirm

if TYPE_CHECKING:
    from .app import RegForgeApp

HELP = "Space 켜기/끄기  J K 순서 이동  w 폭  s 개인 뷰로 저장  S 팀 뷰로 저장  / 검색"


class ColumnPopup(ModalScreen, inherit_bindings=False):
    app: RegForgeApp
    AUTO_FOCUS = ""

    def __init__(self) -> None:
        super().__init__()
        self.index = self.top = 0
        self.pattern = ""
        self.asking = ""  # 입력줄이 받는 것: "search" | "width"
        self.note = ""
        self.ready = False  # 화면이 다 만들어져 키를 받을 수 있는지

    @property
    def field(self) -> Input:
        return self.query_one(Input)

    def compose(self) -> ComposeResult:
        with Vertical(id="popup"):
            yield Static(id="popup-body")
            yield Input(id="popup-input", compact=True, select_on_focus=False)

    def on_mount(self) -> None:
        self.field.display = False
        self.ready = True
        keys = self.items()
        self.index = keys.index(self.app.col) if self.app.col in keys else 0
        self.draw()

    # ---- 목록 ----
    def items(self) -> list[str]:
        """뷰의 열(순서대로) 뒤에 뷰에 없는 열."""
        inside = self.app.columns.of(self.app.view)
        return inside + [k for k in self.app.registry.keys() if k not in inside]

    def current_key(self) -> str | None:
        keys = self.items()
        return keys[self.index] if self.index < len(keys) else None

    def draw(self) -> None:
        app, view = self.app, self.app.view
        columns, keys = app.columns, self.items()
        inside, hidden = len(columns.of(view)), columns.hidden(view)
        lines: list[tuple[int | None, str]] = []
        for n, key in enumerate(keys):
            if n == inside:
                lines.append((None, "── 이 뷰에 없는 열"))
            attr = app.registry[key]
            mark = "x" if n < inside and key not in hidden else " "
            extra = "고정" if key == "NAME" else "(숨김 ⋮)" if key in hidden else ""
            width = columns.width(key)
            text = f"[{mark}] {fit(key, 12)} {fit(attr.levels, 3)} {fit(attr.group, 8)}"
            lines.append((n, f"{text} 폭 {width:3d}  {extra}"))
        mark = "x" if app.ui.auto_fold else " "
        lines.append((len(keys), f"[{mark}] 화면에 보이는 행이 모두 빈 열은 자동으로 ⋮ 로 접기"))
        lines.append((len(keys) + 1, "    이 뷰를 기본값으로 되돌리기"))

        at = next(i for i, (n, _) in enumerate(lines) if n == self.index)
        page = max(1, app.size.height - 10)
        self.top = max(at - page + 1, min(self.top, at))
        star = "*" if columns.is_modified(view) else ""
        text = Text()
        text.append(f"열 설정 · 뷰 {view}{star}   닫기 Esc\n", "bold")
        text.append(HELP + "\n", theme.dim)
        for n, line in lines[self.top : self.top + page]:
            style = theme.cursor if n == self.index else ""
            if n is not None and n < len(keys) and self.matches(keys[n]) and n != self.index:
                style = theme.found
            text.append(("▶ " if n == self.index else "  ") + line + "\n", style)
        text.append(self.note, theme.warning)
        text.no_wrap = True
        self.query_one("#popup-body", Static).update(text)

    def matches(self, key: str) -> bool:
        attr = self.app.registry[key]
        words = f"{key} {attr.title} {attr.group} {attr.label or ''}".lower()
        return bool(self.pattern) and self.pattern.lower() in words

    # ---- 키 ----
    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        for token in translate(event.key, event.character):
            self.app.guard(self.handle, token)

    def handle(self, token: str) -> None:
        count = len(self.items()) + 2
        self.note = ""
        if token in ("<esc>", "<enter>", "q"):
            self.dismiss(None)
            return
        if token in ("j", "<down>"):
            self.index = min(count - 1, self.index + 1)
        elif token in ("k", "<up>"):
            self.index = max(0, self.index - 1)
        elif token == "g":
            self.index = 0
        elif token == "G":
            self.index = count - 1
        elif token == "<space>":
            self.toggle()
        elif token in ("J", "K"):
            self.move(1 if token == "J" else -1)
        elif token == "/":
            self.ask("search", self.pattern)
        elif token == "w" and self.current_key():
            self.ask("width", "")
        elif token == "n":
            self.search(self.index + 1)
        elif token == "s":
            view = self.app.view
            self.app.columns.set_order(view, self.app.columns.of(view))
            self.app.ui.save()
            self.note = f"개인 뷰로 저장: {view}"
        elif token == "S":
            question = f"팀 뷰 '{self.app.view}'를 공용 설정에 저장할까요?"
            self.app.push_screen(Confirm(question), self.save_team)
        self.changed()

    def changed(self) -> None:
        self.app.refresh_all()
        self.draw()

    def toggle(self) -> None:
        app, key = self.app, self.current_key()
        columns, view = app.columns, app.view
        if key is None:
            if self.index == len(self.items()):
                app.ui.auto_fold = not app.ui.auto_fold
            else:
                columns.reset(view)
                self.index = min(self.index, len(self.items()) + 1)
        elif key == "NAME":
            self.note = "NAME은 숨길 수 없음"
        elif key not in columns.of(view):
            columns.set_order(view, [*columns.of(view), key])
            self.index = self.items().index(key)
        elif key in columns.hidden(view):
            columns.unhide(view, [key])
        else:
            columns.hide(view, key)

    def move(self, step: int) -> None:
        cols, key = self.app.columns.of(self.app.view), self.current_key()
        if key not in cols or key == "NAME":
            return
        at = cols.index(key)
        if 1 <= at + step < len(cols):
            cols[at], cols[at + step] = cols[at + step], cols[at]
            self.app.columns.set_order(self.app.view, cols)
            self.index = at + step

    def search(self, start: int) -> None:
        keys = self.items()
        order = [*range(start, len(keys)), *range(min(start, len(keys)))]
        exact = [n for n in order if keys[n].lower() == self.pattern.lower()]
        found = exact or [n for n in order if self.matches(keys[n])]
        if found:
            self.index = found[0]
        else:
            self.note = f"일치하는 열이 없음: {self.pattern}"

    def save_team(self, yes: bool | None) -> None:
        self.note = self.app.save_team_view() if yes else "팀 뷰를 저장하지 않음"
        self.draw()

    # ---- 입력줄 ----
    def ask(self, what: str, value: str) -> None:
        self.asking = what
        field = self.field
        field.placeholder = "검색" if what == "search" else "폭 (글자 수)"
        field.value, field.display = value, True
        self.set_focus(field)

    def close_input(self) -> None:
        self.asking = ""
        self.set_focus(None)
        self.field.display = False

    def submit_input(self) -> None:
        what, value = self.asking, self.field.value.strip()
        self.close_input()
        if what == "search":
            self.pattern = value
            if value:
                self.search(self.index)
        elif value.isascii() and value.isdigit() and 1 <= int(value) <= 200:
            self.app.ui.widths[self.current_key()] = int(value)
        else:
            self.note = "폭은 1에서 200 사이의 숫자"
        self.changed()
