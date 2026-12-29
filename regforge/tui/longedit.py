"""긴 내용을 고치는 편집 창. TUI 사양 9.14."""

from __future__ import annotations

from textual.geometry import Size
from textual.widgets import TextArea

from .celledit import Edit

NEW_LINE = ("shift+enter", "ctrl+j")  # Shift-Enter를 Enter와 구분하지 못하는 단말은 Ctrl-J


class LongEditor(TextArea):
    """표 위에 겹치는 여러 줄 입력창. 긴 줄은 창 폭에서 넘긴다."""

    def __init__(self) -> None:
        super().__init__(id="window", soft_wrap=True, highlight_cursor_line=False)
        self.current: Edit | None = None
        self.many_lines = False

    def open(self, edit: Edit, title: str, many_lines: bool) -> None:
        """many_lines가 아니면 값에 줄바꿈을 넣지 않는다."""
        self.current, self.many_lines = edit, many_lines
        breaks = " · Shift-Enter(또는 Ctrl-J) 줄바꿈" if many_lines else ""
        self.border_title = title
        self.border_subtitle = f"Enter 확정{breaks} · Esc 취소"
        self.fit_screen(self.app.size)
        self.display = True
        self.load_text(edit.initial)
        self.move_cursor(self.document.get_location_from_index(edit.caret))
        self.screen.set_focus(self)

    def close(self) -> tuple[Edit, str] | None:
        """(편집, 입력한 값). 닫혀 있었으면 None."""
        edit, self.current = self.current, None
        self.display = False
        if edit is None:
            return None
        return edit, ("\n" if self.many_lines else " ").join(self.document.lines)

    def fit_screen(self, screen: Size) -> None:
        """화면 가운데에 둔다. 좁은 화면에서는 화면을 다 쓴다."""
        width = min(screen.width, max(60, min(100, screen.width * 4 // 5)))
        height = min(screen.height - 1, max(10, screen.height // 2))
        self.styles.width, self.styles.height = width, height
        self.styles.offset = ((screen.width - width) // 2, (screen.height - 1 - height) // 2)

    def new_line(self) -> None:
        if self.many_lines:
            self.insert("\n")

    def on_blur(self) -> None:
        # 터미널 창이 뒤로 갔을 때의 blur는 확정이 아니다
        if self.current and self.app.app_focus:
            self.app.commit_edit()
