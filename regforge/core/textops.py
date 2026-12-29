"""문자 단위 편집. TUI 사양 7.15.

글자 위치는 칸의 원래 값 기준으로 0부터 세고, 블록의 a와 b는 둘 다 포함한다.
"""

from collections.abc import Callable

from . import cells
from .model import Project
from .ops import Clip, OpResult, edit_cells, fail
from .tree import Row


def _edit(
    project: Project,
    rows: list[Row],
    key: str,
    label: str,
    verb: str,
    change: Callable[[str], str | None],
) -> OpResult:
    """change가 None을 돌려주면 그 행은 그대로 두고 세지 않는다."""
    edits = []
    for row in rows:
        value = cells.raw(project, row, key)
        if value is None:
            edits.append((row, key, None))
        elif (new := change(value)) is not None:
            edits.append((row, key, new))
    return edit_cells(project, label, edits, lambda n: f"{verb} {n}칸", "바꿀 글자가 없음")


def op_delete(project: Project, rows: list[Row], key: str, a: int, b: int) -> OpResult:
    return _edit(
        project, rows, key, "글자 지우기", "글자 지움",
        lambda v: v[:a] + v[b + 1 :] if a < len(v) else None,
    )  # fmt: skip


def op_change(project: Project, rows: list[Row], key: str, a: int, b: int, text: str) -> OpResult:
    return _edit(
        project, rows, key, "글자 바꾸기", "글자 바꿈",
        lambda v: v[:a] + text + v[b + 1 :] if a < len(v) else None,
    )  # fmt: skip


def op_insert(project: Project, rows: list[Row], key: str, at: int, text: str) -> OpResult:
    """앞에 넣기는 at=a, 뒤에 넣기는 at=b+1. 값이 짧으면 끝에 넣는다."""
    if not text:
        return fail("넣을 글자가 없음")
    return _edit(
        project, rows, key, "글자 넣기", "글자 넣음",
        lambda v: v[:at] + text + v[at:],
    )  # fmt: skip


def yank(project: Project, rows: list[Row], key: str, a: int, b: int) -> Clip:
    return Clip("chars", [(cells.raw(project, r, key) or "")[a : b + 1] for r in rows])


def op_paste(project: Project, rows: list[Row], key: str, at: int, clip: Clip) -> OpResult:
    """rows는 커서 행부터 아래의 화면 행. 커서 글자 뒤에 한 줄씩 넣는다."""
    edits = []
    for row, text in zip(rows, clip.data, strict=False):
        value = cells.raw(project, row, key)
        new = None if value is None else value[: at + 1] + text + value[at + 1 :]
        edits.append((row, key, new))
    return edit_cells(project, "글자 붙여넣기", edits, lambda n: f"글자 붙여넣기 {n}칸")
