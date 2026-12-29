"""접기 상태에 따라 화면에 나열할 행 목록을 만든다. TUI 사양 8장."""

from collections.abc import Collection
from dataclasses import dataclass
from operator import attrgetter
from typing import Protocol

from .model import Field, Instance, Project, Register, RegMap

LEVELS = {"top": "I", "inst": "I", "arr": "I", "elem": "I", "map": "I", "reg": "R", "field": "F"}


_by_offset = attrgetter("offset")
_by_lsb = attrgetter("lsb")


@dataclass(slots=True)
class Row:
    key: str  # 접기와 커서 복원에 쓰는 이름(8.2)
    kind: str  # top | inst | arr | elem | map(인스턴스가 없는 맵) | reg | field
    depth: int
    inst: Instance | None = None  # 최상위와 인스턴스가 없는 맵, 그 안의 행은 None
    index: int = 0  # 배열 요소 번호
    map: RegMap | None = None
    reg: Register | None = None
    field: Field | None = None

    @property
    def level(self) -> str:
        return LEVELS[self.kind]

    @property
    def obj(self) -> Field | Register | Instance | RegMap | None:
        """이 행이 나타내는 객체. 최상위 행이면 None."""
        return self.field or self.reg or self.inst or self.map


def has_children(project: Project, row: Row) -> bool:
    """펼치면 나올 행이 있는지."""
    if row.kind == "top":
        return bool(project.top.instances or project.maps)
    if row.kind == "field":
        return False
    if row.kind == "reg":
        return bool(row.reg.fields)
    if row.kind == "arr":
        return row.map is not None
    return bool(row.map and row.map.registers)


class Matcher(Protocol):
    """필터(12.5). 레지스터마다 보여 줄 필드를 고른다."""

    def begin(self) -> None:
        """행 목록을 새로 만들기 직전에 부른다. 데이터가 바뀌었을 수 있다."""

    def match(
        self, inst: Instance | None, index: int, parent: str, regmap: RegMap, reg: Register
    ) -> tuple[bool, list[Field] | None]:
        """(보일지, 자동으로 펼쳐 보일 필드들). 필드가 None이면 접기 상태를 따른다."""


def field_key(fld: Field) -> str:
    return f"reserved@{fld.lsb}" if fld.name == "reserved" else fld.name


def _unique(keys: list[str]) -> list[str]:
    """겹친 이름은 뒤에 ~2, ~3을 붙여 행마다 다른 키를 갖게 한다."""
    if len(set(keys)) == len(keys):
        return keys
    seen: dict[str, int] = {}
    found = []
    for key in keys:
        seen[key] = seen.get(key, 0) + 1
        found.append(f"{key}~{seen[key]}" if seen[key] > 1 else key)
    return found


def instance_keys(project: Project) -> list[tuple[str, Instance]]:
    """(행 키, 인스턴스). 화면에 보이는 순서."""
    instances = sorted(project.top.instances, key=_by_offset)
    keys = _unique([f"{project.top.name}/{i.name}" for i in instances])
    return list(zip(keys, instances, strict=True))


def unplaced_maps(project: Project) -> list[tuple[str, RegMap]]:
    """(행 키, 맵). 인스턴스가 없어 따로 보여 주는 맵. 파일에 적힌 순서."""
    used = {inst.map for inst in project.top.instances}
    top = project.top.name
    return [(f"{top}/({m.name})", m) for m in project.maps.values() if m.name not in used]


def register_key(parent: str, register: Register) -> str:
    return f"{parent}#r{register.uid}"


def ancestors(key: str) -> list[str]:
    """이 행이 보이려면 열려 있어야 하는 행들의 키. 바깥쪽부터."""
    head, _, tail = key.partition("#")
    top, _, inst = head.partition("/")
    found = [top] if inst else []
    if inst.endswith("]"):
        found.append(head[: head.rindex("[")])
    if tail:
        found.append(head)
        register, dot, _ = tail.partition(".")
        if dot:
            found.append(f"{head}#{register}")
    return found


def label(row: Row) -> str:
    """이름 칸에 보일 글자(들여쓰기와 접기 표시 제외)."""
    if row.kind == "field":
        return row.field.name
    if row.kind == "reg":
        return row.reg.name
    if row.kind == "top":
        return row.key
    if row.kind == "map":
        return f"{row.map.name} (배치 안 됨)"
    suffix = {"arr": f"[0:{row.inst.dim - 1}]", "elem": f"[{row.index}]"}.get(row.kind, "")
    return f"{row.inst.name}{suffix} : {row.inst.map}"


def build_rows(
    project: Project, opened: Collection[str], matcher: Matcher | None = None
) -> list[Row]:
    """화면 행 목록. matcher가 있으면 일치하는 레지스터와 그 조상만 넣는다."""
    top = project.top
    rows = [Row(top.name, "top", 0)]
    if top.name not in opened and matcher is None:
        return rows
    if matcher is not None:
        matcher.begin()
    children = {m.name: sorted(m.registers, key=_by_offset) for m in project.maps.values()}

    def add_map(parent: str, depth: int, inst: Instance | None, index: int, regmap: RegMap) -> None:
        for register in children[regmap.name]:
            shown_fields, forced = None, False
            if matcher is not None:
                shown, matched = matcher.match(inst, index, parent, regmap, register)
                if not shown:
                    continue
                if matched is not None:
                    shown_fields, forced = {id(f) for f in matched}, True
            key = register_key(parent, register)
            rows.append(Row(key, "reg", depth, inst, index, regmap, register))
            if forced or key in opened:
                fields = sorted(register.fields, key=_by_lsb)
                for name, fld in zip(_unique([field_key(f) for f in fields]), fields, strict=True):
                    if shown_fields is None or id(fld) in shown_fields:
                        fkey = f"{key}.{name}"
                        rows.append(
                            Row(fkey, "field", depth + 1, inst, index, regmap, register, fld)
                        )

    def add(row: Row, fill) -> None:
        """행을 넣고 열려 있으면 자식을 채운다. 필터 중에는 자식이 없으면 행도 뺀다."""
        rows.append(row)
        if matcher is not None:
            before = len(rows)
            fill()
            if len(rows) == before:
                rows.pop()
        elif row.key in opened:
            fill()

    for key, inst in instance_keys(project):
        regmap = project.maps.get(inst.map)
        if regmap is None:
            if matcher is None:
                rows.append(Row(key, "arr" if inst.dim > 1 else "inst", 1, inst))
        elif inst.dim == 1:
            row = Row(key, "inst", 1, inst, 0, regmap)
            add(row, lambda k=key, i=inst, m=regmap: add_map(k, 2, i, 0, m))
        else:

            def add_elements(key=key, inst=inst, regmap=regmap) -> None:
                for n in range(inst.dim):
                    ekey = f"{key}[{n}]"
                    row = Row(ekey, "elem", 2, inst, n, regmap)
                    add(row, lambda k=ekey, n=n: add_map(k, 3, inst, n, regmap))

            add(Row(key, "arr", 1, inst, 0, regmap), add_elements)
    for key, regmap in unplaced_maps(project):
        add(Row(key, "map", 1, None, 0, regmap), lambda k=key, m=regmap: add_map(k, 2, None, 0, m))
    return rows


def all_open(project: Project) -> set[str]:
    """zR: 자식을 가질 수 있는 모든 행의 키."""
    top = project.top.name
    opened = {top}
    for key, inst in instance_keys(project):
        opened.add(key)
        regmap = project.maps.get(inst.map)
        elements = [key] if inst.dim == 1 else [f"{key}[{n}]" for n in range(inst.dim)]
        opened.update(elements)
        if regmap:
            uids = [r.uid for r in regmap.registers]
            opened.update(f"{e}#r{uid}" for e in elements for uid in uids)
    for key, regmap in unplaced_maps(project):
        opened.add(key)
        opened.update(register_key(key, r) for r in regmap.registers)
    return opened
