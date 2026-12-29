"""그 자리 편집 입력창(INSERT). TUI 사양 9.11."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rich.cells import cell_len
from textual.widgets import Input

Preview = dict[tuple[int, str], str]


@dataclass
class Edit:
    row: int  # 입력창을 띄울 행 번호
    key: str
    initial: str
    caret: int
    commit: Callable[[str], None]
    preview: Callable[[str], Preview] | None  # 블록 편집이면 다른 칸에 보일 결과
    note: str  # 상태줄에 보일 설명


class CellEditor(Input):
    def __init__(self) -> None:
        super().__init__(id="editor", compact=True, select_on_focus=False)
        self.edit: Edit | None = None
        self.base_width = 8

    def open(self, edit: Edit, x: int, y: int, width: int) -> None:
        self.edit = edit
        self.base_width = width
        self.styles.offset = (x - 1, y)  # 테두리 한 칸
        self.display = True
        self.value = edit.initial
        self.cursor_position = edit.caret
        self.fit_width()
        self.screen.set_focus(self)

    def close(self) -> Edit | None:
        edit, self.edit = self.edit, None
        self.display = False
        return edit

    def fit_width(self) -> None:
        """입력이 칸보다 길면 오른쪽으로 늘리되 화면 끝을 넘지 않는다."""
        room = self.app.size.width - int(self.styles.offset.x.value)
        self.styles.width = max(4, min(room, max(self.base_width, cell_len(self.value) + 1) + 2))

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if self.edit:
            self.fit_width()
            self.app.update_preview(self.value)

    def on_blur(self) -> None:
        # 터미널 창이 뒤로 갔을 때의 blur는 확정이 아니다
        if self.edit and self.app.app_focus:
            self.app.commit_edit()
