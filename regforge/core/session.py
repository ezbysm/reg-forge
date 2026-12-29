"""열린 IP 파일 하나의 편집 상태: 검사 결과, 접기, 필터, 행 목록, 커서 행.

화면(tui)은 이 객체를 그리고, 데이터는 apply()로 연산을 불러서만 바꾼다.
"""

from collections.abc import Callable
from typing import Any

from .model import Project
from .ops import REPEATABLE, ROW_OPS, OpResult, Selection, fail
from .tree import Matcher, Row, all_open, ancestors, build_rows
from .validate import Issue, Issues, validate


class Session:
    def __init__(self, project: Project):
        self.project = project
        self.opened: set[str] = {project.top.name}
        self.matcher: Matcher | None = None
        self.issues: Issues = validate(project)
        self.rows: list[Row] = []
        self.cursor = 0
        self._last: tuple[Callable, list[str], tuple] | None = None
        self.rebuild()

    # ---- 행 목록과 커서 ----
    @property
    def current(self) -> Row:
        return self.rows[self.cursor]

    def rebuild(self) -> None:
        """행 목록을 다시 만든다. 커서는 같은 객체에, 없으면 같은 번호에 둔다."""
        old = self.rows[self.cursor] if self.rows else None
        self.rows = build_rows(self.project, self.opened, self.matcher)
        if old is not None:
            place = (old.kind, id(old.inst), old.index, id(old.reg), id(old.field))
            for n, row in enumerate(self.rows):
                if (row.kind, id(row.inst), row.index, id(row.reg), id(row.field)) == place:
                    self.cursor = n
                    return
        self.cursor = min(self.cursor, len(self.rows) - 1)

    def all_rows(self) -> list[Row]:
        """접기와 상관없이 모두 펼친 행 목록. 필터가 있으면 그 안에서만."""
        return build_rows(self.project, all_open(self.project), self.matcher)

    def move_to(self, row: Row) -> None:
        self.cursor = self.rows.index(row)

    def reveal(self, key: str) -> bool:
        """조상들을 열고 그 행으로 커서를 옮긴다."""
        found = self._find(key)
        if found is None:
            self.opened.update(ancestors(key))
            self.rebuild()
            found = self._find(key)
        if found is not None:
            self.cursor = found
        return found is not None

    def _find(self, key: str) -> int | None:
        return next((n for n, r in enumerate(self.rows) if r.key == key), None)

    # ---- 접기 ----
    def toggle(self) -> None:
        row = self.current
        if row.kind != "field":
            self.fold(row.key in self.opened)

    def fold(self, close: bool) -> None:
        row = self.current
        if row.kind == "field":
            if not close:
                return
            key = ancestors(row.key)[-1]
            self.cursor = self._find(key)
            self.opened.discard(key)
        elif close:
            self.opened.discard(row.key)
        else:
            self.opened.add(row.key)
        self.rebuild()

    def open_all(self) -> None:
        self.opened = all_open(self.project)
        self.rebuild()

    def close_all(self) -> None:
        keys = [*ancestors(self.current.key), self.current.key]
        self.opened = {self.project.top.name}
        self.rebuild()
        self.cursor = self._find(keys[min(1, len(keys) - 1)]) or 0

    def set_matcher(self, matcher: Matcher | None) -> None:
        self.matcher = matcher
        self.rebuild()

    # ---- 문제(10.4) ----
    def revalidate(self) -> Issues:
        self.issues = validate(self.project)
        return self.issues

    def _issue_rows(self) -> list[tuple[int, str, Issue]]:
        """(전체 순회 번호, 행 키, 문제). 같은 문제는 설정이 없으면 처음 나오는 곳만."""
        found, seen = [], set()
        for n, row in enumerate(self.all_rows()):
            if row.kind == "elem":
                own = []
            else:
                own = self.issues.of(row.field or row.reg or row.inst or self.project.top)
                if row.level == "I" and row.map:
                    own = own + self.issues.of(row.map)
            for issue in own:
                if self.project.config.jump_each_instance or id(issue) not in seen:
                    seen.add(id(issue))
                    found.append((n, row.key, issue))
                    break
        return found

    def jump_to_issue(self, step: int) -> Issue | None:
        """다음(1)이나 이전(-1) 문제 행으로 커서를 옮긴다. 끝을 넘으면 처음으로 돌아간다."""
        found = self._issue_rows()
        if not found:
            return None
        here = self.current.key
        position = next((n for n, r in enumerate(self.all_rows()) if r.key == here), 0)
        if step > 0:
            target = next((f for f in found if f[0] > position), found[0])
        else:
            target = next((f for f in reversed(found) if f[0] < position), found[-1])
        self.reveal(target[1])
        return target[2]

    def reveal_issue(self, issue: Issue) -> bool:
        """문제가 있는 객체가 처음 나오는 행으로 간다. 그런 행이 없으면 False."""
        for row in self.all_rows():
            if issue.obj in (row.field, row.reg, row.inst, row.map if row.level == "I" else None):
                own = row.field or row.reg or (row.inst if issue.obj is row.inst else row.map)
                if own is issue.obj:
                    return self.reveal(row.key)
        return False

    # ---- 연산 ----
    def apply(self, operation: Callable[..., OpResult], *args: Any) -> OpResult:
        """연산을 실행하고 검사와 행 목록을 맞춘다."""
        names = self._instance_names()
        result = operation(self.project, *args)
        if operation in REPEATABLE and result.ok:
            cols = [] if operation in ROW_OPS else args[0].cols
            self._last = (operation, cols, args[1:])
        if result.ok:
            self._refresh(result.touched_maps, names)
            if result.new_cursor:
                self.reveal(result.new_cursor)
        return result

    def repeat(self, sel: Selection) -> OpResult:
        """마지막 set·shift·clear·affix를 sel의 행에 다시 적용한다(7.9)."""
        if self._last is None:
            return fail("반복할 변경이 없음")
        operation, cols, rest = self._last
        target = sel.rows if operation in ROW_OPS else Selection(sel.rows, cols)
        return self.apply(operation, target, *rest)

    def undo(self) -> OpResult:
        return self._travel(self.project.history.undo, "실행 취소", "되돌릴 변경이 없음")

    def redo(self) -> OpResult:
        return self._travel(self.project.history.redo, "다시 실행", "다시 실행할 변경이 없음")

    def _travel(self, move: Callable, verb: str, nothing: str) -> OpResult:
        names = self._instance_names()
        record = move()
        if record is None:
            return fail(nothing)
        self._refresh(record.maps, names)
        return OpResult(1, 0, f"{verb}: {record.label}", touched_maps=record.maps)

    def _instance_names(self) -> dict[int, str]:
        return {i.uid: i.name for i in self.project.top.instances}

    def _refresh(self, maps: set[str], old_names: dict[int, str]) -> None:
        for inst in self.project.top.instances:
            old = old_names.get(inst.uid, inst.name)
            if old != inst.name:
                self._rename_open(old, inst.name)
        self.issues = validate(self.project, self.issues, maps)
        self.rebuild()

    def _rename_open(self, old: str, new: str) -> None:
        """인스턴스 이름이 바뀌어도 접기 상태를 유지한다."""
        prefix = f"{self.project.top.name}/{old}"
        for key in [k for k in self.opened if k.startswith(prefix)]:
            rest = key[len(prefix) :]
            if rest[:1] in ("", "[", "#"):
                self.opened.remove(key)
                self.opened.add(f"{self.project.top.name}/{new}{rest}")

    # ---- 저장 ----
    def name_ip(self, name: str) -> None:
        """이름 없이 시작한 IP에 이름을 정한다. 접기 상태를 유지한다."""
        project, old = self.project, self.project.top.name
        project.name = project.top.name = name
        project.history.forget_redo()  # 새 이름과 같은 맵이 되살아나지 않게 한다
        self.opened = {name + key[len(old) :] for key in self.opened}
        self.revalidate()
        self.rebuild()

    @property
    def changes(self) -> int:
        return self.project.history.changes

    def mark_saved(self) -> None:
        self.project.history.mark_saved()
