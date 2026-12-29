"""입력줄에서 파일 이름 고르기. vim의 wildmenu처럼 Tab으로 후보를 돈다."""

from __future__ import annotations

import os
import re
import shlex
import unicodedata
from pathlib import Path

from rich.cells import cell_len
from rich.text import Text

from . import theme
from .bars import bar_text
from .grid import fit

# 파일 이름을 받는 명령과 보여 줄 파일
_COMMAND = re.compile(r"(\s*(e!?|import|export!?)\s+)(.*)", re.S)
_SUFFIX = {"e": ".reg.yaml", "import": ".csv", "export": (".csv", ".html")}
PICKED = theme.cursor
MARK = 2  # 앞뒤에 더 있다는 표시(<, >)의 폭


def _unquote(text: str) -> str | None:
    """치고 있는 인자의 뜻. 인자가 하나가 아니면 None. 따옴표는 아직 열려 있어도 된다."""
    for end in ("", '"', "'"):
        try:
            words = shlex.split(text + "x" + end)  # x: 뒤에 이어 칠 글자
        except ValueError:
            continue
        return words[0][:-1] if len(words) == 1 else None
    return None


def _quote(text: str) -> str:
    return re.sub(r"([\s\"'\\])", r"\\\1", text)


def _nfc(text: str) -> str:
    """macOS는 한글 이름을 풀어서 돌려주기도 한다."""
    return unicodedata.normalize("NFC", text)


def candidates(base: Path, text: str, suffix: str | tuple[str, ...]) -> list[str]:
    """text로 시작하는 경로들. 폴더와 suffix로 끝나는 파일만, 폴더에는 /를 붙인다."""
    head, slash, start = text.rpartition("/")
    if text == "~" or start == "..":
        return [text + "/"]
    try:
        entries = list(os.scandir(base / os.path.expanduser(head + slash)))
    except (OSError, ValueError):
        return []
    names = []
    for entry in entries:
        if entry.name.startswith(".") and not start.startswith("."):
            continue
        if entry.is_dir():
            names.append(entry.name + "/")
        elif entry.name.lower().endswith(suffix) and entry.is_file():
            names.append(entry.name)
    names.sort(key=lambda n: (_nfc(n).casefold(), n))
    start = _nfc(start)
    found = [n for n in names if _nfc(n).startswith(start)]
    # 대소문자까지 맞는 것이 없으면 구분하지 않고 찾는다
    found = found or [n for n in names if _nfc(n).casefold().startswith(start.casefold())]
    return [head + slash + n for n in found]


class FileMenu:
    """후보들과 지금 고른 것. index가 -1이면 직접 친 글자다."""

    def __init__(self, typed: str, lead: str, paths: list[str]):
        self.typed, self.lead, self.paths = typed, lead, paths
        self.index = -1

    @classmethod
    def start(cls, line: str, base: Path) -> FileMenu | None:
        """파일 이름을 칠 자리가 아니면 None."""
        match = _COMMAND.fullmatch(line)
        text = _unquote(match[3]) if match else None
        if text is None:
            return None
        return cls(line, match[1], candidates(base, text, _SUFFIX[match[2].rstrip("!")]))

    @property
    def line(self) -> str:
        """입력줄에 넣을 글자."""
        return self.typed if self.index < 0 else self.lead + _quote(self.paths[self.index])

    @property
    def on_folder(self) -> bool:
        return self.index >= 0 and self.paths[self.index].endswith("/")

    def move(self, step: int) -> None:
        """다음이나 이전 후보. 끝을 넘으면 직접 친 글자를 거쳐 돌아온다."""
        self.index = (self.index + 1 + step) % (len(self.paths) + 1) - 1

    def bar(self, width: int) -> Text:
        """상태줄 자리에 그리는 한 줄. 고른 것이 있는 쪽(page)만 보여 준다."""
        names = [self._label(p) for p in self.paths]
        count = f" {max(0, self.index + 1)}/{len(names)} "
        room = max(1, width - len(count) - 2 * MARK)
        first = last = used = 0
        for n, name in enumerate(names):
            size = cell_len(name) + 2
            if used and used + size > room:
                if n > self.index:
                    break
                first, used = n, 0
            used, last = used + size, n
        parts: list = ["< " if first else "  "]
        for n in range(first, last + 1):
            name = names[n] if cell_len(names[n]) + 2 <= room else fit(names[n], max(1, room - 2))
            parts.append((f" {name} ", PICKED if n == self.index else ""))
        text = bar_text(*parts)
        end = (" >" if last + 1 < len(names) else "  ") + count
        text.append(" " * max(0, width - text.cell_len - len(end)) + end)
        return text

    @staticmethod
    def _label(path: str) -> str:
        """마지막 이름만. 폴더는 /까지."""
        name = path.rstrip("/").rpartition("/")[2] + ("/" if path.endswith("/") else "")
        return fit(_nfc(name), cell_len(_nfc(name)))
