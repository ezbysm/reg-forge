"""칸 하나의 값: 편집하는 원래 글자(raw)와 화면에 보이는 글자(cell). TUI 사양 5.2."""

from typing import Any, NamedTuple, Protocol

from . import numfmt
from .cellfmt import ACCESS, FIELD_TYPES
from .model import Instance, Project, RegMap, Top
from .tree import Row, label
from .validate import Issue, Issues

_OF_MAP = ("SIZE", "TITLE", "DESC")  # 인스턴스 행에서 맵 정의를 가리키는 열


class Context(Protocol):
    project: Project
    issues: Issues


class Cell(NamedTuple):
    text: str
    dim: bool = False  # 요약값, 기본값, 계산값
    bad: bool = False  # 읽지 못해 적힌 그대로 보여 주는 값


def target(project: Project, row: Row, key: str) -> Any:
    """이 칸을 고치면 바뀌는 객체. 편집할 수 없는 칸이면 None."""
    attr = project.config.registry.get(key)
    if attr is None or attr.derived:
        return None
    if row.kind == "top":
        return project.top if key in ("OFF", "DESC") else None
    if row.level not in attr.levels or (key == "TYPE" and row.kind != "field"):
        return None
    if row.level == "I":
        if key in _OF_MAP or (row.kind == "map" and key == "NAME"):
            return row.map
        return None if row.kind == "elem" else row.inst
    return row.reg if row.kind == "reg" else row.field


def attr_text(value: Any, type_: str) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int) and type_ == "hex":
        return numfmt.format_reset(value)
    return str(value)


def raw(project: Project, row: Row, key: str) -> str | None:
    """편집을 시작할 때 채울 글자. 편집할 수 없는 칸이면 None."""
    obj = target(project, row, key)
    if obj is None:
        return None
    if key in obj.bad:
        return obj.bad[key]
    match key:
        case "NAME" | "MAP" | "TITLE":
            return getattr(obj, key.lower())
        case "DESC":
            return obj.description
        case "OFF":
            if isinstance(obj, Top):
                return numfmt.format_word(obj.base)
            return numfmt.format_offset(obj.offset)
        case "SIZE":
            return numfmt.format_short_size(obj.size)
        case "DIM":
            return str(obj.dim)
        case "STRIDE":
            return numfmt.format_size(obj.stride) if obj.stride else ""
        case "TYPE" | "SW":
            return getattr(obj, key.lower())
        case "BITS":
            return bits_text(obj)
        case "RESET":
            return reset_text(obj)
    return attr_text(obj.attrs.get(key), project.config.registry[key].type)


def bits_text(fld) -> str:
    if "BITS" in fld.bad:
        return fld.bad["BITS"]
    return str(fld.lsb) if fld.msb == fld.lsb else f"{fld.msb}:{fld.lsb}"


def reset_text(fld) -> str:
    if "RESET" in fld.bad:
        return fld.bad["RESET"]
    return "" if fld.reset is None else numfmt.format_reset(fld.reset)


def cell(context: Context, row: Row, key: str) -> Cell:
    """화면에 보이는 글자. NAME은 들여쓰기와 접기 표시를 뺀 것."""
    project = context.project
    if key == "NAME":
        return Cell(label(row))
    if key == "CHK":
        return Cell(check_text(context, row))
    if _is_unknown(project, row, key):
        return Cell("")
    if (obj := target(project, row, key)) is not None and key in obj.bad:
        return Cell(obj.bad[key], bad=True)
    special = _SPECIAL[row.level](project, row, key)
    if special is not None:
        return special
    text = raw(project, row, key)
    if text is None:
        return Cell("")
    attr = project.config.registry[key]
    if text == "" and attr.default not in (None, False):
        return Cell(attr_text(attr.default, attr.type), True)
    if key == "TYPE":
        return Cell(text, text == attr.default, text not in FIELD_TYPES)
    if key == "SW":
        return Cell(text, bad=text not in ACCESS)
    if attr.type == "bool" and text == "false":
        return Cell("")
    return Cell(text)


def _is_unknown(project: Project, row: Row, key: str) -> bool:
    """읽지 못한 값에서 계산되어 보여 줄 수 없는 칸."""
    top, inst, reg = project.top, row.inst, row.reg
    if key == "ADDR":
        if row.kind == "top":
            return "OFF" in top.bad
        if inst is None:  # 배치하지 않은 맵
            return True
        in_array = inst.dim > 1 and ("STRIDE" in inst.bad or bool(row.map and row.map.bad))
        return "OFF" in top.bad or "OFF" in inst.bad or in_array or bool(reg and reg.bad)
    if row.kind == "elem" and key in ("OFF", "STRIDE"):
        return "STRIDE" in inst.bad or bool(row.map.bad)
    if row.kind == "reg" and key == "RESET":
        return any(f.bad for f in reg.fields)
    return row.kind == "field" and key == "W" and "BITS" in row.field.bad


def _instance_cell(project: Project, row: Row, key: str) -> Cell | None:
    inst: Instance | None = row.inst
    if row.kind == "top":
        if key == "ADDR":
            return Cell(numfmt.format_word(project.top.base), True)
        if key == "SIZE":
            return Cell(numfmt.format_short_size(1 << project.top.addr_width), True)
        return None
    size = row.map.size if row.map else 0
    match key:
        case "ADDR":
            address = project.top.base + inst.offset + row.index * (inst.stride or size)
            return Cell(numfmt.format_word(address), True)
        case "TYPE":
            return Cell("addressmap", True)
        case "OFF" if row.kind == "elem":
            return Cell("+" + numfmt.format_offset(row.index * (inst.stride or size)), True)
        case "MAP" if row.kind == "elem":
            return Cell(inst.map, True)
        case "DIM" if row.kind != "arr":
            return Cell("")
        case "STRIDE":
            if row.kind != "arr":
                return Cell("")
            return Cell(numfmt.format_size(inst.stride or size), not inst.stride)
    return None


def _register_cell(project: Project, row: Row, key: str) -> Cell | None:
    reg = row.reg
    match key:
        case "ADDR":
            return Cell(numfmt.format_word(project.address(row.inst, reg, row.index)), True)
        case "TYPE":
            return Cell("register", True)
        case "BITS":
            return Cell(f"{reg.used_bits}/32", True)
        case "W":
            return Cell("32", True)
        case "SW":
            kinds = {f.sw for f in reg.fields}
            return Cell(kinds.pop() if len(kinds) == 1 else "혼합" if kinds else "", True)
        case "RESET":
            return Cell("" if reg.reset is None else numfmt.format_word(reg.reset), True)
        case "C_NAME":
            return Cell(project.c_name(row.map, reg), True)
    return None


def _field_cell(project: Project, row: Row, key: str) -> Cell | None:
    if key == "W":
        return Cell(str(row.field.width), True)
    if key == "C_NAME":
        return Cell(project.c_name(row.map, row.reg, row.field), True)
    return None


_SPECIAL = {"I": _instance_cell, "R": _register_cell, "F": _field_cell}


# ---- CHK(10.3) -----------------------------------------------------------
def _short(issue: Issue) -> str:
    return f"{'E' if issue.level == 'error' else 'W'} {issue.message}"


def own_issues(context: Context, row: Row) -> list[Issue]:
    obj = row.obj or context.project.top
    return context.issues.of(obj) if row.kind != "elem" else []


def inner_level(context: Context, row: Row) -> str | None:
    """자기와 바로 아래 내용의 가장 높은 문제 수준. NAME 색에 쓴다."""
    found = own_issues(context, row)
    if row.kind == "reg":
        found = found + [i for f in row.reg.fields for i in context.issues.of(f)]
    levels = {i.level for i in found}
    return "error" if "error" in levels else "warning" if levels else None


def check_text(context: Context, row: Row) -> str:
    issues = context.issues
    if row.kind == "top":
        return f"E {issues.errors} · W {issues.warnings}"
    own = own_issues(context, row)
    inside = issues.in_map(row.map.name) if row.kind == "map" else 0
    if own and not (inside and all(i.level != "error" for i in own)):
        return _short(min(own, key=lambda i: i.level != "error"))
    if row.kind == "reg":
        inner = [i for f in row.reg.fields for i in issues.of(f)]
        if inner:
            mark = "E" if any(i.level == "error" for i in inner) else "W"
            return f"{mark} 필드 {len(inner)}"
    elif row.level == "I" and isinstance(row.map, RegMap):
        count = issues.in_map(row.map.name) + len(issues.of(row.map))
        if count:
            return f"! 내부 {count}"
    return ""
