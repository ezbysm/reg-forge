"""Textual 화면. 모드와 키를 처리하고 Session을 그린다. TUI 사양 9장, 12장.

데이터는 session.apply()로 core의 연산을 불러서만 바꾼다.
"""

from __future__ import annotations

import os
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rich.cells import cell_len
from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Static, TextArea

from regforge import gen
from regforge.core import autosave, cells, io_table, ops, textops
from regforge.core import project as projects
from regforge.core.attrs import allows_line_breaks
from regforge.core.diff import diff_lines
from regforge.core.io_yaml import LoadError, dumps, loads
from regforge.core.model import Project
from regforge.core.ops import Clip, OpResult, Selection, fail
from regforge.core.query import QueryError, parse_query
from regforge.core.search import Pattern, find, search_text
from regforge.core.session import Session
from regforge.core.tree import Row, label
from regforge.core.uistate import UiState

from . import commands, theme
from .bars import Bar, CommandInput, bar_text
from .celledit import CellEditor, Edit, Preview
from .colpopup import ColumnPopup
from .columns import Columns, Layout
from .filemenu import FileMenu
from .grid import Grid, Header
from .keyinput import translate
from .keymap import COMMANDS, KEYS, NORMAL, VISUAL, is_prefix
from .longedit import NEW_LINE, LongEditor
from .panels import PANEL_WIDTH, Confirm, ListScreen, PropertyPanel

IP_SUFFIX = ".reg.yaml"
OVERLAY_BELOW = 100  # 이보다 좁으면 속성 패널을 표 위에 겹친다
AUTOSAVE_SECONDS = 30
BLANK_ACTIONS = ("command", "help", "escape", "undo", "redo")  # 빈 화면에서 받는 동작
PASTE_GUARD = 0.3  # Ctrl-v와 붙여넣기 이벤트가 함께 오는 단말에서 한 번만 처리한다


class RegForgeApp(App, inherit_bindings=False):
    ENABLE_COMMAND_PALETTE = False
    CSS = f"""
    Screen {{ background: {theme.BG}; color: {theme.TEXT}; layers: base overlay; }}
    Bar, Header {{ height: 1; }}
    #top, #views, #status {{ background: {theme.BAR}; }}
    #main {{ height: 1fr; }}
    #table {{ width: 1fr; }}
    Grid {{ height: 1fr; background: {theme.BG}; overflow-x: hidden; overflow-y: scroll; }}
    Grid.blank {{ overflow-y: hidden; }}
    #panel {{ dock: right; width: {PANEL_WIDTH}; background: {theme.BAR}; display: none; }}
    #panel {{
        overflow-x: hidden; scrollbar-size-vertical: 1; scrollbar-background: {theme.BAR};
        scrollbar-background-hover: {theme.BAR}; scrollbar-background-active: {theme.BAR};
        scrollbar-color: {theme.DIM}; scrollbar-color-hover: {theme.DIM};
        scrollbar-color-active: {theme.TEXT};
    }}
    #panel.overlay {{ layer: overlay; margin: 2 0 2 0; }}
    #line {{ height: 1; background: {theme.BG}; }}
    #prompt {{ width: 1; }}
    #command {{ width: 1fr; background: {theme.BG}; color: {theme.TEXT}; display: none; }}
    #editor {{
        layer: overlay; display: none; height: 1; padding: 0;
        background: {theme.EDITOR_BG}; color: {theme.TEXT};
        border-left: outer {theme.CYAN}; border-right: outer {theme.CYAN};
    }}
    #window {{
        layer: overlay; display: none; padding: 0 1; color: {theme.TEXT};
        background: {theme.EDITOR_BG}; border: round {theme.CYAN};
        border-title-color: {theme.CYAN}; border-subtitle-color: {theme.DIM};
    }}
    ListScreen, ColumnPopup, Confirm {{ align: center middle; background: {theme.BG} 60%; }}
    #list, #popup {{
        width: 92%; height: auto; max-height: 95%; background: {theme.BAR};
        border: round {theme.CYAN}; padding: 0 1;
    }}
    #popup {{ width: 84; }}
    #popup-body {{ height: auto; }}
    #popup-input {{ background: {theme.EDITOR_BG}; }}
    #confirm {{ width: auto; background: {theme.BAR}; border: round {theme.YELLOW}; padding: 1 2; }}
    """

    def __init__(self, project: Project, config_path: str | None = None):
        super().__init__()
        self.config_path = config_path  # --config로 지정한 공용 설정. :e도 이것을 쓴다
        self.session = Session(project)
        folder = project.path or Path.cwd() / f"{project.name}.reg.yaml"
        self.ui = UiState.load(folder, project.name)
        self._ui_before = repr(self.ui)
        self.registry = project.config.registry
        self.columns = Columns(self.registry, project.config.views, self.ui)
        names = self.columns.names()
        self.view = self.ui.view if self.ui.view in names else names[0]
        self.layout = Layout()
        self._named: list[Row] | None = None  # _name_width를 잰 행 목록
        self._name_width = 0
        self.col = "NAME"
        self.char = 0  # 원하는 글자 위치. 짧은 칸에서는 char_at()으로 줄여 쓴다
        self.mode = "normal"  # "normal" | "line" | "block"
        self.anchor = (0, "NAME", 0)  # 선택을 시작한 (행, 열, 글자)
        self.pending = ""
        self.count = ""
        self.message, self.message_level = "", "info"
        self.clip: Clip | None = None
        self.pattern: Pattern | None = None
        self.filter_text = ""
        self.preview: Preview = {}
        self.file_menu: FileMenu | None = None  # Tab으로 고르는 중인 파일 목록
        self.prompt = ""  # 입력줄의 종류: ":" "/" "\\"
        self._last_block_key = 0.0

        self.header, self.grid, self.panel = Header(), Grid(), PropertyPanel()
        self.editor, self.window, self.command = CellEditor(), LongEditor(), CommandInput()

    def compose(self) -> ComposeResult:
        yield Bar(lambda: self.top_bar(), "top")
        yield Bar(lambda: self.view_bar(), "views")
        with Horizontal(id="main"):
            yield self.panel
            with Vertical(id="table"):
                yield self.header
                yield self.grid
        yield Bar(lambda: self.status_bar(), "status")
        with Horizontal(id="line"):
            yield Static("", id="prompt", markup=False)
            yield self.command
        yield self.editor
        yield self.window

    def on_mount(self) -> None:
        self.grid.focus()
        self.call_after_refresh(self.refresh_all)
        self.set_interval(AUTOSAVE_SECONDS, self.autosave)
        if self.session.issues.unread:
            self.say(f"{self.session.project.path.name}{self.unread_note()}", "error")
        self.offer_recovery()

    def on_resize(self, event: events.Resize) -> None:
        # self.size는 이 다음에야 바뀐다
        self.panel.set_class(event.size.width < OVERLAY_BELOW, "overlay")
        if self.window.current:
            self.window.fit_screen(event.size)
        self.call_after_refresh(self.refresh_all)

    # ==== 그리기 ==========================================================
    def refresh_all(self, follow: bool = True) -> None:
        """행 수, 스크롤, 열 배치를 다시 맞추고 모두 다시 그린다."""
        if not self.grid.size.width:
            return
        self.grid.set_class(self.is_blank, "blank")
        self.grid.fit_rows(follow)
        self.relayout()
        if self.panel.display:
            self.panel.rebuild()
        self.refresh_bars()

    def relayout(self) -> None:
        self.layout = self.columns.layout(
            self.view,
            self.grid.size.width,
            len(self.session.rows),
            self.empty_columns(),
            self.needed_widths(),
            self.col,
            self.layout.offset,
        )
        if self.col not in self.layout.keys:
            self.col = "NAME"
        self.header.refresh()
        self.grid.refresh()

    def refresh_bars(self) -> None:
        for name in ("#top", "#views", "#status"):
            self.screen_stack[0].query_one(name).refresh()

    def scrolled(self) -> None:
        self.relayout()
        self.refresh_bars()

    def empty_columns(self) -> set[str]:
        """지금 화면에 보이는 행에서 값이 모두 빈 열. 커서와 블록의 열은 접지 않는다."""
        if not self.ui.auto_fold:
            return set()
        keep = {self.col, self.anchor[1]} if self.mode == "block" else {self.col}
        rows = self.grid.visible_rows()
        empty = set()
        for key in self.columns.shown(self.view):
            if key not in keep and not any(cells.cell(self.session, r, key).text for r in rows):
                empty.add(key)
        return empty

    def needed_widths(self) -> dict[str, int]:
        """자르지 않는 열에 필요한 폭. NAME은 목록 전체, 나머지는 화면에 보이는 행에서 잰다."""
        rows = self.session.rows
        if self._named is not rows:  # 행 목록은 바뀔 때마다 새로 만들어진다
            self._named = rows
            self._name_width = max(2 * r.depth + 2 + cell_len(label(r)) for r in rows)
        found = {"NAME": self._name_width}
        rows = self.grid.visible_rows()
        for key in self.columns.shown(self.view):
            if key != "NAME" and self.registry[key].whole:
                texts = (cells.cell(self.session, r, key).text for r in rows)
                found[key] = max(map(cell_len, texts), default=0)
        return found

    @property
    def is_blank(self) -> bool:
        """이름도 내용도 없는 처음 상태. 표 대신 로고를 보여 준다."""
        project = self.session.project
        return project.path is None and not project.maps and not self.session.changes

    def top_bar(self) -> Text:
        if self.is_blank:
            return bar_text((" RegForge ", Style(color=theme.CYAN, bold=True)), "· 새 파일")
        project, issues = self.session.project, self.session.issues
        registers = sum(len(m.registers) for m in project.maps.values())
        fields = sum(len(r.fields) for m in project.maps.values() for r in m.registers)
        changes = self.session.changes
        return bar_text(
            (f" {project.name} ", Style(color=theme.CYAN, bold=True)),
            f"· {project.path.name if project.path else '새 파일'} · ",
            f"레지스터 {registers} · 필드 {fields} · ",
            (f"변경 {changes}", theme.warning if changes else ""),
            " · ",
            (f"오류 {issues.errors}", theme.error if issues.errors else ""),
            " · ",
            (f"경고 {issues.warnings}", theme.warning if issues.warnings else ""),
        )

    def view_bar(self) -> Text:
        if self.is_blank:
            return bar_text(" ")
        parts: list[Any] = [" "]
        for name in self.columns.names():
            star = "*" if self.columns.is_modified(name) else ""
            parts.append((f" {name}{star} ", theme.reverse_bar if name == self.view else ""))
        everything, hidden = self.columns.of(self.view), self.columns.hidden(self.view)
        folded = len(everything) - len(hidden) - len(self.layout.keys)
        parts.append(f" │ 열 {len(self.layout.keys)}/{len(everything)}")
        parts += [f" · 숨김 {len(hidden)}"] if hidden else []
        parts += [f" · 빈 열 {folded} 접힘"] if folded else []
        parts += [(f" · 필터 {self.filter_text}", theme.warning)] if self.filter_text else []
        parts += [" · ", (f"/{self.pattern.text}", theme.found)] if self.pattern else []
        return bar_text(*parts)

    def status_bar(self) -> Text:
        if self.file_menu:
            return self.file_menu.bar(self.size.width)
        modes = {"normal": "NORMAL", "line": "VISUAL LINE", "block": "VISUAL BLOCK"}
        editing = self.editor.edit or self.window.current
        if editing:
            mode = (" -- INSERT -- ", theme.insert_mode)
        else:
            mode = (f" {modes[self.mode]} ", theme.reverse_bar)
        unit = (" 셀 ", theme.unit_cell) if self.ui.unit == "cell" else (" 문자 ", theme.unit_char)
        parts: list[Any] = [mode, unit, " "]
        if editing:
            parts.append(editing.note)
        elif self.mode != "normal":
            parts.append(self.selection_note())
        elif self.message:
            parts.append((self.message, theme.error if self.message_level == "error" else ""))
        waiting = self.count + self.pending
        right = f"{waiting}  " if waiting else ""
        if not self.is_blank:
            right += f"{self.session.cursor + 1}/{len(self.session.rows)} "
        text = bar_text(*parts)
        room = self.size.width - text.cell_len - len(right)
        if room < 1:
            text.truncate(max(0, self.size.width - len(right) - 1))
            room = self.size.width - text.cell_len - len(right)
        text.append(" " * max(0, room) + right)
        return text

    def selection_note(self) -> str:
        first, last = self.row_range()
        rows = f"{last - first + 1}행"
        if self.mode == "line":
            return f"{rows} · d 삭제 · c 바꾸기 · I 앞에 · A 뒤에 · y 복사 · > < 이동"
        if self.ui.unit == "char":
            a, b = self.char_range()
            size = f"{rows} × {b - a + 1}글자"
            return f"{size} · x·d 지우기 · c 바꾸기 · I 앞에 · A 뒤에 · y 복사"
        size = f"{rows} × {len(self.block_cols())}열"
        return f"{size} · c 입력 · d 비우기 · I 앞에 · A 뒤에 · y 복사"

    def top_text(self) -> str:
        return self.top_bar().plain

    def view_text(self) -> str:
        return self.view_bar().plain

    def status_text(self) -> str:
        return self.status_bar().plain

    # ==== 메시지와 오류 ===================================================
    def say(self, message: str, level: str = "info") -> None:
        self.message, self.message_level = message, level
        if self.is_running:
            self.refresh_bars()

    def show(self, result: OpResult) -> None:
        self.say(result.message, result.level)

    def guard(self, action: Callable, *args: Any) -> Any:
        """예외가 나도 화면을 유지한다. 연산은 이미 되돌려져 있다(history.record)."""
        try:
            return action(*args)
        except Exception:
            self.log_error(traceback.format_exc())
            self.pending = self.count = ""
            self.say("내부 오류 · 로그: .regforge/log.txt", "error")

    def log_error(self, text: str) -> None:
        try:
            folder = self.ui.path.parent
            folder.mkdir(exist_ok=True)
            with (folder / "log.txt").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}\n")
        except OSError:
            pass  # 로그를 못 써도 편집은 계속한다

    # ==== 키 ==============================================================
    async def on_event(self, event: events.Event) -> None:
        """키는 위젯의 메시지 줄을 거치지 않고 여기서 차례로 끝까지 처리한다.

        Textual은 키를 위젯마다 따로 보내므로, ':q'처럼 몰려 들어오면 입력줄이 열리기 전에
        뒤 글자가 표로 간다. 하나를 다 처리한 다음 것을 받으면 순서가 지켜진다.
        """
        if isinstance(event, events.Key) and not event.is_forwarded and await self.route_key(event):
            return
        await super().on_event(event)

    async def route_key(self, event: events.Key) -> bool:
        """지금 키를 받을 곳에서 처리한다. 맡지 않는 화면이면 False."""
        screen = self.screen
        if isinstance(screen, ColumnPopup):
            if not screen.ready:
                return False
            if screen.asking:
                await self.type_into(screen.field, event, screen.submit_input, screen.close_input)
            else:
                screen.on_key(event)
            return True
        if len(self.screen_stack) > 1:
            return False
        if self.editor.edit:
            await self.type_into(self.editor, event, self.commit_edit, self.cancel_edit)
        elif self.window.current and event.key in NEW_LINE:
            self.window.new_line()
        elif self.window.current:
            await self.type_into(self.window, event, self.commit_edit, self.cancel_edit)
        elif self.prompt:
            await self.type_command(event)
        elif self.focused is self.panel:
            self.panel.on_key(event)
        else:
            self.on_grid_key(event)
        return True

    async def type_command(self, event: events.Key) -> None:
        """입력줄의 키. 파일 목록이 열려 있으면 고르는 키를 먼저 처리한다."""
        menu = self.file_menu
        if event.key in ("tab", "shift+tab"):
            self.guard(self.complete_command, 1 if event.key == "tab" else -1)
        elif menu and menu.on_folder and event.key in ("enter", "down"):
            self.file_menu = None
            self.guard(self.complete_command, 1)
        elif self.prompt == ":" and event.key in ("up", "down"):
            self.file_menu = None
            self.command.recall(-1 if event.key == "up" else 1)
        else:
            self.file_menu = None
            submit = lambda: self.submit_command(self.command.value)  # noqa: E731
            await self.type_into(self.command, event, submit, self.close_command)
        if self.is_running:
            self.refresh_bars()

    async def type_into(
        self,
        field: Input | TextArea,
        event: events.Key,
        submit: Callable[[], None],
        cancel: Callable[[], None],
    ) -> None:
        special = {"enter": submit, "escape": cancel, "tab": lambda: None}
        if event.key in special:
            self.guard(special[event.key])
        elif event.is_printable:
            await field._on_key(event)
        else:  # 화살표, Backspace 등은 입력창의 키 표를 따른다
            self.screen.set_focus(field)
            await self._check_bindings(event.key)

    def on_grid_key(self, event: events.Key) -> None:
        if event.key == "ctrl+c":
            self.say("종료는 :q")
            return
        for token in translate(event.key, event.character):
            self.guard(self.feed, token)

    def on_grid_paste(self) -> None:
        """Ctrl-v를 붙여넣기로 가로채는 단말에서도 블록 선택이 되게 한다(12.7)."""
        if not self.is_blank and time.monotonic() - self._last_block_key > PASTE_GUARD:
            self.guard(self.do_select_block, None)

    def feed(self, token: str) -> None:
        """키 하나를 받아 대기 키, 숫자 접두, 동작을 처리한다."""
        if self.is_blank and NORMAL.get(token) not in BLANK_ACTIONS:
            self.say("빈 화면 · :newmap 이름 크기 로 시작 · :e 파일 로 열기")
            return
        if self.pending == "r":
            self.pending = ""
            if token != "<esc>" and len(token.strip("<>")) == 1 or token == "<space>":
                self.replace_char(" " if token == "<space>" else token)
            self.refresh_bars()
            return
        if (
            not self.pending
            and token.isdigit()
            and token.isascii()
            and (token != "0" or self.count)
        ):
            self.count = (self.count + token)[:6]
            self.refresh_bars()
            return
        table = NORMAL if self.mode == "normal" else VISUAL
        sequence = self.pending + token
        if token == "<esc>":
            sequence = token
        if sequence in table:
            count = int(self.count) if self.count else None
            self.pending = self.count = ""
            if table[sequence] not in ("command", "escape"):
                self.message = ""
            getattr(self, "do_" + table[sequence])(count)
        elif is_prefix(table, sequence):
            self.pending = sequence
        else:
            self.pending = self.count = ""
        self.refresh_bars()

    # ==== 상태 읽기 =======================================================
    def is_open(self, n: int) -> bool:
        rows = self.session.rows
        return n + 1 < len(rows) and rows[n + 1].depth > rows[n].depth

    def text_of(self, row: Row, key: str) -> str:
        """글자 위치를 세는 기준: 원래 값, 편집할 수 없는 칸은 보이는 글자."""
        value = cells.raw(self.session.project, row, key)
        if value is None:
            return search_text(self.session, row, key)
        return value

    def char_at(self) -> int:
        return min(self.char, max(0, len(self.text_of(self.session.current, self.col)) - 1))

    def row_range(self) -> tuple[int, int]:
        cursor = self.session.cursor
        if self.mode == "normal":
            return cursor, cursor
        return min(cursor, self.anchor[0]), max(cursor, self.anchor[0])

    def char_range(self) -> tuple[int, int]:
        return min(self.char, self.anchor[2]), max(self.char, self.anchor[2])

    def target_rows(self, count: int | None = None) -> list[Row]:
        """연산의 대상 행: 선택한 행, 없으면 커서 행부터 count개."""
        first, last = self.row_range()
        if self.mode == "normal" and count:
            last = first + count - 1
        return self.session.rows[first : last + 1]

    def block_cols(self) -> list[str]:
        keys = self.layout.keys
        if self.mode != "block" or self.ui.unit == "char":
            return [self.col]
        a, b = sorted((keys.index(self.anchor[1]), keys.index(self.col)))
        return keys[a : b + 1]

    def in_block(self, n: int, key: str) -> bool:
        if self.mode != "block":
            return False
        first, last = self.row_range()
        return first <= n <= last and key in self.block_cols()

    def is_match(self, row: Row, key: str) -> bool:
        return bool(self.pattern.search(search_text(self.session, row, key)))

    # ==== 연산 ============================================================
    def run_op(self, operation: Callable, *args: Any) -> OpResult:
        self.leave_selection()
        result = self.session.apply(operation, *args)
        self.show(result)
        self.refresh_all()
        return result

    def leave_selection(self) -> None:
        """선택을 끝내고 커서를 선택의 맨 위 왼쪽으로 옮긴다."""
        if self.mode == "normal":
            return
        first, cols, chars = self.row_range()[0], self.block_cols(), self.char_range()
        if self.mode == "block":
            self.col = cols[0]
            if self.ui.unit == "char":
                self.char = chars[0]
        self.session.cursor = first
        self.mode = "normal"

    # ==== 이동 ============================================================
    def goto_row(self, n: int) -> None:
        self.session.cursor = max(0, min(len(self.session.rows) - 1, n))
        self.refresh_all()

    def do_down(self, n: int | None) -> None:
        self.goto_row(self.session.cursor + (n or 1))

    def do_up(self, n: int | None) -> None:
        self.goto_row(self.session.cursor - (n or 1))

    def do_top(self, n: int | None) -> None:
        self.goto_row((n or 1) - 1)

    def do_goto(self, n: int | None) -> None:
        self.goto_row(n - 1 if n else len(self.session.rows) - 1)

    def do_page_down(self, n: int | None) -> None:
        self.goto_row(self.session.cursor + (n or 1) * max(1, self.grid.size.height // 2))

    def do_page_up(self, n: int | None) -> None:
        self.goto_row(self.session.cursor - (n or 1) * max(1, self.grid.size.height // 2))

    def move_col(self, step: int, char: int = 0) -> bool:
        """옆 열로 옮긴다. 더 갈 곳이 없으면 False."""
        keys = self.layout.keys
        at = keys.index(self.col) + step
        if not 0 <= at < len(keys):
            return False
        self.col, self.char = keys[at], char
        return True

    def move_char(self, step: int) -> None:
        if self.mode == "block":  # 다른 열로 넘어가지 않고, 가장 긴 값까지만 넓힌다
            first, last = self.row_range()
            rows = self.session.rows[first : last + 1]
            longest = max(len(self.text_of(r, self.col)) for r in rows)
            self.char = max(0, min(max(0, longest - 1), self.char + step))
            return
        last = len(self.text_of(self.session.current, self.col)) - 1
        at = self.char_at() + step
        if at < 0:
            if self.move_col(-1):
                self.char = max(0, len(self.text_of(self.session.current, self.col)) - 1)
        elif at > last:
            self.move_col(1)
        else:
            self.char = at

    def do_left(self, n: int | None, step: int = -1) -> None:
        for _ in range(n or 1):
            if self.ui.unit == "char":
                self.move_char(step)
            else:
                self.move_col(step)
        self.refresh_all()

    def do_right(self, n: int | None) -> None:
        self.do_left(n, 1)

    def do_first(self, _: int | None) -> None:
        if self.ui.unit == "char":
            self.char = 0
        else:
            self.col = self.layout.keys[0]
        self.refresh_all()

    def do_last(self, _: int | None) -> None:
        if self.ui.unit == "char":
            self.char = max(0, len(self.text_of(self.session.current, self.col)) - 1)
        else:
            self.col = self.layout.keys[-1]
        self.refresh_all()

    def do_word_next(self, n: int | None, step: int = 1) -> None:
        if self.ui.unit == "char" and self.mode != "block":
            for _ in range(n or 1):
                self.move_col(step)
            self.refresh_all()

    def do_word_back(self, n: int | None) -> None:
        self.do_word_next(n, -1)

    def do_unit(self, _: int | None) -> None:
        if self.panel.display and self.mode == "normal":
            self.screen.set_focus(self.panel)
            return
        self.ui.unit = "char" if self.ui.unit == "cell" else "cell"
        self.char = 0
        if self.mode == "block":
            self.mode = "normal"
        self.refresh_all()

    def click_cell(self, n: int, x: int, double: bool) -> None:
        slot = self.layout.at(x)
        self.mode = "normal"
        self.session.cursor = n
        if slot and slot.key:
            self.col = slot.key
            row = self.session.current
            prefix = 2 * row.depth + 2 if slot.key == "NAME" else 0
            if self.ui.unit == "char":
                text = self.text_of(row, self.col)
                self.char = max(0, min(len(text) - 1, x - slot.x - prefix))
        if double:
            self.session.toggle()
        self.refresh_all()

    # ==== 접기와 열 =======================================================
    def fold(self, change: Callable[[], None]) -> None:
        """접기 상태를 바꾼다. 행 번호가 바뀌어도 선택의 시작은 같은 행에 둔다."""
        start = self.session.rows[self.anchor[0]].key if self.mode != "normal" else None
        change()
        if start is not None:
            self.anchor = (self.session.nearest(start), *self.anchor[1:])
        self.refresh_all()

    def do_fold_toggle(self, _: int | None) -> None:
        self.fold(self.session.toggle)

    def do_fold_open(self, _: int | None) -> None:
        self.fold(lambda: self.session.fold(close=False))

    def do_fold_close(self, _: int | None) -> None:
        self.fold(lambda: self.session.fold(close=True))

    def do_fold_all(self, _: int | None) -> None:
        self.fold(self.session.close_all)

    def do_open_all(self, _: int | None) -> None:
        self.fold(self.session.open_all)

    def do_col_hide(self, _: int | None) -> None:
        key = self.col
        if key == "NAME":
            self.say("NAME은 숨길 수 없음", "error")
            return
        keys = self.layout.keys
        at = keys.index(key)
        self.columns.hide(self.view, key)
        self.col = keys[at + 1] if at + 1 < len(keys) else keys[at - 1]
        self.refresh_all()
        self.say(f"{key} 숨김 · zs 로 다시 표시")

    def do_col_show(self, _: int | None) -> None:
        shown = self.columns.show_after(self.view, self.col)
        self.refresh_all()
        self.say(f"다시 표시: {' '.join(shown)}" if shown else "숨긴 열이 없음")

    def set_view(self, name: str) -> None:
        self.view = self.ui.view = name
        if self.col not in self.columns.shown(name):
            self.col = "NAME"
        self.layout.offset = 0
        self.refresh_all()

    def do_view_next(self, n: int | None, step: int = 1) -> None:
        names = self.columns.names()
        self.set_view(names[(names.index(self.view) + step * (n or 1)) % len(names)])

    def do_view_back(self, n: int | None) -> None:
        self.do_view_next(n, -1)

    def do_col_popup(self, _: int | None) -> None:
        self.push_screen(ColumnPopup(), lambda _: self.refresh_all())

    def save_team_view(self) -> str:
        """현재 뷰의 보이는 열을 팀 뷰로 저장하고 알릴 말을 돌려준다."""
        project = self.session.project
        if not (project.path or project.config.path):
            return "아직 파일 이름이 없음 · :w 이름 으로 저장한 뒤 다시"
        try:
            path = projects.save_team_view(project, self.view, self.columns.shown(self.view))
        except (OSError, LoadError) as e:
            return f"저장하지 못함 · {e}"
        self.ui.views.pop(self.view, None)
        self.ui.hidden.pop(self.view, None)
        self.refresh_all()
        return f"팀 뷰로 저장: {self.view} · {path.name}"

    def do_panel(self, _: int | None) -> None:
        self.panel.display = not self.panel.display
        if not self.panel.display:
            self.screen.set_focus(self.grid)
        self.call_after_refresh(self.refresh_all)

    def pull_column(self, key: str | None) -> None:
        """속성 패널에서 고른 열을 표에 꺼낸다."""
        if key is None:
            return
        cols = self.columns.of(self.view)
        if key not in cols:
            self.columns.set_order(self.view, [*cols, key])
        self.columns.unhide(self.view, [key])
        self.col = key
        self.refresh_all()
        self.say(f"{key} 열을 표에 표시")

    # ==== 그 자리 편집 ====================================================
    def open_editor(self, edit: Edit) -> None:
        slot = self.layout.slot(edit.key)
        top = self.grid.scroll_offset.y
        if not top <= edit.row < top + self.grid.size.height:
            edit.row = self.session.cursor
        if slot:
            prefix = 0
            if edit.key == "NAME":
                prefix = 2 * self.session.rows[edit.row].depth + 2
            x = self.grid.region.x + slot.x + prefix
            y, width = self.grid.region.y + edit.row - top, slot.width - prefix
        else:
            x, y = self.panel.line_position()
            width = self.panel.size.width - 12
        self.editor.open(edit, x, y, width)
        self.update_preview(edit.initial)
        self.refresh_bars()

    def close_editor(self) -> tuple[Edit, str] | None:
        """열려 있는 편집을 닫는다. (편집, 입력한 값)."""
        if edit := self.editor.close():
            return edit, self.editor.value
        return self.window.close()

    def commit_edit(self) -> None:
        if closed := self.close_editor():
            edit, text = closed
            self.preview = {}
            self.return_focus()
            self.guard(edit.commit, text)

    def cancel_edit(self) -> None:
        if self.close_editor():
            self.preview = {}
            self.return_focus()
            self.leave_selection()
            self.refresh_all()
            self.say("편집 취소")

    def return_focus(self) -> None:
        back = self.panel if self._editing_in_panel and self.panel.display else self.grid
        self._editing_in_panel = False
        self.screen.set_focus(back)

    _editing_in_panel = False

    def update_preview(self, text: str) -> None:
        edit = self.editor.edit
        self.preview = edit.preview(text) if edit and edit.preview else {}
        self.grid.refresh()

    def edit_from_panel(self, key: str | None, long: bool = False) -> None:
        if key:
            old, self.col = self.col, key if self.layout.slot(key) else self.col
            self._editing_in_panel = True
            if not self.edit_cell(key, long=long):
                self._editing_in_panel, self.col = False, old

    def edit_cell(
        self, key: str, fresh: bool = False, caret: int | None = None, long: bool = False
    ) -> bool:
        """칸 하나를 편집한다. fresh면 빈 칸에서 시작한다. long이면 창을 띄운다."""
        row = self.session.current
        value = cells.raw(self.session.project, row, key)
        if value is None:
            self.say(f"{key} · 편집할 수 없는 칸", "error")
            return False
        value = "" if fresh else value
        caret = len(value) if caret is None else caret

        def commit(text: str) -> None:
            self.run_op(ops.op_set, Selection([row], [key]), text)

        note = f"{key} 편집 · Enter 확정 · Esc 취소"
        edit = Edit(self.session.cursor, key, value, caret, commit, None, note)
        if long or "\n" in value:  # 한 줄 입력창으로는 여러 줄을 고칠 수 없다
            many_lines = allows_line_breaks(self.registry[key]) or "\n" in value
            self.window.open(edit, f"{key} · {self.place_name(row)}", many_lines)
            self.refresh_bars()
        else:
            self.open_editor(edit)
        return True

    @staticmethod
    def place_name(row: Row) -> str:
        """편집 창의 제목에 쓰는 자리. 예: uart0/CTRL.EN"""
        owner = row.inst or row.map
        name = owner.name if owner else row.label
        name += f"/{row.reg.name}" if row.reg else ""
        return name + (f".{row.field.name}" if row.field else "")

    def edit_selection(self, change: Callable[[str], Callable[[str], str | None]], commit) -> None:
        """선택한 칸을 함께 편집한다. change(입력)(원래 값)이 미리보기 글자다."""
        first, last = self.row_range()
        rows, cols = self.session.rows[first : last + 1], self.block_cols()

        def preview(text: str) -> Preview:
            after, found = change(text), {}
            for n, row in enumerate(rows, first):
                for key in cols:
                    value = cells.raw(self.session.project, row, key)
                    if value is not None and (new := after(value)) is not None:
                        found[n, key] = new
            return found

        note = f"{cols[0]} 편집 · {len(rows)}행에 적용 (노란 칸 미리보기) · Enter 확정 · Esc 취소"
        self.open_editor(Edit(first, cols[0], "", 0, commit, preview, note))

    def do_edit(self, _: int | None) -> None:
        self.edit_cell(self.col, caret=self.char_at() if self.ui.unit == "char" else None)

    def do_edit_long(self, _: int | None) -> None:
        self.edit_cell(self.col, long=True)

    def do_append(self, _: int | None) -> None:
        if self.ui.unit == "char":
            self.edit_cell(self.col, caret=self.char_at() + 1)

    def do_change(self, _: int | None) -> None:
        if self.mode == "normal":
            self.edit_cell(self.col, fresh=True)
            return
        rows, cols = self.target_rows(), self.block_cols()
        if self.mode == "block" and self.ui.unit == "char":
            a, b = self.char_range()
            self.edit_selection(
                lambda text: lambda v: v[:a] + text + v[b + 1 :] if a < len(v) else None,
                lambda text: self.run_op(textops.op_change, rows, cols[0], a, b, text),
            )
        else:
            self.edit_selection(
                lambda text: lambda v: text,
                lambda text: self.run_op(ops.op_set, Selection(rows, cols), text),
            )

    def do_insert_front(self, _: int | None, front: bool = True) -> None:
        rows, cols = self.target_rows(), self.block_cols()
        if self.mode == "block" and self.ui.unit == "char":
            a, b = self.char_range()
            at = a if front else b + 1
            self.edit_selection(
                lambda text: lambda v: v[:at] + text + v[at:],
                lambda text: self.run_op(textops.op_insert, rows, cols[0], at, text),
            )
        else:
            self.edit_selection(
                lambda text: lambda v: text + v if front else v + text,
                lambda text: self.run_op(ops.op_affix, Selection(rows, cols), text, front),
            )

    def do_insert_back(self, _: int | None) -> None:
        self.do_insert_front(None, front=False)

    # ==== 편집 ============================================================
    def do_clear(self, n: int | None) -> None:
        rows = [self.session.current]
        if self.ui.unit == "char":
            a = self.char_at()
            self.run_op(textops.op_delete, rows, self.col, a, a + (n or 1) - 1)
        else:
            self.run_op(ops.op_clear, Selection(rows, [self.col]))

    def do_replace(self, _: int | None) -> None:
        if self.ui.unit == "char":
            self.pending = "r"

    def replace_char(self, char: str) -> None:
        a = self.char_at()
        self.run_op(textops.op_change, [self.session.current], self.col, a, a, char)

    def do_add(self, _: int | None) -> None:
        if self.run_op(ops.op_add, self.session.current).ok:
            self.col = "NAME"
            self.refresh_all()

    def do_delete(self, n: int | None) -> None:
        rows, cols = self.target_rows(n), self.block_cols()
        if self.mode != "block":
            self.run_op(ops.op_delete, rows)
        elif self.ui.unit == "char":
            self.run_op(textops.op_delete, rows, cols[0], *self.char_range())
        else:
            self.run_op(ops.op_clear, Selection(rows, cols))

    def do_yank(self, n: int | None) -> None:
        rows, cols, project = self.target_rows(n), self.block_cols(), self.session.project
        if self.mode != "block":
            clip = ops.yank(rows)
        elif self.ui.unit == "char":
            clip = textops.yank(project, rows, cols[0], *self.char_range())
        else:
            clip = ops.yank_block(project, Selection(rows, cols))
        self.clip = clip or self.clip
        self.leave_selection()
        self.refresh_all()
        self.say(ops.describe(clip), "info" if clip else "error")

    def do_paste(self, _: int | None) -> None:
        clip, session = self.clip, self.session
        if clip is None:
            self.show(fail("복사한 것이 없음"))
            return
        below, keys = session.rows[session.cursor :], self.layout.keys
        if clip.kind == "block":
            self.run_op(ops.op_paste_block, below, keys[keys.index(self.col) :], clip)
        elif clip.kind == "chars":
            self.run_op(textops.op_paste, below, self.col, self.char_at(), clip)
        else:
            self.run_op(ops.op_paste, session.current, clip)

    def do_shift_up(self, n: int | None, sign: int = 1) -> None:
        if self.mode == "block" and self.ui.unit == "char":
            return
        self.run_op(ops.op_shift, self.target_rows(), sign * (n or 1))

    def do_shift_down(self, n: int | None) -> None:
        self.do_shift_up(n, -1)

    def do_undo(self, n: int | None) -> None:
        for _ in range(n or 1):
            self.show(self.session.undo())
        self.refresh_all()

    def do_redo(self, n: int | None) -> None:
        for _ in range(n or 1):
            self.show(self.session.redo())
        self.refresh_all()

    def do_repeat(self, _: int | None) -> None:
        selection = Selection(self.target_rows(), self.block_cols())
        self.leave_selection()
        self.show(self.session.repeat(selection))
        self.refresh_all()

    # ==== 선택 ============================================================
    def start_selection(self, mode: str) -> None:
        if self.mode == mode:
            self.mode = "normal"
        else:
            if self.mode == "normal":
                self.char = self.char_at()
                self.anchor = (self.session.cursor, self.col, self.char)
            self.mode = mode
        self.refresh_all()

    def do_select_lines(self, _: int | None) -> None:
        self.start_selection("line")

    def do_select_block(self, _: int | None) -> None:
        self._last_block_key = time.monotonic()
        self.start_selection("block")

    def do_escape(self, _: int | None) -> None:
        self.mode, self.pending, self.count = "normal", "", ""
        self.say("")
        self.refresh_all()

    # ==== 찾기, 필터, 문제 ================================================
    def set_pattern(self, text: str, ignore_case: bool = False, exact: bool = False) -> None:
        self.pattern = Pattern.exact(text) if exact else Pattern(text, ignore_case)
        self.refresh_all(follow=False)

    def clear_pattern(self) -> None:
        self.pattern = None
        self.refresh_all(follow=False)

    def jump_to_match(self, step: int) -> None:
        if self.pattern is None:
            self.say("찾을 말이 없음 · / 로 찾기", "error")
            return
        match = find(self.session, self.pattern, self.columns.shown(self.view), step)
        if match is None:
            self.refresh_all()
            self.say(f"/{self.pattern.text} · 일치 없음", "error")
            return
        self.session.reveal(match.key)
        self.col, self.char = match.col, 0
        self.refresh_all()
        again = " · 처음부터 다시" if match.wrapped else ""
        place = f"{match.number}/{match.total}행"
        self.say(f"/{self.pattern.text} · {place} · n 다음 N 이전{again}")

    def do_find_next(self, n: int | None) -> None:
        for _ in range(n or 1):
            self.jump_to_match(1)

    def do_find_back(self, n: int | None) -> None:
        for _ in range(n or 1):
            self.jump_to_match(-1)

    def do_find_cell(self, _: int | None) -> None:
        text = search_text(self.session, self.session.current, self.col)
        if not text:
            self.say("빈 칸은 찾을 수 없음", "error")
            return
        self.set_pattern(text, exact=True)
        self.jump_to_match(1)

    def set_filter(self, text: str) -> None:
        try:
            query = parse_query(self.session, text)
        except QueryError as e:
            self.say(str(e), "error")
            return
        self.mode = "normal"
        self.filter_text = text.strip()
        self.session.set_matcher(query)
        self.refresh_all()
        rows = len(self.session.rows)
        self.say(f"필터 {self.filter_text} · {rows}행 · :nofilter 해제" if query else "필터 해제")

    def do_issue_next(self, n: int | None, step: int = 1) -> None:
        for _ in range(n or 1):
            issue = self.session.jump_to_issue(step)
        self.refresh_all()
        if issue is None:
            self.say("문제 없음")
        else:
            self.say(f"{issue.id} · {issue.message}", issue.level)

    def do_issue_back(self, n: int | None) -> None:
        self.do_issue_next(n, -1)

    def check(self) -> None:
        issues = self.session.revalidate()
        self.refresh_all()
        self.say(f"검사 · 오류 {issues.errors} · 경고 {issues.warnings} · :problems 목록")

    def show_problems(self) -> None:
        issues = self.session.issues.all
        if not issues:
            self.say("문제 없음")
            return
        lines = [
            f"{'E' if i.level == 'error' else 'W'} {i.id:16s} {i.path} · {i.message}"
            for i in issues
        ]
        self.push_screen(
            ListScreen(f"문제 {len(issues)}개 · Enter 이동", lines, issues), self.go_to
        )

    def go_to(self, issue: Any) -> None:
        if issue is not None:
            found = self.session.reveal_issue(issue)
            self.refresh_all()
            self.say(f"{issue.id} · {issue.message}" + ("" if found else " · 화면에 행이 없음"))

    # ==== 입력줄 ==========================================================
    def open_command(self, prompt: str) -> None:
        self.prompt = prompt
        self.query_one("#prompt", Static).update(prompt)
        self.command.start()
        self.command.display = True
        self.screen.set_focus(self.command)

    def close_command(self) -> None:
        self.prompt = ""
        self.query_one("#prompt", Static).update("")
        self.command.display = False
        self.screen.set_focus(self.grid)

    def submit_command(self, text: str) -> None:
        prompt = self.prompt
        self.close_command()
        self.say("")
        if prompt == ":":
            self.command.remember(text)  # 실패해도 고쳐 쓸 수 있게 먼저 남긴다
            self.guard(commands.run, self, text)
            self.mode = "normal"
        elif prompt == "\\":
            self.guard(self.set_filter, text)
        elif text:
            self.guard(self.set_pattern, text)
            self.guard(self.jump_to_match, 1)
        else:
            self.clear_pattern()
        if self.is_running:
            self.refresh_all()

    def complete_command(self, step: int) -> None:
        """Tab 완성. 파일을 받는 명령이면 후보를 돌며 고른다."""
        if self.prompt != ":":
            return
        line = self.command.value
        menu = self.file_menu
        if menu is None or menu.line != line:
            menu = FileMenu.start(line, self._beside_ip(""))
        if menu is None:
            self.command.fill(commands.complete(self, line))
            return
        if not menu.paths:
            self.say("맞는 파일이 없음", "error")
            return
        menu.move(step)
        self.file_menu = menu if len(menu.paths) > 1 else None
        self.command.fill(menu.line)

    def do_command(self, _: int | None) -> None:
        self.open_command(":")

    def do_find(self, _: int | None) -> None:
        self.open_command("/")

    def do_filter(self, _: int | None) -> None:
        self.open_command("\\")

    # ==== 겹치는 패널 =====================================================
    def do_help(self, _: int | None) -> None:
        lines = []
        for group in dict.fromkeys(k.group for k in KEYS):
            lines.append(f"── {group}")
            lines += [f"  {k.keys:18s} {k.help}" for k in KEYS if k.group == group]
        lines.append("── 명령")
        lines += [f"  :{usage:44s} {text}" for usage, text in COMMANDS]
        self.push_screen(ListScreen("도움말", lines))

    def show_yaml(self) -> None:
        text = dumps(self.session.project)
        self.push_screen(ListScreen("저장될 YAML", text.splitlines()))

    # ==== 파일 ============================================================
    def save(self, force: bool = False) -> bool:
        project = self.session.project
        if project.path is None:
            self.say("아직 파일 이름이 없음 · :w 이름 으로 저장", "error")
            return False
        try:
            written = projects.save(project, force)
        except projects.ChangedOnDisk:
            self.say("파일이 밖에서 바뀜 · 저장하지 않음 · :w! 덮어쓰기 · :e! 다시 읽기", "error")
            return False
        except OSError as e:
            self.say(f"저장하지 못함 · {e.strerror or e}", "error")
            return False
        self.session.mark_saved()
        autosave.discard(project)
        self.refresh_all()
        self.say(f"저장 · {project.path.name}" if written else "변경 없음 · 저장하지 않음")
        return True

    def save_as(self, file: str) -> bool:
        """이름 없이 시작한 IP에 이름을 정하고 처음 저장한다."""
        project, out = self.session.project, self._beside_ip(file)
        name = out.name.removesuffix(IP_SUFFIX)
        out = out.with_name(name + IP_SUFFIX)
        if project.path:
            self.say(f"이미 이름이 있음: {project.path.name} · :w 로 저장", "error")
            return False
        if not ops.IDENT.fullmatch(name):
            self.say(f"IP 이름으로 쓸 수 없음: {name} · 영문자, 숫자, _ 만", "error")
            return False
        if name in project.maps:
            self.say(f"맵 이름과 겹침: {name} · 다른 이름으로 저장", "error")
            return False
        if out.exists():
            self.say(f"{out.name} · 이미 있는 파일 · 다른 이름으로 저장", "error")
            return False
        untitled = project.name
        self.session.name_ip(name)
        project.path = out.resolve()
        if not self.save():
            self.session.name_ip(untitled)
            project.path = None
            return False
        ui_changed = repr(self.ui) != self._ui_before
        self.ui.ip, self.ui.path = name, UiState.file_for(project.path)
        self._ui_before = "" if ui_changed else repr(self.ui)
        self.refresh_all()
        return True

    def open_file(self, file: str, force: bool = False) -> None:
        """다른 IP 파일을 연다. force면 저장하지 않은 변경을 버린다."""
        old, path = self.session.project, self._beside_ip(file)
        if self.session.changes and not force:
            self.say("저장하지 않은 변경이 있음 · :w 저장 · :e! 파일 버리고 열기", "error")
            return
        try:
            project = projects.load(path, self.config_path)
        except (LoadError, OSError) as e:
            reason = getattr(e, "strerror", None) or e
            self.say(f"{path.name} · 열 수 없음 · {reason}", "error")
            return
        if old.path:
            autosave.discard(old)
        self.open_project(project)
        self.say(f"{project.path.name} · 열었음{self.unread_note()}")
        self.offer_recovery()

    def unread_note(self) -> str:
        """파일의 틀린 곳을 그대로 두고 열었다는 알림."""
        count = self.session.issues.unread
        return f" · 읽지 못한 곳 {count}개 · :problems 로 고치기" if count else ""

    def reload(self) -> None:
        project = self.session.project
        if project.path is None:
            self.say("다시 읽을 파일이 없음 · :e 파일 로 열기", "error")
            return
        try:
            fresh = projects.load(project.path, project.config.path)
        except (LoadError, OSError) as e:
            self.say(f"다시 읽지 못함 · {e}", "error")
            return
        autosave.discard(project)
        self.open_project(fresh)
        self.say(f"다시 읽음 · {fresh.path.name}{self.unread_note()}")

    def open_project(self, project: Project) -> None:
        saved = UiState.load(project.path, project.name)
        other_ip = (saved.path, saved.ip) != (self.ui.path, self.ui.ip)
        if other_ip:  # 화면 설정은 IP마다 따로 둔다
            self.save_ui()
            self.ui, self._ui_before = saved, repr(saved)
        self.session = Session(project)
        self.registry = project.config.registry
        self.columns = Columns(self.registry, project.config.views, self.ui)
        if other_ip:
            names = self.columns.names()
            self.view, self.col = self.ui.view if self.ui.view in names else names[0], "NAME"
        self.mode, self.filter_text = "normal", ""
        self.refresh_all()

    def autosave(self) -> None:
        """변경이 있으면 임시 저장한다(16장). 저장하거나 정상 종료하면 지운다."""
        if self.session.changes and self.session.project.path:
            try:
                autosave.write(self.session.project)
            except OSError:
                self.log_error(traceback.format_exc())

    def offer_recovery(self) -> None:
        project = self.session.project
        text = autosave.find(project) if project.path else None
        if text is None:
            return

        def answer(yes: bool | None) -> None:
            if yes:
                self.open_project(autosave.recover(project, text))
                self.say("복구함 · 아직 저장하지 않음 · :w 로 저장")
            else:
                autosave.discard(project)
                self.say("임시 저장을 버림")

        self.push_screen(Confirm("저장하지 않고 끝난 작업이 있음 · 복구할까요?"), answer)

    # ==== CSV =============================================================
    def _beside_ip(self, file: str) -> Path:
        """상대 경로는 열린 IP 파일이 있는 폴더가 기준이다."""
        path = self.session.project.path
        return (path.parent if path else Path.cwd()) / os.path.expanduser(file)

    def export_file(
        self,
        file: str,
        force: bool = False,
        columns: list[str] | None = None,
        flat: bool = False,
        maps: bool = False,
    ) -> None:
        project, out = self.session.project, self._beside_ip(file)
        if out.exists() and not force:
            self.say(f"{out.name} · 이미 있는 파일 · :export! 로 덮어쓰기", "error")
            return
        try:
            if out.suffix.lower() == ".html":
                gen.export_html(project, out)
            else:
                io_table.export_sheet(project, out, columns, flat, maps)
        except (io_table.TableError, gen.GenError, OSError) as e:
            reason = getattr(e, "strerror", None) or e
            self.say(f"{out.name} · 내보내지 못함 · {reason}", "error")
            return
        self.say(f"{out.name} · 내보냄 · 맵 {len(project.maps)}")

    def import_csv(self, file: str, name: str | None = None, base: int = 0) -> None:
        """시트로 새 IP 파일을 만들어 연다. 지금 IP 파일은 건드리지 않는다.

        읽을 수 없는 칸은 글자 그대로 저장되고, 연 뒤에 화면에서 고친다.
        """
        old, source = self.session.project, self._beside_ip(file)
        name = name or source.stem
        out = self._beside_ip(f"{name}.reg.yaml")
        if self.session.changes:
            how = ":w 저장 · :e! 버리기" if old.path else ":w 이름 으로 저장"
            self.say(f"저장하지 않은 변경이 있음 · {how}", "error")
            return
        if not ops.IDENT.fullmatch(name):
            self.say(f"IP 이름으로 쓸 수 없음: {name} · :import 파일.csv 이름", "error")
            return
        if out.exists():
            self.say(f"{out.name} · 이미 있는 파일 · :import 파일.csv 다른이름", "error")
            return
        try:
            result = io_table.import_sheet(source, name, base, True, old.config)
            # 다시 읽어 본 뒤에 쓴다. 열 수 없는 파일을 남기지 않는다
            project = loads(dumps(result.project), old.config)
            project.path = out.resolve()
            projects.save(project, force=True)
        except io_table.TableError as e:
            self.say(f"{source.name} · 문제 {len(e.problems)}개 · 새 IP를 만들지 않음", "error")
            self.push_screen(ListScreen(f"불러오지 못함 · {source.name}", e.problems))
            return
        except (LoadError, OSError) as e:
            reason = getattr(e, "strerror", None) or e
            self.say(f"{source.name} · 불러오지 못함 · {reason}", "error")
            return
        if old.path:
            autosave.discard(old)
        self.open_project(project)
        issues = self.session.issues
        self.say(f"{out.name} · 만들어 열었음 · 오류 {issues.errors} · 경고 {issues.warnings}")
        if result.warnings:
            title = f"불러오며 바꾸거나 버린 것 {len(result.warnings)}개"
            self.push_screen(ListScreen(title, result.warnings))

    # ==== 생성 ============================================================
    def show_header(self) -> None:
        regmap = self.session.current.map
        if regmap is None:
            self.say("맵 안의 행에서 :gen · 전체 생성은 :gen!", "error")
            return
        try:
            text = gen.c_header(self.session.project, regmap.name)
        except gen.GenError as e:
            self.say(str(e), "error")
            return
        self.push_screen(ListScreen(f"C 헤더 · {regmap.name}", text.splitlines()))

    def generate(self) -> None:
        try:
            paths = gen.generate(self.session.project)
        except (gen.GenError, OSError) as e:
            self.say(str(e), "error")
            return
        self.say(f"생성 {len(paths)}개 · {paths[0].name} 등" if len(paths) > 1 else
                 f"생성 1개 · {paths[0].name}")  # fmt: skip

    def show_csv(self) -> None:
        """:export로 쓸 내용을 그대로 보여 준다."""
        try:
            text = gen.csv_text(io_table.sheet_rows(self.session.project))
        except io_table.TableError as e:
            self.say(str(e), "error")
            return
        self.push_screen(ListScreen("CSV 미리보기", text.splitlines()))

    def show_diff(self) -> None:
        project = self.session.project
        lines = diff_lines(project.saved_text or "", dumps(project))
        if lines:
            self.push_screen(ListScreen("저장 이후 변경", lines))
        else:
            self.say("저장 이후 변경 없음")

    def quit(self) -> None:
        if self.session.project.path:
            autosave.discard(self.session.project)
        self.save_ui()
        self.exit(return_code=0)

    def save_ui(self) -> None:
        """이름 없는 IP의 화면 설정은 남기지 않는다."""
        if self.session.project.path and repr(self.ui) != self._ui_before:
            try:
                self.ui.save()
            except OSError:
                self.log_error(traceback.format_exc())
