"""상단 막대, 뷰 막대, 상태줄. TUI 사양 9.1."""

from __future__ import annotations

from collections.abc import Callable

from rich.text import Text
from textual.widget import Widget
from textual.widgets import Input

from . import theme

HISTORY = 100  # 다시 부를 수 있는 `:` 명령의 수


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
        self.past: list[str] = []  # 실행한 `:` 명령. 마지막이 가장 최근이다
        self.at = 0  # past에서 보고 있는 자리. 끝이면 새로 치는 줄
        self.draft = ""  # 화살표를 누르기 전에 치던 글자

    def start(self) -> None:
        """빈 줄에서 새로 시작한다."""
        self.value, self.draft, self.at = "", "", len(self.past)

    def fill(self, text: str) -> None:
        self.value = text
        self.cursor_position = len(text)

    def remember(self, text: str) -> None:
        """실행한 명령을 남긴다. 같은 명령은 가장 최근 것 하나만 둔다."""
        if text := text.strip():
            self.past = [*(p for p in self.past if p != text), text][-HISTORY:]

    def recall(self, step: int) -> None:
        """이전(-1)이나 다음(+1) 명령을 보인다. 끝을 지나면 치던 글자로 돌아온다."""
        if self.at == len(self.past):
            self.draft = self.value
        self.at = min(max(self.at + step, 0), len(self.past))
        self.fill([*self.past, self.draft][self.at])


def bar_text(*parts: tuple[str, object] | str) -> Text:
    return Text.assemble(*parts, style=theme.bar)
