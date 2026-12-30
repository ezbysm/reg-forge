"""편집 연산. TUI 사양 7장.

화면은 데이터를 직접 고치지 않고 이 모듈(과 textops, search)의 op_ 함수만 부른다.
연산 하나는 실행 취소 한 번이고, 결과는 상태줄에 보일 OpResult로 돌려준다.
"""

import copy
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from . import cellfmt, cells, numfmt
from .attrs import SIGNAL_TYPES, AttrDef
from .history import Transaction
from .model import Field, Instance, Project, Register, RegMap, Top, free_name, new_uid
from .tree import Row, field_key

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
RESERVED = "reserved"


@dataclass
class Selection:
    rows: list[Row]
    cols: list[str]


@dataclass
class OpResult:
    ok: int  # 바뀐 대상 수
    skipped: int = 0  # 해당 없음·잘못된 값으로 건너뛴 수
    message: str = ""
    level: str = "info"  # "info" | "error"
    touched_maps: set[str] = field(default_factory=set)
    new_cursor: str | None = None  # 커서를 옮길 행의 키


@dataclass
class Clip:
    """복사한 것. 마지막에 복사한 것 하나만 보관한다."""

    kind: str  # "registers" | "fields" | "block" | "chars"
    data: list[Any]


class CellError(ValueError):
    """값이 맞지 않아 칸을 바꾸지 못한 이유."""


# ==== 공통 ================================================================
def fail(message: str, skipped: int = 0) -> OpResult:
    return OpResult(0, skipped, message, "error")


def shared_note(project: Project, maps: Iterable[str]) -> str:
    """둘 이상이 쓰는 맵을 바꿨다는 알림(4.3)."""
    usage = project.usage()
    shared = [f"{name} → {usage[name]}곳" for name in sorted(maps) if usage.get(name, 0) > 1]
    return f" · 공유 정의 수정: {', '.join(shared)}" if shared else ""


def done(project: Project, tx: Transaction, ok: int, skipped: int, message: str, **extra):
    text = message + shared_note(project, tx.maps)
    return OpResult(ok, skipped, text, "info", set(tx.maps), **extra)


Edit = tuple[Row, str, str | None]  # (행, 열, 새 글자). None이면 건너뛴다


def edit_cells(
    project: Project,
    label: str,
    edits: Iterable[Edit],
    summary: Callable[[int], str],
    nothing: str = "바꿀 수 있는 칸이 없음",
) -> OpResult:
    """칸마다 값을 검증해 넣는다. 같은 정의는 한 번만 바꾼다(7.2)."""
    ok = skipped = 0
    reason, seen = "", set()
    with project.history.record(label) as tx:
        for row, key, text in edits:
            obj = cells.target(project, row, key)
            if obj is not None:
                if (id(obj), key) in seen:
                    continue
                seen.add((id(obj), key))
            try:
                if text is None:
                    skipped += 1
                    continue
                set_cell(project, tx, row, key, text)
                ok += 1
            except CellError as e:
                skipped += 1
                reason = str(e) or reason
        note = f" ({reason})" if reason else ""
        if ok:
            return done(project, tx, ok, skipped, f"{summary(ok)} · 건너뜀 {skipped}{note}")
    return fail(f"{reason} · 건너뜀 {skipped}" if reason else nothing, skipped)


# ==== 칸 하나 바꾸기 ======================================================
_EXAMPLES = {
    "port": "port: 이름, port: 이름[7:4]",
    "net": "port: 이름, field: 레지스터.필드",
    "net_active": "port: 이름, port activelow: 이름",
    "mux": "port: a[1:0], port: b[2:0]",
    "override": "port: 이름, field: 레지스터.필드",
    "bits": "7:4",
}


def _format_error(type_: str) -> CellError:
    return CellError(f"형식 오류 · 예: {_EXAMPLES[type_]}")


def _number(text: str) -> int:
    try:
        value = numfmt.parse(text)
    except ValueError as e:
        raise CellError(str(e)) from None
    if value < 0:
        raise CellError("음수는 쓸 수 없음")
    return value


def set_cell(project: Project, tx: Transaction, row: Row, key: str, text: str) -> None:
    """칸 하나를 바꾼다. 바꿀 수 없으면 아무것도 고치지 않고 CellError."""
    text = text.strip() if key != "DESC" else text
    if row.kind == "elem" and key == "OFF":
        raise CellError("배열 요소는 STRIDE로 결정")
    obj = cells.target(project, row, key)
    if obj is None:
        raise CellError("")
    map_name = row.map.name if row.map and not isinstance(obj, Instance) else None

    def put(name: str, value: Any) -> None:
        tx.touch(obj, map_name)
        setattr(obj, name, value)
        obj.bad.pop(key, None)

    match key:
        case "NAME":
            check_name(project, row, obj, text)
            if isinstance(obj, RegMap):
                _rename_map(project, tx, obj, text)
            else:
                put("name", text)
        case "TITLE":
            put("title", text)
        case "DESC":
            put("description", text)
        case "OFF":
            put("base" if isinstance(obj, Top) else "offset", _number(text))
        case "MAP":
            if text not in project.maps:
                raise CellError(f"없는 맵 {text}")
            put("map", text)
        case "SIZE":
            size = _number(text)
            if size < 1:
                raise CellError("크기는 0보다 커야 함")
            put("size", size)
        case "DIM":
            dim = _number(text)
            if dim < 1:
                raise CellError("DIM은 1 이상이어야 함")
            put("dim", dim)
        case "STRIDE":
            put("stride", _number(text) if text else 0)
        case "TYPE":
            if text and text.lower() not in cellfmt.FIELD_TYPES:
                raise CellError(f"허용 값: {' '.join(cellfmt.FIELD_TYPES)}")
            put("type", text.lower() or cellfmt.FIELD_TYPES[0])
        case "SW":
            if text.upper() not in cellfmt.ACCESS:
                raise CellError(f"허용 값: {' '.join(list(cellfmt.ACCESS)[:6])} …")
            put("sw", text.upper())
        case "BITS":
            msb, lsb = parse_bits(text)
            tx.touch(row.reg, map_name)
            put("msb", msb)
            put("lsb", lsb)
            row.reg.sort_fields()
        case "RESET":
            is_binary = re.fullmatch(r"0[bB][01]+", text)
            put("reset", None if not text else int(text, 2) if is_binary else _number(text))
        case _:
            value = parse_attr(project.config.registry[key], text)
            attrs = {k: v for k, v in obj.attrs.items() if k != key}
            put("attrs", attrs if value is None else attrs | {key: value})


def parse_bits(text: str) -> tuple[int, int]:
    body = text[1:-1] if text.startswith("[") and text.endswith("]") else text
    m = re.fullmatch(r"\s*([0-9]+)\s*(?::\s*([0-9]+)\s*)?", body)
    if not m:
        raise _format_error("bits")
    a, b = int(m[1]), int(m[2] or m[1])
    return max(a, b), min(a, b)


def parse_attr(attr: AttrDef, text: str) -> Any:
    """attrs에 넣을 값. 빈 글자는 None(지움)."""
    if not text:
        return None
    if attr.key == "VOL":
        try:
            return cellfmt.volatile(text)
        except ValueError:
            raise CellError("허용 값: true false calculate") from None
    if attr.type in SIGNAL_TYPES or attr.type == "bits":
        parser = {
            "port": cellfmt.clock if attr.key == "CLK" else cellfmt.port,
            "net": cellfmt.net,
            "net_active": cellfmt.net_with_active,
            "mux": cellfmt.mux_selection,
            "override": cellfmt.override_enable if attr.key == "OVR_EN" else cellfmt.override_value,
            "bits": cellfmt.position,
        }[attr.type]
        try:
            parser(text)
        except ValueError:
            raise _format_error(attr.type) from None
        return text
    if attr.type == "bool":
        if text.lower() not in ("true", "false"):
            raise CellError("허용 값: true false")
        return True if text.lower() == "true" else None
    if attr.type in ("int", "hex"):
        return _number(text)
    if attr.choices is not None:
        if text not in map(str, attr.choices):
            raise CellError(f"허용 값: {' '.join(map(str, attr.choices))}")
        return next(c for c in attr.choices if str(c) == text)
    return text


def check_name(project: Project, row: Row, obj: Any, name: str) -> None:
    if isinstance(obj, Field):
        try:
            cellfmt.object_identifier(name)
        except ValueError:
            raise CellError(f"이름 형식 오류 {name}") from None
        siblings: Iterable[Any] = row.reg.fields
    else:
        if not IDENT.fullmatch(name):
            raise CellError(f"이름 형식 오류 {name}")
        if isinstance(obj, RegMap):
            siblings = [project.top, *project.maps.values()]
        else:
            siblings = row.map.registers if isinstance(obj, Register) else project.top.instances
    is_free = isinstance(obj, Field) and name == RESERVED
    if not is_free and any(o.name == name for o in siblings if o is not obj):
        raise CellError(f"이름 중복 {name}")


# ==== 7.3, 7.12, 7.13 칸 값 ===============================================
def op_set(project: Project, sel: Selection, value: str) -> OpResult:
    old_base = project.top.base
    edits = [(row, key, value) for row in sel.rows for key in sel.cols]
    label = f"{','.join(sel.cols)}={value}"
    result = edit_cells(project, label, edits, lambda n: f"적용 {n}")
    if result.ok == 1 and project.top.base != old_base:
        result.message = f"base {numfmt.format_word(project.top.base)} · 주소 전체 이동"
    return result


def op_clear(project: Project, sel: Selection) -> OpResult:
    edits = [(row, key, "") for row in sel.rows for key in sel.cols]
    nothing = "비울 수 있는 칸이 없음 (이름·비트·SW·OFF는 비울 수 없음)"
    result = edit_cells(project, "칸 비우기", edits, lambda n: f"비움 {n}칸")
    return result if result.ok else fail(nothing, result.skipped)


def op_affix(project: Project, sel: Selection, text: str, front: bool) -> OpResult:
    if not text:
        return fail("붙일 글자가 없음")

    def joined(row: Row, key: str) -> str | None:
        value = cells.raw(project, row, key)
        return None if value is None else text + value if front else value + text

    edits = [(row, key, joined(row, key)) for row in sel.rows for key in sel.cols]
    where = "앞에" if front else "뒤에"
    return edit_cells(project, f"{where} {text}", edits, lambda n: f"{where} 붙임 {n}칸")


# ==== 7.4 삭제 ============================================================
def _unique(rows: Iterable[Row], pick: Callable[[Row], Any]) -> list[tuple[Row, Any]]:
    found = {}
    for row in rows:
        found.setdefault(id(pick(row)), (row, pick(row)))
    return list(found.values())


def _split(rows: list[Row]) -> tuple[list, list, list, int]:
    """(레지스터, 필드, 인스턴스, 건너뛴 수). 선택된 상위 객체에 딸린 것은 따로 세지 않는다."""
    instances = _unique([r for r in rows if r.kind in ("inst", "arr")], lambda r: r.inst)
    whole = {id(i) for _, i in instances}
    registers = _unique(
        [r for r in rows if r.kind == "reg" and id(r.inst) not in whole], lambda r: r.reg
    )
    taken = {id(reg) for _, reg in registers}
    loose = [r for r in rows if r.kind == "field" and id(r.inst) not in whole]
    fields = _unique([r for r in loose if id(r.reg) not in taken], lambda r: r.field)
    skipped = sum(r.kind in ("top", "elem", "map") for r in rows)
    return registers, fields, instances, skipped


def op_delete(project: Project, rows: list[Row]) -> OpResult:
    maps = [r.map for r in rows if r.kind == "map"]  # 배치하지 않은 맵은 정의를 지운다
    gone_maps = {id(m) for m in maps}
    registers, fields, instances, skipped = _split([r for r in rows if id(r.map) not in gone_maps])
    if not (registers or fields or instances or maps):
        return fail("삭제할 수 없는 행", skipped)
    visible = {id(r.reg) for r in rows if r.kind == "field"}
    with project.history.record("삭제") as tx:
        for row, reg in registers:
            tx.touch(row.map, row.map.name)
            row.map.registers = [r for r in row.map.registers if r is not reg]
        for row, fld in fields:
            tx.touch(row.reg, row.map.name)
            row.reg.fields = [f for f in row.reg.fields if f is not fld]
        if instances:
            gone = {id(i) for _, i in instances}
            tx.touch(project.top)
            project.top.instances = [i for i in project.top.instances if id(i) not in gone]
        if maps:
            tx.touch(project)
            project.maps = {n: m for n, m in project.maps.items() if id(m) not in gone_maps}
        folded = sum(len(reg.fields) for _, reg in registers if id(reg) not in visible)
        parts = []
        if registers:
            parts.append(
                f"레지스터 {len(registers)}" + (f" (접힌 필드 {folded}개 포함)" if folded else "")
            )
        parts += [f"필드 {len(fields)}"] if fields else []
        parts += [f"인스턴스 {len(instances)}"] if instances else []
        parts += [f"맵 {len(maps)}"] if maps else []
        parts += [f"건너뜀 {skipped}"] if skipped else []
        count = len(registers) + len(fields) + len(instances) + len(maps)
        return done(project, tx, count, skipped, "삭제: " + " · ".join(parts))


# ==== 7.5 이동, 7.8 순번 ==================================================
def _shift(project: Project, rows: list[Row], label: str, step: Callable[[Row], int]) -> OpResult:
    registers, fields, instances, skipped = _split(rows)
    ok = 0
    with project.history.record(label) as tx:
        for row, obj in registers + instances:
            if "OFF" in obj.bad:
                skipped += 1
                continue
            offset = max(0, obj.offset + step(row))
            tx.touch(obj, row.map.name if row.kind == "reg" else None)
            obj.offset = offset
            ok += 1
        moved = [(row, fld, step(row)) for row, fld in fields]
        for row, fld, amount in moved:
            if "BITS" in fld.bad or not (0 <= fld.lsb + amount and fld.msb + amount <= 31):
                skipped += 1
                continue
            tx.touch(row.reg, row.map.name)
            tx.touch(fld, row.map.name)
            fld.msb, fld.lsb = fld.msb + amount, fld.lsb + amount
            ok += 1
        for row, _ in fields:
            row.reg.sort_fields()
        if ok:
            text = f"이동 {ok} · 건너뜀 {skipped}" if skipped else f"이동 {ok}"
            return done(project, tx, ok, skipped, f"{text} ({label})")
    return fail("이동할 수 있는 행이 없음", skipped)


def op_shift(project: Project, rows: list[Row], n: int) -> OpResult:
    """단위만큼 이동: 레지스터 4바이트, 필드 1비트, 인스턴스는 맵 크기."""

    def step(row: Row) -> int:
        if row.level == "I":
            return n * (row.map.size if row.map else 0)
        return n * 4 if row.kind == "reg" else n

    return _shift(project, rows, f"{n:+d}단위", step)


def op_shift_by(project: Project, rows: list[Row], amount: int) -> OpResult:
    sign = "-" if amount < 0 else "+"
    return _shift(project, rows, f"{sign}0x{abs(amount):X}", lambda _: amount)


def op_seq(project: Project, rows: list[Row], start: int, step: int = 4) -> OpResult:
    registers = _unique([r for r in rows if r.kind == "reg"], lambda r: r.reg)
    if not registers:
        return fail("레지스터를 선택해야 함")
    if start < 0 or start + step * (len(registers) - 1) < 0:
        return fail("오프셋이 0보다 작아짐")
    with project.history.record(f"순번 {numfmt.format_offset(start)}") as tx:
        for n, (row, reg) in enumerate(registers):
            tx.touch(reg, row.map.name)
            reg.offset = start + n * step
            reg.bad.pop("OFF", None)
        last = numfmt.format_offset(start + (len(registers) - 1) * step)
        text = f"순번 할당 {len(registers)}개 · {numfmt.format_offset(start)}~{last}"
        return done(project, tx, len(registers), 0, text)


# ==== 7.6 추가 ============================================================
def _free_offset(regmap: RegMap, start: int) -> int | None:
    """start부터 비어 있는 첫 4바이트 정렬 자리."""
    placed = [r.offset for r in regmap.registers if not r.bad]
    used = {o // 4 for offset in placed for o in (offset, offset + 3)}
    word = (start + 3) // 4
    while word in used:
        word += 1
    return word * 4 if word * 4 + 4 <= regmap.size else None


def _free_bits(reg: Register, width: int) -> int | None:
    used = 0
    for fld in reg.fields:
        used |= fld.mask
    for lsb in range(33 - width):
        if not used & ((1 << width) - 1) << lsb:
            return lsb
    return None


_NO_TOP = "최상위에는 레지스터를 둘 수 없음 · :inst 로 인스턴스 추가"


def _element(row: Row, top: str) -> str:
    """새 레지스터가 보일 인스턴스 행의 키. 배열 행이면 첫 요소."""
    if row.kind in ("reg", "field"):
        return row.key.partition("#")[0]
    return f"{row.key}[0]" if row.kind == "arr" else row.key


def op_add(project: Project, row: Row) -> OpResult:
    if row.kind == "top":
        return fail(_NO_TOP)
    if row.map is None:
        return fail(f"없는 맵 {row.inst.map}")
    parent = _element(row, project.top.name)
    if row.kind == "field":
        lsb = _free_bits(row.reg, 1)
        if lsb is None:
            return fail("빈 비트가 없음")
        fld = Field(free_name({f.name for f in row.reg.fields}, "NEW_F"), lsb, lsb, "RW")
        with project.history.record("필드 추가") as tx:
            tx.touch(row.reg, row.map.name)
            row.reg.fields = [*row.reg.fields, fld]
            row.reg.sort_fields()
            cursor = f"{parent}#r{row.reg.uid}.{field_key(fld)}"
            text = f"필드 추가 [{lsb}] · i 로 이름 편집"
            return done(project, tx, 1, 0, text, new_cursor=cursor)
    offset = _free_offset(row.map, row.reg.offset + 4 if row.kind == "reg" else 0)
    if offset is None:
        return fail("맵에 빈 자리가 없음 · SIZE 를 늘리거나 앞쪽을 정리")
    name = free_name({r.name for r in row.map.registers}, "NEW_REG")
    reg = Register(new_uid(), name, offset, [Field("DATA", 31, 0, "RW", reset=0)])
    with project.history.record("레지스터 추가") as tx:
        tx.touch(row.map, row.map.name)
        row.map.registers = [*row.map.registers, reg]
        text = f"레지스터 추가 {numfmt.format_offset(offset)} · i 로 이름 편집"
        return done(project, tx, 1, 0, text, new_cursor=f"{parent}#r{reg.uid}")


# ==== 7.7 행 복사와 붙여넣기 ==============================================
def _clone(obj: Any) -> Any:
    """주석을 뺀 깊은 복사."""
    new = copy.deepcopy(obj)
    new.trivia = {}
    if isinstance(new, Register):
        new.uid = new_uid()
        new.fields = [_clone(f) for f in new.fields]
    return new


def yank(rows: list[Row]) -> Clip | None:
    """레지스터 행이 있으면 레지스터들을, 아니면 필드들을 복사한다."""
    registers = _unique([r for r in rows if r.kind == "reg"], lambda r: r.reg)
    if registers:
        return Clip("registers", [_clone(reg) for _, reg in registers])
    fields = _unique([r for r in rows if r.kind == "field"], lambda r: r.field)
    return Clip("fields", [_clone(fld) for _, fld in fields]) if fields else None


def describe(clip: Clip | None) -> str:
    if clip is None:
        return "복사할 레지스터·필드가 없음"
    match clip.kind:
        case "registers":
            return f"레지스터 {len(clip.data)}개 복사 · p 로 붙여넣기"
        case "fields":
            return f"필드 {len(clip.data)}개 복사 · p 로 붙여넣기"
        case "block":
            size = f"{len(clip.data)}행 × {len(clip.data[0])}열"
            return f"블록 복사 {size} · 붙일 칸 맨 위 왼쪽에서 p"
    return f"글자 블록 복사 {len(clip.data)}행 · p 로 붙여넣기"


def _base(name: str) -> str:
    return name.partition("[")[0]


def _rename_groups(regmap: RegMap, fields: list[Field]) -> None:
    """대괄호가 있는 필드를 붙일 때 맵에 있는 묶음(4.6)과 섞이지 않게 한다."""
    taken = {_base(f.name) for r in regmap.registers for f in r.fields if "[" in f.name}
    renamed: dict[str, str] = {}
    for fld in fields:
        base, bracket, rest = fld.name.partition("[")
        if bracket and base in taken:
            new = renamed.setdefault(base, free_name(taken | set(renamed.values()), base))
            fld.name = f"{new}[{rest}"


def op_paste(project: Project, row: Row, clip: Clip) -> OpResult:
    if row.kind == "top":
        return fail(_NO_TOP)
    if row.map is None:
        return fail(f"없는 맵 {row.inst.map}")
    parent = _element(row, project.top.name)
    items = [_clone(item) for item in clip.data]
    cursor, placed = None, 0
    if clip.kind == "registers":
        _rename_groups(row.map, [f for reg in items for f in reg.fields])
        with project.history.record("레지스터 붙여넣기") as tx:
            tx.touch(row.map, row.map.name)
            start = row.reg.offset + 4 if row.reg else 0
            for reg in items:
                offset = _free_offset(row.map, start)
                if offset is None:
                    continue
                reg.name = free_name({r.name for r in row.map.registers}, reg.name)
                reg.offset, start = offset, offset + 4
                reg.bad.pop("OFF", None)
                row.map.registers = [*row.map.registers, reg]
                cursor = cursor or f"{parent}#r{reg.uid}"
                placed += 1
            return _pasted(project, tx, "레지스터", placed, len(items), cursor)
    if row.reg is None:
        return fail("필드는 레지스터 행에 붙여넣기")
    _rename_groups(row.map, items)
    with project.history.record("필드 붙여넣기") as tx:
        tx.touch(row.reg, row.map.name)
        for fld in sorted(items, key=lambda f: f.lsb):
            lsb = _free_bits(row.reg, fld.width) if 0 < fld.width <= 32 else None
            if lsb is None:
                continue
            fld.msb, fld.lsb = lsb + fld.width - 1, lsb
            if fld.name != RESERVED:
                fld.name = free_name({f.name for f in row.reg.fields}, fld.name)
            row.reg.fields = [*row.reg.fields, fld]
            cursor = cursor or f"{parent}#r{row.reg.uid}.{field_key(fld)}"
            placed += 1
        row.reg.sort_fields()
        return _pasted(project, tx, "필드", placed, len(items), cursor)


def _pasted(project, tx, what: str, placed: int, total: int, cursor: str | None) -> OpResult:
    lacking = f" · 공간 부족 {total - placed}" if placed < total else ""
    if not placed:
        return fail(f"{what} 붙여넣기 · 공간 부족 {total}", total)
    text = f"{what} {placed}개 붙여넣기{lacking}"
    return done(project, tx, placed, total - placed, text, new_cursor=cursor)


# ==== 7.14 블록 복사와 붙여넣기 ===========================================
def yank_block(project: Project, sel: Selection) -> Clip:
    """행 × 열의 원래 값. 편집할 수 없는 칸은 None."""
    return Clip("block", [[cells.raw(project, r, k) for k in sel.cols] for r in sel.rows])


def op_paste_block(project: Project, rows: list[Row], cols: list[str], clip: Clip) -> OpResult:
    """rows와 cols는 커서 칸부터 아래·오른쪽의 화면 행과 열이다."""
    edits, beyond = [], 0
    for r, values in enumerate(clip.data):
        for c, value in enumerate(values):
            if r < len(rows) and c < len(cols):
                edits.append((rows[r], cols[c], value))
            else:
                beyond += 1
    result = edit_cells(project, "블록 붙여넣기", edits, lambda n: f"블록 붙여넣기 {n}칸")
    if beyond and result.ok:
        old = f"건너뜀 {result.skipped}"
        result.skipped += beyond
        result.message = result.message.replace(old, f"건너뜀 {result.skipped}", 1)
    return result


# ==== 7.11 인스턴스와 맵 ==================================================
def op_inst(
    project: Project,
    map_name: str,
    name: str,
    offset: int | None = None,
    dim: int = 1,
    stride: int = 0,
) -> OpResult:
    """최상위에 인스턴스를 추가한다. offset이 None이면 첫 빈 자리."""
    top, regmap = project.top, project.maps.get(map_name)
    if regmap is None:
        return fail(f"없는 맵 {map_name}")
    if not IDENT.fullmatch(name):
        return fail(f"이름 형식 오류 {name}")
    if any(i.name == name for i in top.instances):
        return fail(f"이름 중복 {name}")
    if dim < 1 or stride < 0 or (offset or 0) < 0:
        return fail("dim은 1 이상, 주소와 stride는 0 이상이어야 함")
    if offset is None:
        offset = _free_range(
            project, regmap.size, (dim - 1) * (stride or regmap.size) + regmap.size
        )
        if offset is None:
            return fail("주소 공간에 빈 자리가 없음")
    inst = Instance(new_uid(), name, map_name, offset, dim, stride)
    with project.history.record(f"인스턴스 {name}") as tx:
        tx.touch(top)
        top.instances = [*top.instances, inst]
        address = numfmt.format_word(top.base + offset)
        return OpResult(
            1, 0, f"{name} : {map_name} → {address} 추가", new_cursor=f"{top.name}/{name}"
        )


def _free_range(project: Project, size: int, length: int) -> int | None:
    size = max(size, 1)
    start = 0
    for inst in sorted(project.top.instances, key=lambda i: i.offset):
        regmap = project.maps.get(inst.map)
        if regmap is None:
            continue
        end = inst.offset + (inst.dim - 1) * (inst.stride or regmap.size) + regmap.size
        if start < end and inst.offset < start + length:
            start = (end + size - 1) // size * size
    limit = (1 << project.top.addr_width) - project.top.base
    return start if start + length <= limit else None


def op_newmap(project: Project, name: str, size: int) -> OpResult:
    if not IDENT.fullmatch(name):
        return fail(f"이름 형식 오류 {name}")
    if name in project.maps or name == project.top.name:
        return fail(f"이름 중복 {name}")
    if size < 1:
        return fail("크기는 0보다 커야 함")
    with project.history.record(f"맵 {name}") as tx:
        tx.touch(project)
        project.maps = {**project.maps, name: RegMap(name, size, [])}
    return OpResult(1, 0, f"맵 추가 {name} · :inst {name} 이름 으로 배치")


def _rename_map(project: Project, tx: Transaction, regmap: RegMap, name: str) -> None:
    """맵의 이름과 그 맵을 쓰는 인스턴스의 참조를 함께 바꾼다. 맵의 순서는 그대로다."""
    old = regmap.name
    tx.touch(project)
    tx.touch(regmap, name)
    regmap.name = name
    project.maps = {m.name: m for m in project.maps.values()}
    for inst in project.top.instances:
        if inst.map == old:
            tx.touch(inst)
            inst.map = name


def op_rename_map(project: Project, row: Row, name: str) -> OpResult:
    """맵 정의의 이름을 바꾼다. 그 맵을 쓰는 인스턴스도 함께 바꾼다."""
    regmap = row.map
    if regmap is None:
        return fail("맵 안의 행에서 쓸 수 있음 · 형식: :renmap 새이름")
    if not IDENT.fullmatch(name):
        return fail(f"이름 형식 오류 {name}")
    if name in project.maps or name == project.top.name:
        return fail(f"이름 중복 {name}")
    old = regmap.name
    with project.history.record(f"맵 이름 {name}") as tx:
        _rename_map(project, tx, regmap, name)
        return OpResult(1, 0, f"맵 이름 {old} → {name}", touched_maps=set(tx.maps))


# ==== 쓸 수 없는 키 =======================================================
def op_drop_keys(project: Project, rows: list[Row]) -> OpResult:
    """파일에 있던 쓸 수 없는 키를 지운다. 인스턴스 행이면 그 맵의 것도 지운다."""
    count = 0
    with project.history.record("쓸 수 없는 키 지우기") as tx:
        for row in rows:
            own = row.field or row.reg or (project.top if row.kind == "top" else row.inst)
            inside = row.map if row.level == "I" else None
            for obj in (own, inside):
                if obj is not None and obj.extra:
                    tx.touch(obj, None if isinstance(obj, Instance | Top) else row.map.name)
                    count += len(obj.extra)
                    obj.extra = []
        if count:
            return done(project, tx, count, 0, f"쓸 수 없는 키 {count}개 지움")
    return fail("이 행에는 쓸 수 없는 키가 없음")


ROW_OPS = {op_shift, op_shift_by}
REPEATABLE = {op_set, op_shift, op_shift_by, op_clear, op_affix}  # 7.9
