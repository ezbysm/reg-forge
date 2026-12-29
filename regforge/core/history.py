"""실행 취소와 다시 실행. TUI 사양 7.10.

연산이 고칠 객체를 touch()로 알리면 그 객체의 앞뒤 상태만 기록한다. 맵 전체를
복사하지 않으므로 레지스터가 수천 개여도 기록이 작다.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

LIMIT = 200
_SESSION_ONLY = {
    "path",
    "config",
    "tail",
    "saved_text",
    "disk_stamp",
    "repairs",
    "history",
}  # Project에서 되돌리지 않는 것
# IP 이름은 파일을 저장하며 정한다. 경로처럼 실행 취소로 되돌리지 않는다
_FILE_OWNED = {"Project": {"name"}, "Top": {"name"}}


def _snapshot(obj: Any) -> dict[str, Any]:
    state = {}
    skipped = _SESSION_ONLY | _FILE_OWNED.get(type(obj).__name__, set())
    for key, value in vars(obj).items():
        if key not in skipped:
            state[key] = value.copy() if isinstance(value, list | dict) else value
    return state


def _restore(obj: Any, state: dict[str, Any]) -> None:
    for key, value in state.items():
        setattr(obj, key, value.copy() if isinstance(value, list | dict) else value)


@dataclass
class Record:
    label: str
    changes: list[tuple[Any, dict, dict]]  # (객체, 앞 상태, 뒤 상태)
    maps: set[str]  # 다시 검사할 맵


class Transaction:
    def __init__(self) -> None:
        self.before: dict[int, tuple[Any, dict]] = {}
        self.maps: set[str] = set()

    def touch(self, obj: Any, map_name: str | None = None) -> None:
        """obj를 고치기 직전에 부른다."""
        if id(obj) not in self.before:
            self.before[id(obj)] = (obj, _snapshot(obj))
        if map_name:
            self.maps.add(map_name)


class History:
    def __init__(self) -> None:
        self._undo: list[Record] = []
        self._redo: list[Record] = []
        self._distance = 0  # 저장한 상태에서 떨어진 단계 수
        self._unreachable = False  # 저장한 상태로 되돌아갈 수 없게 되었는지
        self._saved: dict[int, tuple[Any, dict | None]] = {}  # 저장 이후 바뀐 객체의 저장 당시 상태

    @contextmanager
    def record(self, label: str) -> Iterator[Transaction]:
        """연산 하나를 실행 취소 한 번으로 묶는다. 예외가 나면 원래대로 되돌린다."""
        tx = Transaction()
        try:
            yield tx
        except BaseException:
            for obj, state in tx.before.values():
                _restore(obj, state)
            raise
        changes = [(o, b, a) for o, b in tx.before.values() if (a := _snapshot(o)) != b]
        if not changes:
            return
        for obj, before, _ in changes:
            self._saved.setdefault(id(obj), (obj, before))
        self._undo.append(Record(label, changes, tx.maps))
        del self._undo[:-LIMIT]
        self._redo.clear()
        if self._distance < 0:
            self._unreachable, self._distance = True, -self._distance
        self._distance += 1

    def _move(self, source: list, target: list, after: bool) -> Record | None:
        if not source:
            return None
        record = source.pop()
        for obj, before, later in record.changes:
            self._saved.setdefault(id(obj), (obj, later if not after else before))
            _restore(obj, later if after else before)
        target.append(record)
        self._distance += 1 if after else -1
        return record

    def undo(self) -> Record | None:
        return self._move(self._undo, self._redo, after=False)

    def redo(self) -> Record | None:
        return self._move(self._redo, self._undo, after=True)

    def forget_redo(self) -> None:
        self._redo.clear()

    @property
    def changes(self) -> int:
        """저장한 뒤로 바뀐 단계 수."""
        return abs(self._distance) + self._unreachable

    def mark_unsaved(self) -> None:
        """기록에 없는 변경이 있음을 알린다(임시 저장 복구)."""
        self._unreachable = True

    def mark_saved(self) -> None:
        self._distance, self._unreachable = 0, False
        self._saved.clear()

    def changed_since_save(self) -> set[int]:
        """저장한 상태와 달라졌거나 새로 생긴 객체들의 id()."""
        changed = set()
        for key, (obj, saved) in self._saved.items():
            now = _snapshot(obj)
            if now != saved:
                changed.add(key)
            for name in ("registers", "fields", "instances"):
                old = {id(o) for o in saved.get(name, ())}
                changed.update(id(o) for o in now.get(name, ()) if id(o) not in old)
        return changed
