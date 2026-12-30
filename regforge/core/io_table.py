"""엑셀·CSV 가져오기와 내보내기. TUI 사양 11.1, 11.2."""

import csv
import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from . import cellfmt, cells, numfmt
from .attrs import BUILTIN, Registry
from .io_yaml import bits_of, place_after, quote_value, read_number, regmap_text
from .model import (
    Field,
    Instance,
    Project,
    ProjectConfig,
    Register,
    RegMap,
    Top,
    fitting_size,
    free_name,
    new_uid,
)
from .ops import IDENT, CellError, parse_attr, parse_bits
from .validate import split_name

LABELS = [a.label for a in BUILTIN if a.label]
_KEY_OF = {a.label: a.key for a in BUILTIN if a.label}
# 라벨과 철자가 다른 짧은 열 키 → 라벨
_LABEL_OF = {key: label for label, key in _KEY_OF.items() if key != label.upper()}
SHEET_ORDER = [
    "Identifier", "Type", "Offset", "Position", "Access", "Hardware Volatile", "Reset Value",
    "Return To Zero", "Input Value", "Output Port", "Load Enable", "Clock Domain", "Title",
    "Description", "Mux Selection", "Override Enable", "Override Value",
]  # fmt: skip


class TableError(Exception):
    """가져올 수 없는 이유들. 찾은 문제를 모두 담는다."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass
class Imported:
    project: Project
    warnings: list[str] = field(default_factory=list)


# ==== 표 읽고 쓰기 ========================================================
def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_rows(path: str | Path, sheet: str | None = None) -> list[list[str]]:
    """xlsx나 csv(UTF-8)를 글자 표로 읽는다. 줄 번호를 지키려고 빈 줄도 남긴다."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if sheet and sheet not in book.sheetnames:
            raise TableError([f"없는 시트: {sheet} · 있는 시트: {', '.join(book.sheetnames)}"])
        page = book[sheet] if sheet else book.worksheets[0]
        rows = [[_text(c) for c in row] for row in page.iter_rows(values_only=True)]
        book.close()
    else:
        try:
            with path.open(encoding="utf-8-sig", newline="") as f:
                rows = [[_text(c) for c in row] for row in csv.reader(f)]
        except UnicodeDecodeError:
            raise TableError([f"{path.name} · UTF-8이 아님"]) from None
        except csv.Error as e:
            raise TableError([f"{path.name} · CSV 형식 오류 · {e}"]) from None
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def write_rows(path: str | Path, rows: list[list[str]]) -> None:
    path = Path(path)
    if path.suffix.lower() == ".xlsx":
        book = openpyxl.Workbook()
        page = book.active
        for r, row in enumerate(rows, 1):
            for c, value in enumerate(row, 1):
                if value != "":
                    cell = page.cell(r, c, value)
                    cell.data_type = "s"  # "="로 시작해도 수식이 아니라 글자다
        book.save(path)
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def _table(rows: list[list[str]], header_row: int = 1) -> tuple[list[str], list[tuple[int, dict]]]:
    """(라벨들, [(줄 번호, {라벨: 값})]). 빈 줄은 건너뛴다."""
    if len(rows) < header_row or not any(rows[header_row - 1]):
        raise TableError(["표가 비어 있음"])
    labels = rows[header_row - 1]
    seen: dict[str, str] = {}
    for label in filter(None, labels):
        if label.lower() in seen:
            raise TableError([f"라벨 중복: {label}"])
        seen[label.lower()] = label
    body = []
    for number, row in enumerate(rows[header_row:], header_row + 1):
        if any(row):
            padded = row + [""] * (len(labels) - len(row))
            body.append((number, {k: v for k, v in zip(labels, padded, strict=False) if k}))
    return labels, body


def canonical_label(label: str) -> str:
    return next((x for x in LABELS if x.lower() == label.strip().lower()), label.strip())


# ==== 맵 만들기 ===========================================================
class _Builder:
    """줄을 하나씩 받아 맵을 만들며 문제를 모은다."""

    def __init__(self, registry: Registry):
        self.registry = registry
        self.maps: dict[str, RegMap] = {}
        self.instances: list[Instance] = []
        self.problems: list[str] = []
        self.warnings: list[str] = []
        self.user_keys: dict[str, str] = {}
        for attr in registry:
            if not attr.builtin:
                for name in (attr.key, attr.label, attr.title):
                    if name:
                        self.user_keys.setdefault(name.lower(), attr.key)

    def bad(self, row: int, label: str, reason: str) -> None:
        self.problems.append(f"{row}행 {label}: {reason}")

    def user_attrs(self, row: int, extra: dict[str, str], keep: bool = False) -> dict[str, Any]:
        """포맷에 없는 라벨의 값. 공용 설정에 선언된 열이면 그 타입으로 읽는다.

        읽을 수 없으면 문제로 모은다. keep이면 글자 그대로 두어 검사가 알리게 한다.
        """
        found = {}
        for label, text in extra.items():
            if not text:
                continue
            key = self.user_keys.get(label.lower())
            if key is None:
                found[label] = text
                continue
            try:
                value = parse_attr(self.registry[key], text)
            except CellError as e:
                if keep:
                    found[key] = text
                else:
                    self.bad(row, label, str(e))
                continue
            if value is not None:
                found[key] = value
        return found

    def unique(self, row: int, label: str, name: str, siblings: list) -> None:
        if any(o.name == name for o in siblings):
            self.bad(row, label, f"이름 중복 {name}")

    def finish(self, ip: str, base: int, config: ProjectConfig) -> Imported:
        if ip in self.maps:
            self.problems.append(f"IP와 맵 이름 중복 {ip} · IP 이름을 다르게 지정")
        if not IDENT.fullmatch(ip):
            self.problems.append(f"IP 이름 형식 오류: {ip}")
        if self.problems:
            raise TableError(self.problems)
        for regmap in self.maps.values():
            regmap.registers.sort(key=lambda r: r.offset)
            for register in regmap.registers:
                register.sort_fields()
            regmap.size = fitting_size(regmap.registers)
        top = Top(ip, base, self.instances)
        return Imported(Project(None, ip, top, self.maps, config), self.warnings)


# ==== 레지스터 맵 포맷 시트 ===============================================
_ALLOWED = {
    "addressmap": {"Offset", "Title", "Description"},
    "register": {"Offset", "Reset Value", "Hardware Volatile", "Title", "Description"},
    "field": set(LABELS) - {"Offset"},
}
_SIGNALS = [a for a in LABELS if _KEY_OF[a] in
            ("IN", "OUT", "LOAD", "CLK", "MUX", "OVR_EN", "OVR_VAL")]  # fmt: skip


def import_sheet(
    path: str | Path,
    ip: str,
    base: int,
    dedupe: bool = False,
    config: ProjectConfig | None = None,
) -> Imported:
    """시트를 읽는다. 읽을 수 없는 칸은 글자 그대로 두고, 표가 아니면 TableError."""
    config = config or ProjectConfig()
    if base < 0:
        raise TableError(["base는 음수일 수 없음"])
    labels, body = _table(read_rows(path))
    known = {canonical_label(label) for label in labels if label}
    missing = [x for x in ("Identifier", "Type") if x not in known]
    if missing:
        raise TableError([f"필수 열 없음: {', '.join(missing)}"])
    build = _SheetBuilder(config.registry)
    for label in labels:
        # 화면용 짧은 열 키를 받으면 값이 형식 검사 없이 들어가거나 내보낼 때 사라진다
        if right := _LABEL_OF.get(label):
            build.bad(1, label, f"사양에 없는 열 이름 · {right}(으)로 적기")
    for number, raw in body:
        build.row(number, {canonical_label(k): v for k, v in raw.items()})
    build.check_resets()
    result = build.finish(ip, base, config)
    if dedupe:
        merge_equal_maps(result.project)
    return result


class _SheetBuilder(_Builder):
    """읽을 수 없는 칸은 적힌 글자를 객체의 bad에 두어 연 뒤에 고치게 한다."""

    def __init__(self, registry: Registry):
        super().__init__(registry)
        self.map: RegMap | None = None
        self.register: Register | None = None
        self.resets: list[tuple[Register, str]] = []

    def note(self, row: int, label: str, text: str) -> None:
        self.warnings.append(f"{row}행 {label}: {text}")

    def kind_of(self, number: int, raw: dict[str, str]) -> tuple[str, str]:
        """(addressmap | register | field, 필드에 적을 Type). 모르는 Type은 다른 칸으로 짐작한다."""
        written = raw.get("Type", "")
        type_ = written.lower()
        if type_ in ("addressmap", "register"):
            return type_, ""
        if type_ in cellfmt.FIELD_TYPES:
            return "field", type_
        near = difflib.get_close_matches(type_, ["addressmap", "register", *cellfmt.FIELD_TYPES], 1)
        kind = near[0] if near and near[0] in ("addressmap", "register") else "register"
        if raw.get("Position") or raw.get("Access") or not (raw.get("Offset") or near):
            kind = "field"
        elif near and near[0] in cellfmt.FIELD_TYPES:
            kind = "field"
        if kind == "field" and written:
            return kind, written  # 틀린 글자를 두면 검사가 알린다
        read_as = cellfmt.FIELD_TYPES[0] if kind == "field" else kind
        self.note(number, "Type", f"{written or '비어 있음'} · {read_as}(으)로 읽음")
        return kind, read_as

    def row(self, number: int, raw: dict[str, str]) -> None:
        kind, type_ = self.kind_of(number, raw)
        values: dict[str, Any] = {}
        for label in LABELS:
            try:
                values[label] = cellfmt.parse_cell(label, raw.get(label, ""))
            except ValueError:
                if label in ("Offset", "Reset Value"):
                    number = read_number(raw[label], from_table=True)
                    if number is not None:  # 4K처럼 뜻이 분명한 숫자
                        values[label] = number
        for label in LABELS:
            if raw.get(label) and label not in _ALLOWED[kind] | {"Identifier", "Type"}:
                self.note(number, label, f"{type_ or kind} 행에서는 쓰지 않아 버림")
        extra = {k: v for k, v in raw.items() if k not in LABELS}
        attrs = self.user_attrs(number, extra, keep=True)
        texts = {"title": raw.get("Title", ""), "description": raw.get("Description", "")}
        name = raw.get("Identifier", "")
        if kind == "addressmap":
            self.add_addressmap(number, name, raw, values, attrs, texts)
        elif kind == "register":
            self.add_register(number, name, raw, values, attrs, texts)
        else:
            self.add_field(number, name, type_, raw, values, attrs, texts)

    def add_addressmap(self, number, name, raw, values, attrs, texts) -> None:
        # 맵은 이름으로 찾으므로 비거나 겹치면 다른 이름을 정한다
        new = free_name(self.maps, name or "map")
        if new != name:
            why = f"맵 이름 중복 {name}" if name else "비어 있음"
            self.note(number, "Identifier", f"{why} · 맵 이름을 {new}(으)로 정함")
        self.map, self.register = RegMap(new, 0, [], attrs=attrs, **texts), None
        self.maps[new] = self.map
        if raw.get("Offset"):
            self.place(name or new, new, values, raw)

    def place(self, name: str, map_name: str, values: dict, raw: dict[str, str]) -> None:
        before = self.instances[-1].offset if self.instances else 0
        offset, bad = self.offset(values, raw, before)
        self.instances.append(Instance(new_uid(), name, map_name, offset, bad=bad))

    @staticmethod
    def offset(values: dict, raw: dict[str, str], before: int) -> tuple[int, dict[str, str]]:
        if (offset := values.get("Offset")) is not None:
            return offset, {}
        return before, {"OFF": raw.get("Offset", "")}

    def add_register(self, number, name, raw, values, attrs, texts) -> None:
        if self.map is None:
            new = free_name(self.maps, "map")
            self.note(number, "Type", f"앞에 addressmap이 없음 · 맵 {new}에 넣음")
            self.map = self.maps[new] = RegMap(new, 0, [])
            self.place(new, new, {}, {})
        siblings = self.map.registers
        offset, bad = self.offset(values, raw, siblings[-1].offset if siblings else 0)
        volatile = values.get("Hardware Volatile", raw.get("Hardware Volatile"))
        if volatile is not None:
            attrs = {"VOL": volatile, **attrs}
        self.register = Register(new_uid(), name, offset, [], attrs=attrs, bad=bad, **texts)
        siblings.append(self.register)
        if raw.get("Reset Value"):
            self.resets.append((self.register, raw["Reset Value"]))

    def add_field(self, number, name, type_, raw, values, attrs, texts) -> None:
        if self.register is None:
            self.note(number, "Type", "앞에 register가 없음 · 이름 없는 레지스터에 넣음")
            blank = {"title": "", "description": ""}
            self.add_register(number, "", {}, {}, {}, blank)
        bad: dict[str, str] = {}
        bits = bits_of(raw.get("Position", ""))
        if bits is None:
            bad["BITS"] = raw.get("Position", "")
            bits = place_after(self.register.fields, name)
        if "Reset Value" not in values:
            bad["RESET"] = raw["Reset Value"]
        found: dict[str, Any] = {}
        volatile = values.get("Hardware Volatile", raw.get("Hardware Volatile"))
        if volatile is not None:
            found["VOL"] = volatile
        if to_zero := values.get("Return To Zero", raw.get("Return To Zero")):
            found["RTZ"] = to_zero
        found |= {_KEY_OF[label]: raw[label] for label in _SIGNALS if raw.get(label)}
        access = raw.get("Access", "")
        self.register.fields.append(
            Field(name, *bits, access.upper() if access.upper() in cellfmt.ACCESS else access,
                  type_, values.get("Reset Value"), attrs=found | attrs, bad=bad, **texts)
        )  # fmt: skip

    def check_resets(self) -> None:
        """register 행의 Reset Value가 필드에서 계산한 값과 다르면 확인할 수 있게 남긴다."""
        for register, written in self.resets:
            try:
                same = cellfmt.bin_or_hex(written) == (register.reset or 0)
            except ValueError:
                same = False
            if not same and not any(f.bad for f in register.fields):
                is_number = read_number(written, from_table=False) is not None
                register.extra.append(("reset", written if is_number else quote_value(written)))


def merge_equal_maps(project: Project) -> None:
    """내용이 같은 맵을 하나로 합치고 인스턴스가 함께 쓰게 한다(--dedupe)."""
    first: dict[str, str] = {}
    renamed = {}
    for name, regmap in project.maps.items():
        renamed[name] = first.setdefault(regmap_text(project, regmap), name)
    project.maps = {n: m for n, m in project.maps.items() if renamed[n] == n}
    for inst in project.top.instances:
        inst.map = renamed.get(inst.map, inst.map)


def _user_labels(project: Project, instances: list[Instance]) -> dict[str, str]:
    """포맷에 없는 속성의 키 → 시트 라벨. 선언된 열 순서 뒤에 이름 순서."""
    used = {k for m in project.maps.values() for k in m.attrs}
    used |= {k for m in project.maps.values() for r in m.registers for k in r.attrs}
    used |= {
        k for m in project.maps.values() for r in m.registers for f in r.fields for k in f.attrs
    }
    used |= {k for i in instances for k in i.attrs}
    used -= set(_KEY_OF.values())
    declared = [a for a in project.config.registry if not a.builtin and a.key in used]
    labels = {a.key: a.label or a.key for a in declared}
    return labels | {k: k for k in sorted(used - set(labels))}


def _to_zero(fld: Field) -> str:
    value = fld.attrs.get("RTZ")
    return "true" if value is True else value if isinstance(value, str) else ""


def sheet_rows(project: Project, maps: bool = False) -> list[list[str]]:
    """인스턴스(배열은 요소)마다 addressmap 하나로 펼친 시트. 열은 포맷의 라벨 그대로다.

    maps이면 펼치지 않고 맵마다 한 번만 적는다. 맵에는 주소가 없어 Offset은 비어 있다.
    """
    instances = [] if maps else project.top.instances
    missing = [i.name for i in instances if i.map not in project.maps]
    if missing:
        raise TableError([f"없는 맵을 가리키는 인스턴스: {', '.join(missing)}"])
    # 시트에 적을 자리가 없는 틀린 값. 나머지 틀린 값은 적힌 그대로 내보낸다
    lost = [
        i.name
        for i in instances
        if i.extra or i.bad.keys() - {"OFF"} or i.bad.get("OFF") == ""  # 빈칸은 배치하지 않은 맵
    ]
    lost += [m.name for m in project.maps.values() if m.extra]
    lost += [r.name for m in project.maps.values() for r in m.registers if r.extra]
    lost += [
        f.name for m in project.maps.values() for r in m.registers for f in r.fields if f.extra
    ]
    if lost or project.top.bad or project.top.extra:
        names = ", ".join(lost[:3]) or project.name
        raise TableError([f"시트에 적을 수 없는 값이 있음: {names} · :problems 에서 고치기"])
    users = _user_labels(project, instances)
    header = [*SHEET_ORDER, *users.values()]
    rows = [header]

    def add(attrs: dict[str, Any], **values: str) -> None:
        cells_ = {k.replace("_", " "): v for k, v in values.items()}
        for key, label in users.items():
            if key in attrs:
                attr = project.config.registry.get(key)
                cells_[label] = cells.attr_text(attrs[key], attr.type if attr else "text")
        rows.append([cells_.get(label, "") for label in header])

    def add_map(name: str, offset: int | str | None, regmap: RegMap, attrs: dict[str, Any]) -> None:
        place = offset if isinstance(offset, str) else "" if offset is None else f"0x{offset:X}"
        add(regmap.attrs | attrs, Identifier=name, Type="addressmap", Offset=place,
            Title=regmap.title, Description=regmap.description)  # fmt: skip
        for reg in sorted(regmap.registers, key=lambda r: r.offset):
            offset = reg.bad.get("OFF", f"0x{reg.offset:X}")
            add(reg.attrs, Identifier=reg.name, Type="register", Offset=offset,
                Hardware_Volatile=cells.attr_text(reg.attrs.get("VOL"), "enum"),
                Title=reg.title, Description=reg.description)  # fmt: skip
            for fld in reg.fields:
                signals = {
                    label.replace(" ", "_"): str(fld.attrs.get(_KEY_OF[label], ""))
                    for label in _SIGNALS
                }
                add(fld.attrs, Identifier=fld.name, Type=fld.type,
                    Position=fld.bad.get("BITS", f"[{cells.bits_text(fld)}]"), Access=fld.sw,
                    Hardware_Volatile=cells.attr_text(fld.attrs.get("VOL"), "enum"),
                    Reset_Value=cells.reset_text(fld),
                    Return_To_Zero=_to_zero(fld),
                    Title=fld.title, Description=fld.description, **signals)  # fmt: skip

    placed = set()
    for inst in sorted(instances, key=lambda i: i.offset):
        regmap = project.maps[inst.map]
        placed.add(regmap.name)
        for n in range(inst.dim):
            name = f"{inst.name}_{n}" if inst.dim > 1 else inst.name
            offset = inst.bad.get("OFF", inst.offset + n * (inst.stride or regmap.size))
            add_map(name, offset, regmap, inst.attrs)
    for regmap in project.maps.values():
        if regmap.name not in placed:
            add_map(regmap.name, None, regmap, {})
    return rows


FLAT_COLUMNS = ("Identifier", "Input Value", "Output Port", "Load Enable")
_BRACKET = re.compile(r"\[\s*[0-9]+\s*(?::\s*[0-9]+\s*)?\]")


def export_sheet(
    project: Project,
    path: str | Path,
    columns: list[str] | None = None,
    flat: bool = False,
    maps: bool = False,
) -> None:
    """columns는 쓸 열과 순서(짧은 열 키나 라벨), flat은 대괄호를 밑줄로 바꾸기, maps는
    인스턴스로 펼치지 않고 맵마다 한 번만 쓰기."""
    rows = sheet_rows(project, maps)
    if flat:
        rows = _flat(rows)
    if columns is not None:
        rows = _chosen(rows, columns, _user_labels(project, project.top.instances))
    write_rows(path, rows)


def _chosen(rows: list[list[str]], columns: list[str], users: dict[str, str]) -> list[list[str]]:
    header = rows[0]
    known = {label.casefold(): label for label in header}
    known |= {key.casefold(): label for label, key in _KEY_OF.items()}
    known |= {key.casefold(): label for key, label in users.items() if label in header}
    wrong = [c for c in columns if c.strip().casefold() not in known]
    if wrong or not columns:
        raise TableError([f"시트에 없는 열: {', '.join(wrong) or '(빈칸)'}"])
    at = [header.index(c) for c in dict.fromkeys(known[c.strip().casefold()] for c in columns)]
    return [[row[n] for n in at] for row in rows]


def _flat(rows: list[list[str]]) -> list[list[str]]:
    """`test[0][2][4:0]` → `test_0_2_4_0`. 배열을 모르는 도구에 넘길 때 쓴다."""
    header, *body = rows
    at = [header.index(label) for label in FLAT_COLUMNS]
    name, kind = header.index("Identifier"), header.index("Type")
    made, seen = [header], {}
    for row in body:
        new = list(row)
        for n in at:
            new[n] = _BRACKET.sub(lambda m: "_" + "_".join(re.findall(r"[0-9]+", m[0])), row[n])
        if row[kind] in ("addressmap", "register"):
            seen = {}  # 필드 이름은 레지스터 안에서만 겹치지 않으면 된다
        elif (old := seen.setdefault(new[name], row[name])) != row[name]:
            raise TableError([f"대괄호를 바꾸면 이름이 같아짐: {old}, {row[name]}"])
        made.append(new)
    return made


# ==== 형식이 다른 기존 표(매핑 파일) ======================================
@dataclass
class _Column:
    label: str
    to: str  # "map", "NAME@R", "NAME@F", 열 키, "keep"
    format: str | None = None
    values: dict[str, str] = field(default_factory=dict)  # 표의 값 → 우리 값


@dataclass
class _Mapping:
    columns: list[_Column]
    keep_rest: bool
    sheet: str | None
    header_row: int
    register_when: dict[str, Any] | None
    ip: str | None
    base: int
    instances: dict[str, dict[str, Any]]


_MAPPED_TO = {"map", "NAME@R", "NAME@F", "keep", "OFF", "BITS", "SW", "RESET", "TYPE", "TITLE",
              "DESC", "VOL", "RTZ", "IN", "LOAD", "OUT", "CLK", "MUX",
              "OVR_EN", "OVR_VAL"}  # fmt: skip


def _load_mapping(path: str | Path) -> _Mapping:
    path = Path(path)
    try:
        data = YAML(typ="safe", pure=True).load(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("columns"), dict):
            raise ValueError("columns 없음")
        columns, keep_rest = [], False
        for label, spec in data["columns"].items():
            spec = spec if isinstance(spec, dict) else {"to": spec}
            if label == "*":
                keep_rest = True
                continue
            values = {str(k): str(v) for k, v in (spec.get("values") or {}).items()}
            column = _Column(str(label), str(spec.get("to")), spec.get("format"), values)
            if column.to not in _MAPPED_TO:
                raise ValueError(f"columns {label}: 모르는 대상 {column.to}")
            columns.append(column)
        when = (data.get("row_kind") or {}).get("register_when")
        base = data.get("base", 0)
        return _Mapping(
            columns,
            keep_rest,
            data.get("sheet"),
            data.get("header_row", 1),
            when,
            data.get("ip"),
            base if isinstance(base, int) else numfmt.parse(str(base)),
            data.get("instances") or {},
        )
    except (YAMLError, ValueError, AttributeError) as e:
        raise TableError([f"{path.name} · {str(e).splitlines()[0]}"]) from None


def _is_register_row(mapping: _Mapping, cells_: dict[str, str]) -> bool:
    when = mapping.register_when
    if not when:
        return False
    value = cells_.get(str(when.get("column")), "")
    return (value == "") == bool(when["empty"]) if "empty" in when else value == str(when["equals"])


def import_mapped(
    path: str | Path,
    mapping_path: str | Path,
    ip: str | None = None,
    base: int | None = None,
    dedupe: bool = False,
    config: ProjectConfig | None = None,
) -> Imported:
    """import_map.yaml에 적힌 대응으로 기존 표를 읽는다."""
    mapping, config = _load_mapping(mapping_path), config or ProjectConfig()
    labels, body = _table(read_rows(path, mapping.sheet), mapping.header_row)
    named = {c.label for c in mapping.columns}
    absent = [c.label for c in mapping.columns if c.label not in labels]
    if absent:
        raise TableError([f"표에 없는 열: {', '.join(absent)}"])
    build = _Builder(config.registry)
    rest = [label for label in labels if label and label not in named]
    if rest and not mapping.keep_rest:
        build.warnings.append(f"매핑에 없어 버린 열: {', '.join(rest)}")
    keep = [c.label for c in mapping.columns if c.to == "keep"]
    keep += rest if mapping.keep_rest else []
    for number, raw in body:
        _mapped_row(build, mapping, number, raw, keep)
    for name, spec in mapping.instances.items():
        _mapped_instance(build, str(name), spec)
    result = build.finish(ip or mapping.ip or "", mapping.base if base is None else base, config)
    if dedupe:
        merge_equal_maps(result.project)
    return result


def _mapped_instance(build: _Builder, name: str, spec: Any) -> None:
    if not isinstance(spec, dict) or spec.get("map") not in build.maps:
        build.problems.append(f"instances {name}: 표에 없는 맵 {(spec or {}).get('map')}")
        return
    try:
        numbers = {k: int(spec.get(k, d)) for k, d in (("offset", 0), ("dim", 1), ("stride", 0))}
    except (TypeError, ValueError):
        build.problems.append(f"instances {name}: 숫자가 아님")
        return
    build.instances.append(Instance(new_uid(), name, spec["map"], **numbers))


def _mapped_row(build, mapping: _Mapping, number: int, raw: dict[str, str], keep: list[str]):
    is_register = _is_register_row(mapping, raw)
    names = {"map": "map", "NAME@R": "", "NAME@F": ""}
    values: dict[str, Any] = {}
    for column in mapping.columns:
        text = raw[column.label]
        text = column.values.get(text, text)
        if column.to in names:
            names[column.to] = text
            continue
        if column.to == "keep" or not text:
            continue
        try:
            values[column.to] = _mapped_value(build.registry, column.to, text)
        except ValueError as e:
            build.bad(number, column.label, str(e) or "형식 오류")
    attrs = build.user_attrs(number, {label: raw[label] for label in keep})
    regmap = build.maps.setdefault(names["map"], RegMap(names["map"], 0, []))
    reg_name = names["NAME@R"] or (regmap.registers[-1].name if regmap.registers else "")
    register = next((r for r in regmap.registers if r.name == reg_name), None)
    texts = {"title": values.pop("TITLE", ""), "description": values.pop("DESC", "")}
    if register is not None and is_register:
        build.bad(number, "레지스터", f"이름 중복 {reg_name}")
        return
    if register is None:
        if "OFF" not in values:
            build.bad(number, "레지스터", f"{reg_name or '이름 없음'} · 오프셋 없음")
        register = Register(new_uid(), reg_name, values.get("OFF", 0), [])
        regmap.registers.append(register)
    if is_register:
        register.title, register.description = texts["title"], texts["description"]
        register.attrs = ({"VOL": values["VOL"]} if "VOL" in values else {}) | attrs
        return
    name = names["NAME@F"]
    if name != "reserved" and any(f.name == name for f in register.fields):
        build.bad(number, "필드", f"이름 중복 {name}")
    if split_name(name) is None:
        build.bad(number, "필드", f"이름 형식 오류 {name}")
    if "BITS" not in values or "SW" not in values:
        build.bad(number, "필드", f"{name} · 비트 범위나 접근 타입이 없음")
        return
    msb, lsb = values.pop("BITS")
    sw, reset = values.pop("SW"), values.pop("RESET", None)
    kind = values.pop("TYPE", cellfmt.FIELD_TYPES[0])
    values.pop("OFF", None)
    register.fields.append(Field(name, msb, lsb, sw, kind, reset, attrs=values | attrs, **texts))


def _mapped_value(registry: Registry, key: str, text: str) -> Any:
    if key == "OFF":
        return numfmt.parse(text)
    if key == "BITS":
        return parse_bits(text)
    if key == "RESET":
        return int(text, 2) if text[:2].lower() == "0b" else numfmt.parse(text)
    if key == "SW":
        if text.upper() not in cellfmt.ACCESS:
            raise ValueError(f"모르는 접근 타입 {text} · 매핑의 values 로 바꿀 수 있음")
        return text.upper()
    if key == "TYPE":
        return cellfmt.object_type(text)
    if key in ("TITLE", "DESC"):
        return text
    return parse_attr(registry[key], text)


def export_legacy(project: Project, mapping_path: str | Path, path: str | Path) -> None:
    write_rows(path, legacy_rows(project, mapping_path))


def legacy_rows(project: Project, mapping_path: str | Path) -> list[list[str]]:
    """가져오기 매핑을 거꾸로 적용한 표. 열 순서는 매핑 파일에 적힌 순서다."""
    mapping = _load_mapping(mapping_path)
    if any(o.bad for m in project.maps.values() for r in m.registers for o in (r, *r.fields)):
        raise TableError(["읽을 수 없는 값이 있음 · regforge check 로 확인"])
    columns = list(mapping.columns)
    if mapping.keep_rest:
        known = {c.label for c in columns}
        rest = [k for k in _user_labels(project) if k not in known]
        columns += [_Column(k, "keep") for k in rest]
    rows = [[c.label for c in columns]]
    for regmap in project.maps.values():
        for reg in sorted(regmap.registers, key=lambda r: r.offset):
            if mapping.register_when:
                rows.append([_legacy_cell(c, regmap, reg, None, True) for c in columns])
            has_row = bool(mapping.register_when)
            for fld in reg.fields:
                rows.append([_legacy_cell(c, regmap, reg, fld, not has_row) for c in columns])
    return rows


def _legacy_cell(
    column: _Column, regmap: RegMap, reg: Register, fld: Field | None, show_offset: bool
) -> str:
    obj = fld or reg
    match column.to:
        case "map":
            text = regmap.name
        case "NAME@R":
            text = reg.name
        case "NAME@F":
            text = fld.name if fld else ""
        case "OFF":
            if not show_offset:
                return ""
            return (column.format or "0x{:03X}").format(reg.offset)
        case "BITS":
            if fld is None:
                return ""
            if column.format:
                return column.format.format(msb=fld.msb, lsb=fld.lsb)
            text = cells.bits_text(fld)
        case "RESET":
            if fld is None or fld.reset is None:
                return ""
            return (column.format or "0x{:X}").format(fld.reset)
        case "SW" | "TYPE":
            text = getattr(fld, column.to.lower()) if fld else ""
        case "TITLE":
            text = obj.title
        case "DESC":
            text = obj.description
        case _:
            key = column.label if column.to == "keep" else column.to
            text = cells.attr_text(obj.attrs.get(key), "text")
    back = {ours: theirs for theirs, ours in reversed(column.values.items())}
    return back.get(text, text)
