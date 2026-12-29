"""필터 문법. TUI 사양 12.5."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from . import cells, numfmt
from .model import Field, Instance, Register, RegMap
from .tree import Row


class QueryError(ValueError):
    """필터를 해석할 수 없는 이유."""


Test = Callable[[Row], bool]


@dataclass
class Condition:
    register: Test  # 레지스터 자체가 조건을 만족하는지
    field: Test  # 필드가 조건을 만족하는지
    placed: bool = False  # 결과가 인스턴스에 따라 달라지는지(in:, ADDR)
    prepare: Callable[[], None] = lambda: None  # 행 목록을 만들 때마다 먼저 부른다


def _never(_: Row) -> bool:
    return False


class Query:
    """tree.Matcher. 필드는 모든 조건을 자기나 자기 레지스터가 만족하면 일치한다."""

    def __init__(self, conditions: list[Condition]):
        self.conditions = conditions
        self._cache: dict[tuple[int, int], tuple[bool, list[bool]]] = {}

    def begin(self) -> None:
        """같은 정의를 쓰는 인스턴스끼리만 결과를 나눠 쓴다. 편집 뒤에는 다시 계산한다."""
        self._cache.clear()
        for condition in self.conditions:
            condition.prepare()

    def match(
        self, inst: Instance | None, index: int, parent: str, regmap: RegMap, reg: Register
    ) -> tuple[bool, list[Field] | None]:
        row = Row(parent, "reg", 0, inst, index, regmap, reg)
        whole, alive = True, [True] * len(reg.fields)
        for n, condition in enumerate(self.conditions):
            found = None if condition.placed else self._cache.get((n, reg.uid))
            if found is None:
                found = self._evaluate(condition, row)
                if not condition.placed:
                    self._cache[n, reg.uid] = found
            whole = whole and found[0]
            if not found[0]:
                alive = [a and f for a, f in zip(alive, found[1], strict=True)]
                if not any(alive):
                    return False, None
        if whole:
            return True, None
        return True, [f for f, a in zip(reg.fields, alive, strict=True) if a]

    @staticmethod
    def _evaluate(condition: Condition, row: Row) -> tuple[bool, list[bool]]:
        if condition.register(row):
            return True, []
        rows = (
            Row(row.key, "field", 0, row.inst, row.index, row.map, row.reg, f)
            for f in row.reg.fields
        )
        return False, [condition.field(r) for r in rows]


def parse_query(context: cells.Context, text: str) -> Query | None:
    """필터 문장을 해석한다. 비어 있으면 None(필터 해제)."""
    conditions = [_condition(context, word) for word in text.split()]
    return Query(conditions) if conditions else None


def _condition(context: cells.Context, word: str) -> Condition:
    m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)(!=|:|~)(.*)", word)
    if not m:
        return _by_name(word)
    name, operator, value = m[1].lower(), m[2], m[3]
    if operator == ":":
        if name == "acc":
            wanted = set(value.upper().split(","))
            return Condition(_never, lambda r: r.field.sw.upper() in wanted)
        if name == "in":
            return _in(value)
        if name == "err":
            return Condition(
                lambda r: bool(context.issues.of(r.reg)),
                lambda r: bool(context.issues.of(r.field)),
            )
        if name == "chg":
            changed: set[int] = set()

            def prepare() -> None:
                changed.clear()
                changed.update(context.project.history.changed_since_save())

            return Condition(
                lambda r: id(r.reg) in changed, lambda r: id(r.field) in changed, prepare=prepare
            )
        if name in ("has", "empty"):
            want = name == "has"
            return _by_column(context, value, lambda text: bool(text) == want)
    if operator == "~":
        return _by_column(context, m[1], lambda text: value.lower() in text.lower())
    want = operator == ":"
    return _by_column(context, m[1], lambda text: _same(text, value) == want)


def _by_name(word: str) -> Condition:
    word = word.lower()
    return Condition(lambda r: word in r.reg.name.lower(), lambda r: word in r.field.name.lower())


def _in(pattern: str) -> Condition:
    """`in:uart*`. 배열은 이름만 적으면 모든 요소가 맞는다."""
    regex = re.compile(re.escape(pattern).replace(r"\*", ".*").replace(r"\?", "."), re.I)

    def test(row: Row) -> bool:
        path = row.key.partition("/")[2]
        return bool(regex.fullmatch(path) or regex.fullmatch((row.inst or row.map).name))

    return Condition(test, test, placed=True)


def _by_column(context: cells.Context, key: str, accept: Callable[[str], bool]) -> Condition:
    key = key.upper()
    attr = context.project.config.registry.get(key)
    if attr is None:
        raise QueryError(f"없는 열: {key or '(비어 있음)'}")

    def test(row: Row) -> bool:
        return accept(cells.cell(context, row, key).text)

    if attr.levels == "I":  # MAP처럼 인스턴스에만 있는 열

        def on_instance(row: Row) -> bool:
            kind = "inst" if row.inst else "map"
            return test(Row(row.key, kind, 0, row.inst, row.index, row.map))

        return Condition(on_instance, on_instance, placed=True)
    return Condition(
        test if "R" in attr.levels else _never,
        test if "F" in attr.levels else _never,
        placed=key == "ADDR",
    )


def _same(text: str, value: str) -> bool:
    if text.lower() == value.lower():
        return True
    try:
        return numfmt.parse(text) == numfmt.parse(value)
    except ValueError:
        return False
