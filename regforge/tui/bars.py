"""상단 막대, 뷰 막대, 상태줄. TUI 사양 9.1."""

from __future__ import annotations

from collections.abc import Callable

from rich.text import Text
from textual.widget import Widget
from textual.widgets import Input

from . import theme


class Bar(Widget):
    """함수가 돌려주는 글자를 한 줄로 그린다."""

    def __init__(self, content: Callable[[], Text], id: str):
        super().__init__(id=id)
        self.content = content

    def render(self) -> Text:
        text = self.content()
        text.no_wrap, text.overflow = True, "crop"
        return text


class CommandInput(Input):
    """맨 아래 입력줄. `:` 명령, `/` 찾기, `\\` 필터를 함께 쓴다."""

    def __init__(self) -> None:
        super().__init__(id="command", compact=True, select_on_focus=False)


def bar_text(*parts: tuple[str, object] | str) -> Text:
    return Text.assemble(*parts, style=theme.bar)
