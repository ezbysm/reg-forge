"""검사 규칙. TUI 사양 10장.

레지스터와 필드 규칙은 맵 정의마다 한 번만 검사한다. 바뀐 맵을 알려 주면 나머지는
이전 결과를 쓴다. 읽지 못한 값(bad)은 그 자체만 알리고, 임시값으로 다른 검사를 하지 않는다.
"""

import re
from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from math import gcd, prod
from operator import attrgetter
from typing import Any, NamedTuple

from . import cellfmt
from .cellfmt import ACCESS, FIELD_TYPES
from .io_yaml import KEYS, RESERVED
from .model import Broken, Field, Instance, Project, Register, RegMap, Top
from .numfmt import format_reset

RULES = (
    "E-REG-DUP-ADDR", "E-REG-OUT", "W-REG-ALIGN", "W-REG-NOFIELD", "E-FLD-RANGE", "E-FLD-OVERLAP",
    "E-RESET-WIDTH", "E-SW-TYPE", "E-VALUE-FORMAT", "E-LOAD-MISSING", "E-REF-NOFIELD",
    "E-SLICE-WIDTH", "E-SLICE-GAP", "E-GROUP-DIFF", "E-ARR-NOMUX", "E-PORT-WIDTH", "E-PORT-BITS",
    "E-MUX-GAP", "E-MUX-WIDTH", "E-MUX-DUP", "E-MUX-PORT", "E-OVR-PAIR",
    "E-OVR-WIDTH", "E-INST-NOMAP", "E-INST-OVERLAP", "E-INST-OUT", "E-ARR-STRIDE", "W-ALIGN-SIZE",
    "W-MAP-POW2", "W-MAP-UNUSED", "E-NAME-FORMAT", "W-ATTR-UNKNOWN", "E-ATTR-CHOICE",
    "E-DUP-NAME", "E-MAP-INST", "E-TOP-REG", "E-TOP-DUP", "E-BAD-VALUE", "E-UNKNOWN-KEY",
)  # fmt: skip
# checks로 끌 수 없는 규칙. 끄면 임시값이나 앞의 이름만으로 코드가 만들어진다
FIXED_RULES = RULES[-6:]

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass
class Issue:
    id: str
    level: str  # "error" | "warning"
    message: str
    map: str | None  # 문제가 있는 맵. 인스턴스 배치 문제면 None
    path: str  # "uart_map/CTRL.EN", 인스턴스는 "soc_top/uart0"
    obj: Any = field(repr=False, compare=False)  # Field, Register, RegMap, Instance, Top


@dataclass
class Issues:
    by_map: dict[str, list[Issue]]
    placement: list[Issue]  # 인스턴스 배치와 맵 전체에 대한 문제

    def __post_init__(self):
        self.all = [*self.placement, *(i for found in self.by_map.values() for i in found)]
        self.errors = sum(i.level == "error" for i in self.all)
        self.warnings = len(self.all) - self.errors
        self.unread = sum(i.id in FIXED_RULES for i in self.all)  # 파일이 잘못되어 생긴 것
        self._by_object: dict[int, list[Issue]] = {}
        for issue in self.all:
            self._by_object.setdefault(id(issue.obj), []).append(issue)

    def of(self, obj: Any) -> list[Issue]:
        return self._by_object.get(id(obj), [])

    def in_map(self, name: str) -> int:
        return len(self.by_map.get(name, ()))


def validate(
    project: Project, previous: Issues | None = None, changed: Collection[str] = ()
) -> Issues:
    """전체를 검사한다. previous를 주면 changed에 있는 맵만 다시 검사한다."""
    by_map = {}
    for name, regmap in project.maps.items():
        if previous is not None and name not in changed and name in previous.by_map:
            by_map[name] = previous.by_map[name]
        else:
            by_map[name] = _MapCheck(project, regmap).run()
    return Issues(by_map, _check_placement(project))


class _Reporter:
    def __init__(self, project: Project, map_name: str | None = None):
        self.checks = project.config.checks
        self.map_name = map_name
        self.found: list[Issue] = []

    def add(self, id: str, obj: Any, path: str, message: str) -> None:
        level = self.checks.get(id) or ("error" if id[0] == "E" else "warning")
        if level != "off":
            self.found.append(Issue(id, level, message, self.map_name, path, obj))

    def unread(self, obj: Broken, path: str) -> None:
        """읽지 못한 값과 쓸 수 없는 키."""
        for key, text in obj.bad.items():
            self.add("E-BAD-VALUE", obj, path, f"형식 오류 {key}" if text else f"{key} 없음")
        for key, text in obj.extra:
            rule, message = _extra_issue(obj, key, text)
            self.add(rule, obj, path, message)

    def same_names(self, objects: list, path: Callable[[Any], str]) -> None:
        names = [o.name for o in objects if o.name != RESERVED or not isinstance(o, Field)]
        if len(set(names)) == len(names):
            return
        for obj in objects:
            if names.count(obj.name) > 1:
                self.add("E-DUP-NAME", obj, path(obj), f"이름 중복 {obj.name}")


_KIND = {Top: "top", Instance: "instance", RegMap: "map", Register: "register", Field: "field"}


def _extra_issue(obj: Broken, key: str, text: str) -> tuple[str, str]:
    """쓸 수 없는 키 하나의 (규칙, 메시지)."""
    if key == "registers" and isinstance(obj, Top):
        return "E-TOP-REG", "최상위에는 레지스터를 둘 수 없음 · :dropkeys"
    if key == "instances" and isinstance(obj, RegMap):
        return "E-MAP-INST", "맵 안에는 인스턴스를 둘 수 없음 · :dropkeys"
    text = text if len(text) <= 20 else text[:19] + "…"
    if key == "reset" and isinstance(obj, Register):
        total = format_reset(obj.reset or 0)
        return "E-UNKNOWN-KEY", f"레지스터 리셋 {text} · 필드 합 {total} · 확인 후 :dropkeys"
    why = "겹치거나 틀린 키" if key in KEYS[_KIND[type(obj)]] else "쓸 수 없는 키"
    return "E-UNKNOWN-KEY", f"{why} {key}: {text} · :dropkeys"


# ==== 셀 값 ===============================================================
_PARSERS: dict[str, Callable[[str], Any]] = {
    "VOL": cellfmt.volatile,
    "RTZ": cellfmt.boolean,
    "IN": cellfmt.net,
    "LOAD": cellfmt.net_with_active,
    "OUT": cellfmt.port,
    "CLK": cellfmt.clock,
    "MUX": cellfmt.mux_selection,
    "OVR_EN": cellfmt.override_value,  # 폭은 E-OVR-WIDTH가 따로 본다
    "OVR_VAL": cellfmt.override_value,
}
_TYPES = {"int": int, "hex": int, "bool": bool}  # 선언된 속성의 값 타입
BAD = object()  # 문법에 맞지 않는 값


@lru_cache(maxsize=65536)
def _parse(key: str, text: str) -> Any:
    try:
        return _PARSERS[key](text)
    except ValueError:
        return BAD


@lru_cache(maxsize=65536)
def split_name(name: str) -> tuple[str, tuple[int, ...], tuple[int, int] | None] | None:
    """필드 이름 → (기본 이름, 배열 번호들, 비트 구간). 형식 오류면 None."""
    try:
        return cellfmt.object_identifier(name)
    except ValueError:
        return None


def parsed(obj: Field | Register, key: str) -> Any:
    """속성의 파싱 결과. 없으면 None, 문법 오류면 BAD."""
    value = obj.attrs.get(key)
    if value is None or value == "":
        return None
    return _parse(key, str(value).strip())


# ==== 묶음(4.6) ===========================================================
Number = tuple[int, ...]
Place = tuple[Number, tuple[int, int]]  # 포트의 (배열 번호들, 비트 구간)
Member = tuple[Register, Field]
Bit = tuple[int, Register, Field, int]  # (출력의 비트, 레지스터, 필드, 필드 안의 비트)


@dataclass
class Group:
    """기본 이름이 같고 대괄호가 있는 필드들. 포트를 함께 쓴다.

    필드 하나는 `번호들 + 비트 구간`이다. MUX의 선택 신호는 뒤쪽 번호들을 고르고, 남은 앞
    번호와 비트가 출력 포트의 차원이 된다. mux는 앞 번호마다 하나씩 있고 서로 다를 수 있다.
    """

    name: str
    members: list[Member]  # 오프셋, 비트 순서
    signals: set[int] = field(default_factory=set)  # 필드마다의 선택 신호 수. -1은 틀린 MUX
    element: int = 0  # 구간 없이 번호만 붙은 여러 비트 필드들이면 하나의 폭, 아니면 0

    def find_element(self) -> None:
        """마지막 대괄호도 배열 번호인지 정한다. 폭은 가장 많은 것을 따른다."""
        fields = [f for _, f in self.members]
        if any(":" in f.name for f in fields):
            return
        fields.sort(key=lambda f: split_name(f.name)[1:])
        widths = Counter(f.width for f in fields if f.width > 0)
        if widths and (common := widths.most_common(1)[0][0]) > 1:
            self.element = common

    def place(self, fld: Field) -> tuple[Number, tuple[int, int]]:
        """(배열 번호들, 그 안의 비트 구간)."""
        _, numbers, bits = split_name(fld.name)
        return ((*numbers, bits[0]), (self.element - 1, 0)) if self.element else (numbers, bits)

    @cached_property
    def depth(self) -> int:
        """배열 번호의 개수. 필드마다 다르면 가장 많은 것."""
        return Counter(len(self.place(f)[0]) for _, f in self.members).most_common(1)[0][0]

    @cached_property
    def odd(self) -> Field | None:
        """대괄호 수가 다른 필드."""
        return next((f for _, f in self.members if len(self.place(f)[0]) != self.depth), None)

    @property
    def is_muxed(self) -> bool:
        """MUX를 적은 필드가 있다."""
        return self.signals != {0}

    @property
    def taken(self) -> int:
        """선택 신호가 고르는 대괄호의 수."""
        return max(0, *self.signals)

    @property
    def free(self) -> int:
        """고르지 않고 남는 앞 번호의 수."""
        return max(0, self.depth - self.taken)

    @cached_property
    def shape(self) -> Number:
        """출력 포트의 차원들. 마지막이 비트다. 모두 골라 1비트만 남으면 비어 있다."""
        places = [self.place(f) for _, f in self.members]
        rows = [(*n, msb) for n, (msb, _) in places if len(n) == self.depth]
        sizes = tuple(max(column) + 1 for column in zip(*rows, strict=True))
        return sizes[: self.free] + sizes[self.free + self.taken :]

    @property
    def dims(self) -> Number:
        """출력 포트에서 비트 앞에 오는 차원들."""
        return self.shape[:-1]

    @cached_property
    def width(self) -> int:
        """출력 포트의 전체 폭."""
        return prod(self.shape)

    def span(self, fld: Field) -> tuple[int, int]:
        """MUX가 없을 때 필드가 포트 전체에서 차지하는 (msb, lsb)."""
        numbers, (msb, lsb) = self.place(fld)
        start = _join(numbers, self.dims) * self.shape[-1]
        return start + msb, start + lsb

    @property
    def is_even(self) -> bool:
        """비트마다 자리를 정할 수 있는지. 아니면 다른 규칙이 이미 오류로 알린다."""
        spare = 0 if self.element else 1
        too_wide = any(m - n >= 32 for m, n in (self.place(f)[1] for _, f in self.members))
        fits = len(self.signals) == 1 and -1 not in self.signals
        return self.odd is None and not too_wide and fits and self.taken <= self.depth + spare

    def lanes(self) -> dict[Number, list[Member]]:
        """고르지 않는 앞 번호들 → 그 필드들. MUX가 있으면 저마다 mux 하나다."""
        found: dict[Number, list[Member]] = {}
        for reg, fld in self.members:
            found.setdefault(self.place(fld)[0][: self.free], []).append((reg, fld))
        return found

    def choices(self, members: list[Member]) -> dict[Number, list[Bit]]:
        """한 lane에서 고르는 번호들 → 그때 출력되는 비트들. MUX가 없으면 () 하나다."""
        found: dict[Number, list[Bit]] = {}
        for reg, fld in members:
            numbers, (msb, lsb) = self.place(fld)
            for bit in range(lsb, msb + 1):
                chosen = (*numbers, bit)[self.free :]
                at = bit if self.taken < len(chosen) else 0
                found.setdefault(chosen[: self.taken], []).append((at, reg, fld, bit - lsb))
        return found


def groups_of(regmap: RegMap) -> dict[str, Group]:
    groups: dict[str, Group] = {}
    for reg in sorted(regmap.registers, key=attrgetter("offset")):
        for fld in reg.fields:
            if fld.name[-1:] != "]" or (parts := split_name(fld.name)) is None:
                continue
            group = groups.setdefault(parts[0], Group(parts[0], []))
            group.members.append((reg, fld))
            mux = parsed(fld, "MUX")
            group.signals.add(-1 if mux is BAD else len(mux or ()))
    for group in groups.values():
        group.find_element()
    return groups


def has_field(reg: Register, name: str) -> bool:
    return name != RESERVED and any(f.name == name for f in reg.fields)


def owners_of(regmap: RegMap, groups: dict[str, Group]) -> dict[str, list[str]]:
    """필드 이름 → 그 필드가 있는 레지스터들. `field: 이름`이 묶음 전체를 뜻하는 이름은 뺀다."""
    found: dict[str, list[str]] = {}
    for reg in regmap.registers:
        for name in dict.fromkeys(f.name for f in reg.fields if f.name != RESERVED):
            if name not in groups or groups[name].is_muxed:
                found.setdefault(name, []).append(reg.name)
    return found


def connection(reg: Register, fld: Field, key: str, owners: dict[str, list[str]]) -> Any:
    """IN, LOAD, OVR_EN, OVR_VAL의 파싱 결과. 생략한 레지스터 이름을 채운다.

    OVR_EN과 OVR_VAL은 맵 안에 하나뿐인 이름이면 다른 레지스터의 필드도 찾는다.
    """
    signal = parsed(fld, key)
    if not signal or signal is BAD or signal[0] != "field":
        return signal

    def full(path: tuple[str, ...]) -> tuple[str, ...]:
        if len(path) == 1 and has_field(reg, path[0]):
            return reg.name, *path
        found = owners.get(path[0], ()) if len(path) == 1 and key in ("OVR_EN", "OVR_VAL") else ()
        return (found[0], *path) if len(found) == 1 else path

    return tuple(full(part) if isinstance(part, tuple) else part for part in signal)


@dataclass
class PortUse:
    """대괄호를 적은 포트의 한 부분을 쓰는 곳."""

    member: Member
    key: str  # "IN" | "LOAD" | "OUT" | "OVR_EN" | "OVR_VAL"
    place: Place | None
    needed: int  # 연결하는 신호의 폭. 0이면 모른다

    @property
    def width(self) -> int:
        return self.place[1][0] - self.place[1][1] + 1

    @property
    def is_unsure(self) -> bool:
        """번호가 배열 번호인지 비트 번호인지 모른다."""
        return not self.needed and self.width == 1


def port_place(place: Place, width: int) -> Place:
    """폭이 width인 신호를 연결하는 자리. 여러 비트에 번호만 적으면 마지막도 배열 번호다."""
    numbers, (msb, lsb) = place
    return ((*numbers, msb), (width - 1, 0)) if msb == lsb and width > 1 else place


def port_shape(uses: list[PortUse]) -> tuple[Number, int]:
    """합친 포트의 (배열 차원들, 원소의 폭)."""
    places = [u.place for u in uses]
    dims = tuple(max(column) + 1 for column in zip(*(n for n, _ in places), strict=True))
    return dims, max(msb for _, (msb, _) in places) + 1


def ports_of(regmap: RegMap, groups: dict[str, Group]) -> dict[tuple[str, str], list[PortUse]]:
    """(방향, 이름) → 쓰는 곳들. 대괄호를 적은 곳이 하나라도 있는 포트만 돌려준다."""
    found: dict[tuple[str, str], list[PortUse]] = {}
    whole: dict[tuple[str, str], bool] = {}  # 묶음이 함께 쓰는 포트는 한 번만 센다
    for reg in sorted(regmap.registers, key=attrgetter("offset")):
        for fld in reg.fields:
            parts = split_name(fld.name) if fld.name[-1:] == "]" else None
            group = groups[parts[0]] if parts else None
            for key in PORT_KEYS if fld.attrs else ():
                signal = parsed(fld, key)
                if not signal or signal is BAD or signal[0] != "port":
                    continue
                name, place = signal[-2:]
                if name is None:
                    continue
                if group and (group.name, key) not in whole:
                    whole[group.name, key] = key[:3] == "OVR" or is_whole(group, key)
                    is_first = True
                else:
                    is_first = False
                shared = group if group and whole[group.name, key] else None
                if shared and not is_first:
                    continue
                width = shared.width if shared else 0 if "BITS" in fld.bad else fld.width
                needed = 1 if key in ("LOAD", "OVR_EN") else width
                use = PortUse((reg, fld), key, place and port_place(place, needed), needed)
                found.setdefault(("output" if key == "OUT" else "input", name), []).append(use)
    return {k: uses for k, uses in found.items() if any(u.place for u in uses)}


PORT_KEYS = ("IN", "LOAD", "OUT", "OVR_EN", "OVR_VAL")
WHOLE_KEYS = ("OUT", "OVR_EN", "OVR_VAL")  # MUX가 있어도 묶음이 함께 쓰는 열


def port_problems(direction: str, name: str, uses: list[PortUse]) -> list[tuple[str, PortUse, str]]:
    """이름이 같은 곳들을 포트 하나로 합칠 수 없는 이유 (규칙, 쓰는 곳, 메시지)."""
    found = []
    marked = next(u for u in uses if u.place)
    for use in uses:
        if use.place is None:
            text = f"구간 없이 적은 곳이 있음 {name} · {_place_name(name, marked.place)}처럼 적기"
            found.append(("E-PORT-BITS", use, text))
        elif use.needed and use.width != use.needed:
            text = f"포트 구간과 폭 다름 {_place_name(name, use.place)} · {use.needed}비트여야 함"
            rule = "E-OVR-WIDTH" if use.key in ("OVR_EN", "OVR_VAL") else "E-PORT-WIDTH"
            found.append((rule, use, text))
    uses = [u for u in uses if not u.is_unsure]
    if found or not uses:
        return found

    def differs(use: PortUse) -> list[tuple[str, PortUse, str]]:
        text = f"{_place_name(name, use.place)} · 앞은 {_place_name(name, uses[0].place)}"
        return [("E-PORT-BITS", use, f"포트 모양 다름 {text}")]

    elements: dict[Number, list[PortUse]] = {}
    for use in uses:
        if len(use.place[0]) != len(uses[0].place[0]):
            return differs(use)
        elements.setdefault(use.place[0], []).append(use)
    for numbers, members in elements.items():
        if problem := _bit_problem(direction, signal_name(name, numbers), members):
            return [problem]
    (dims, _), (_, width) = port_shape(uses), port_shape(elements[uses[0].place[0]])
    for members in elements.values():
        if port_shape(members)[1] != width:
            return differs(members[0])
    if lost := prod(dims) - len(elements):
        at = _first_gap({_join(n, dims) for n in elements}, prod(dims))
        text = signal_name(name, _split(at, dims)) + (f" 외 {lost - 1}" if lost > 1 else "")
        return [("E-PORT-BITS", uses[0], f"포트 번호 빠짐 {text}")]
    return []


def _bit_problem(direction: str, name: str, uses: list[PortUse]) -> tuple[str, PortUse, str] | None:
    """포트나 그 원소 하나에서 빠지거나 겹친 비트."""
    expected = 0
    for use in sorted(uses, key=lambda u: (u.place[1][1], u.place[1][0])):
        msb, lsb = use.place[1]
        if lsb > expected:
            return "E-PORT-BITS", uses[0], f"포트 비트 빠짐 {_slice(name, lsb - 1, expected)}"
        if lsb < expected and direction == "output":
            both = _slice(name, min(msb, expected - 1), lsb)
            return "E-PORT-BITS", use, f"포트 비트 겹침 {both}"
        expected = max(expected, msb + 1)
    return None


def is_whole(group: Group, key: str) -> bool:
    """key 열이 묶음 전체의 연결 하나인지. 아니면 필드마다 따로 연결한다.

    MUX가 없으면 모두 같은 값을 적고, 구간이 있으면 전체 폭일 때 하나로 본다. 번호만 있으면
    여러 비트일 때 하나로 본다.
    """
    if group.is_muxed:
        return key in WHOLE_KEYS
    signals = {connection(r, f, key, {}) for r, f in group.members}
    if len(signals) > 1:
        return False
    signal = next(iter(signals))
    place = signal[-1] if signal and signal is not BAD and signal[0] == "port" else None
    if key in ("LOAD", "OVR_EN") or not place:
        return True
    width = place[1][0] - place[1][1] + 1
    # 여러 비트에 번호만 적은 것은 전체가 원소 하나다. 1비트 필드들은 저마다 그 비트에 연결한다
    return width == group.width or (width == 1 and any(f.width > 1 for _, f in group.members))


def signal_name(name: str, numbers: Number, bits: tuple[int, int] | None = None) -> str:
    """`gear`, (1,), (2, 0) → `gear[1][2:0]`."""
    text = name + "".join(f"[{n}]" for n in numbers)
    return f"{text}[{bits[0]}:{bits[1]}]" if bits else text


@dataclass
class Selector:
    """MUX에 적은 선택 신호 하나. 이름이 같은 원소들이 입력 포트 하나가 된다."""

    name: str
    bits: tuple[int, int]
    depth: int  # 배열 번호의 개수
    first: tuple[Register, Field]  # 처음 적은 필드
    numbers: list[Number] = field(default_factory=list)  # 적힌 원소들
    odd: tuple[Register, Field, str] | None = None  # 모양이 다른 첫 사용과 그 신호

    @cached_property
    def dims(self) -> Number:
        return tuple(max(column) + 1 for column in zip(*self.numbers, strict=True))

    @cached_property
    def missing(self) -> tuple[Number, int] | None:
        """(적히지 않은 첫 원소, 빠진 개수)."""
        lost = prod(self.dims) - len(self.numbers)
        if not lost:
            return None
        at = _first_gap({_join(n, self.dims) for n in self.numbers}, prod(self.dims))
        return _split(at, self.dims), lost


def selectors_of(regmap: RegMap) -> dict[str, Selector]:
    """맵 전체의 선택 신호."""
    found: dict[str, Selector] = {}
    seen: set[tuple] = set()
    for reg in sorted(regmap.registers, key=attrgetter("offset")):
        for fld in reg.fields:
            mux = parsed(fld, "MUX") if "MUX" in fld.attrs else None
            for signal in () if mux is None or mux is BAD else mux:
                if signal in seen:
                    continue
                seen.add(signal)
                name, numbers, bits = signal
                port = found.setdefault(name, Selector(name, bits, len(numbers), (reg, fld)))
                if (len(numbers), bits) == (port.depth, port.bits):
                    port.numbers.append(numbers)
                elif port.odd is None:
                    port.odd = reg, fld, signal_name(*signal)
    return found


def _join(numbers: Number, sizes: Number) -> int:
    """차원마다의 번호 → 한 줄로 이었을 때의 자리. 앞의 번호가 상위다."""
    at = 0
    for number, size in zip(numbers, sizes, strict=True):
        at = at * size + number
    return at


def _split(at: int, sizes: Number) -> Number:
    """_join의 반대."""
    numbers = []
    for size in reversed(sizes):
        at, number = divmod(at, size)
        numbers.append(number)
    return tuple(reversed(numbers))


def _place_name(name: str, place: Place) -> str:
    numbers, bits = place
    return _slice(signal_name(name, numbers), *bits)


def _slice(name: str, msb: int, lsb: int) -> str:
    return f"{name}[{msb}:{lsb}]" if msb != lsb else f"{name}[{msb}]"


# ==== 맵 하나 =============================================================
class _MapCheck(_Reporter):
    def __init__(self, project: Project, regmap: RegMap):
        super().__init__(project, regmap.name)
        self.registry = project.config.registry
        self.map = regmap
        self.groups = groups_of(regmap)
        self.owners = owners_of(regmap, self.groups)
        self._widths: dict[tuple[str, str], int] | None = None

    def report(self, id: str, reg: Register, fld: Field | None, message: str) -> None:
        path = f"{self.map.name}/{reg.name}" + (f".{fld.name}" if fld else "")
        self.add(id, fld or reg, path, message)

    def run(self) -> list[Issue]:
        regmap = self.map
        if not _IDENT.fullmatch(regmap.name):
            self.add("E-NAME-FORMAT", regmap, regmap.name, "이름 형식 오류 · :renmap 으로 고치기")
        self.unread(regmap, regmap.name)
        if regmap.attrs:
            self.attrs(regmap, lambda *a: self.add(a[0], regmap, regmap.name, a[1]))
        registers = sorted(regmap.registers, key=attrgetter("offset"))
        self.same_names(registers, lambda r: f"{regmap.name}/{r.name}")
        self.addresses([r for r in registers if not r.bad])
        for reg in registers:
            self.register(reg)
        for group in self.groups.values():
            self.group(group)
        self.selectors()
        self.ports()
        return self.found

    # ---- 레지스터 ----
    def addresses(self, registers: list[Register]) -> None:
        for n, reg in enumerate(registers):
            other = None
            if n + 1 < len(registers) and registers[n + 1].offset < reg.offset + 4:
                other = registers[n + 1]
            elif n and reg.offset < registers[n - 1].offset + 4:
                other = registers[n - 1]
            if other:
                self.report("E-REG-DUP-ADDR", reg, None, f"주소 중복 {other.name}")

    def register(self, reg: Register) -> None:
        if not _IDENT.fullmatch(reg.name):
            self.report("E-NAME-FORMAT", reg, None, "이름 형식 오류")
        if reg.bad or reg.extra:
            self.unread(reg, f"{self.map.name}/{reg.name}")
        if not reg.bad and not self.map.bad and reg.offset + 4 > self.map.size:
            self.report("E-REG-OUT", reg, None, "맵 크기 초과")
        if reg.offset % 4 and not reg.bad:
            self.report("W-REG-ALIGN", reg, None, "4바이트 정렬 아님")
        if reg.attrs:
            self.attrs(reg, lambda *a: self.report(a[0], reg, None, a[1]))
        if not reg.fields:
            self.report("W-REG-NOFIELD", reg, None, "필드 없음")
        self.same_names(reg.fields, lambda f: f"{self.map.name}/{reg.name}.{f.name}")
        highest: Field | None = None  # 지금까지 가장 높은 비트를 차지한 필드
        for fld in reg.fields:
            msb, lsb = fld.msb, fld.lsb
            if fld.bad or fld.extra:
                self.unread(fld, f"{self.map.name}/{reg.name}.{fld.name}")
            if "BITS" in fld.bad:
                pass
            elif msb > 31 or lsb < 0 or msb < lsb:
                self.report("E-FLD-RANGE", reg, fld, "비트 범위 오류")
            else:
                if highest is not None and lsb <= highest.msb:
                    self.report("E-FLD-OVERLAP", reg, fld, f"겹침 {highest.name}")
                if highest is None or msb > highest.msb:
                    highest = fld
                if fld.reset is not None and fld.reset >> (msb - lsb + 1):
                    self.report("E-RESET-WIDTH", reg, fld, "리셋값 폭 초과")
            if fld.sw not in ACCESS:
                self.report("E-SW-TYPE", reg, fld, "접근 타입 오류")
            if fld.type not in FIELD_TYPES:
                self.report("E-ATTR-CHOICE", reg, fld, "허용 값 아님")
            if fld.name[-1:] == "]" or not _IDENT.fullmatch(fld.name):
                self.field_name(reg, fld)
            if fld.attrs:
                self.field_attrs(reg, fld)

    # ---- 필드 ----
    def field_name(self, reg: Register, fld: Field) -> None:
        parts = split_name(fld.name)
        if parts is None:
            self.report("E-NAME-FORMAT", reg, fld, "이름 형식 오류")
            return
        base, indices, (msb, lsb) = parts
        element = self.groups[base].element
        if element and fld.width != element and "BITS" not in fld.bad:
            self.report("E-SLICE-WIDTH", reg, fld, f"배열 폭 다름 · {element}비트여야 함")
        elif not element and msb - lsb + 1 != fld.width and "BITS" not in fld.bad:
            self.report("E-SLICE-WIDTH", reg, fld, "구간과 비트 폭 다름")
        mux = parsed(fld, "MUX")
        if mux and mux is not BAD and len(mux) > len(indices) + 1:
            self.report("E-ARR-NOMUX", reg, fld, f"배열 번호 부족 · 선택 신호 {len(mux)}개")

    def attrs(self, obj: Any, report: Callable[[str, str], None]) -> None:
        for key, value in obj.attrs.items():
            attr = self.registry.get(key)
            if attr is None:
                report("W-ATTR-UNKNOWN", f"알 수 없는 속성 {key}")
            elif value is None or value == "":
                continue
            elif key in _PARSERS:
                if _parse(key, str(value).strip()) is BAD:
                    report("E-VALUE-FORMAT", f"형식 오류 {key}")
            elif attr.choices is not None and str(value) not in map(str, attr.choices):
                report("E-ATTR-CHOICE", "허용 값 아님")
            elif attr.type in _TYPES and not isinstance(value, _TYPES[attr.type]):
                report("E-VALUE-FORMAT", f"형식 오류 {key}")

    def field_attrs(self, reg: Register, fld: Field) -> None:
        self.attrs(fld, lambda *a: self.report(a[0], reg, fld, a[1]))
        attrs = fld.attrs
        access = ACCESS.get(fld.sw)
        if attrs.get("IN") and not attrs.get("LOAD") and access and access["write"]:
            self.report("E-LOAD-MISSING", reg, fld, "LOAD 없음 · SW 쓰기가 저장되지 않음")
        for key in ("IN", "LOAD", "OVR_EN", "OVR_VAL"):
            signal = parsed(fld, key) if key in attrs else None
            if signal and signal is not BAD and signal[0] == "field":
                place = 2 if key in ("IN", "LOAD") else 1
                short, target = signal[place], self.connection(reg, fld, key)[place]
                if self.width_of(target) is None:
                    text, name = f"없는 필드 {'.'.join(target)}", target[0]
                    if place == 1 and len(target) == 1 and name in self.owners:
                        text = (
                            f"같은 이름이 둘 이상 {name} · {self.owners[name][0]}.{name}처럼 적기"
                        )
                    self.report("E-REF-NOFIELD", reg, fld, text)
                elif short != target and self.width_of(short) is not None:
                    text = f"필드와 묶음의 이름이 같음 {short[0]} · {'.'.join(target)}처럼 적기"
                    self.report("E-REF-NOFIELD", reg, fld, text)
        if attrs.get("MUX") and fld.name[-1:] != "]" and split_name(fld.name):
            self.report("E-ARR-NOMUX", reg, fld, "배열 번호 없음 · MUX는 배열 필드에만 씀")
        self.override(reg, fld)

    def connection(self, reg: Register, fld: Field, key: str) -> Any:
        return connection(reg, fld, key, self.owners)

    def width_of(self, target: tuple[str, ...]) -> int | None:
        """`레지스터.필드` 또는 MUX가 없는 묶음의 이름이 가리키는 폭. 없으면 None."""
        if len(target) == 1:
            group = self.groups.get(target[0])
            return group.width if group and not group.is_muxed else None
        if self._widths is None:
            self._widths = {(r.name, f.name): f.width for r in self.map.registers for f in r.fields}
        return self._widths.get(target)

    def override(self, reg: Register, fld: Field) -> None:
        enable, value = self.connection(reg, fld, "OVR_EN"), self.connection(reg, fld, "OVR_VAL")
        if (enable is None) != (value is None):
            self.report("E-OVR-PAIR", reg, fld, "OVR_EN·OVR_VAL은 함께 적음")
        if enable and enable is not BAD and self.signal_width(enable, 1) not in (1, None):
            self.report("E-OVR-WIDTH", reg, fld, "OVR_EN은 1비트여야 함")
        if value and value is not BAD and "BITS" not in fld.bad:
            parts = split_name(fld.name) if fld.name[-1:] == "]" else None
            needed = self.groups[parts[0]].width if parts else fld.width
            if self.signal_width(value, needed) not in (needed, None):
                self.report("E-OVR-WIDTH", reg, fld, f"OVR_VAL 폭 다름 · {needed}비트 필요")

    def signal_width(self, signal: tuple, default: int) -> int | None:
        kind, target, place = signal
        if kind == "field":
            return self.width_of(target) or None  # 비트를 모르는 필드는 폭이 0이다
        if not place:
            return default
        msb, lsb = port_place(place, default)[1]
        return msb - lsb + 1

    # ---- 묶음 ----
    def group(self, group: Group) -> None:
        first, lanes = group.members[0], group.lanes()
        for key in ("CLK", "OUT", "OVR_EN", "OVR_VAL", "IN"):
            if key == "IN" and group.is_muxed:
                continue  # 필드마다 따로 받는다
            if key in ("IN", "OUT") and not group.is_muxed:
                # 조각마다 다르게 연결할 수 있다. 일부만 비우면 빠뜨린 것으로 본다
                if len({parsed(f, key) is None for _, f in group.members}) > 1:
                    self.report("E-GROUP-DIFF", *first, f"묶음 값 다름 {key}")
            elif len({self.connection(r, f, key) for r, f in group.members}) > 1:
                self.report("E-GROUP-DIFF", *first, f"묶음 값 다름 {key}")
        if len(group.signals - {-1}) > 1:
            self.report("E-GROUP-DIFF", *first, "묶음 값 다름 MUX")
        elif -1 not in group.signals:  # 틀린 MUX는 E-VALUE-FORMAT이 알린다
            for members in lanes.values():
                if len({parsed(f, "MUX") for _, f in members}) > 1:
                    self.report("E-GROUP-DIFF", *members[0], "묶음 값 다름 MUX")
        seen = set()
        for reg, fld in group.members:
            mux = parsed(fld, "MUX")
            if mux and mux is not BAD and mux not in seen:
                seen.add(mux)
                if twice := next((s for s in mux if mux.count(s) > 1), None):
                    text = f"같은 선택 신호 반복 {signal_name(*twice[:2])}"
                    self.report("E-MUX-DUP", reg, fld, text)
        if group.odd:
            self.report("E-GROUP-DIFF", *first, f"대괄호 수 다름 {group.odd.name}")
        elif not group.is_muxed and not group.depth:
            self.slices(group)
        elif group.is_even:
            self.array(group, lanes)

    def ports(self) -> None:
        """이름이 같은 포트의 비트 구간들을 하나로 합칠 수 있는지 본다."""
        shared = ports_of(self.map, self.groups)
        if not shared:
            return
        fields = [f for r in self.map.registers for f in r.fields if f.attrs]
        incomplete = any(
            "BITS" in f.bad or any(parsed(f, key) is BAD for key in PORT_KEYS) for f in fields
        )
        for (direction, name), uses in shared.items():
            for rule, use, message in port_problems(direction, name, uses):
                if rule == "E-OVR-WIDTH" or (incomplete and "빠짐" in message):
                    continue  # override()가 알리거나, 틀린 값에 적힌 비트일 수 있다
                self.report(rule, *use.member, message)

    def selectors(self) -> None:
        """이름이 같은 선택 신호들을 입력 포트 하나로 합칠 수 있는지 본다."""
        muxes = [parsed(f, "MUX") for r in self.map.registers for f in r.fields if "MUX" in f.attrs]
        for port in selectors_of(self.map).values():
            if port.odd:
                reg, fld, name = port.odd
                like = signal_name(port.name, port.numbers[0], port.bits)
                self.report("E-MUX-PORT", reg, fld, f"선택 신호 모양 다름 {name} · 앞은 {like}")
            elif port.missing and BAD not in muxes:  # 틀린 MUX에 적힌 원소일 수 있다
                number, lost = port.missing
                more = f" 외 {lost - 1}" if lost > 1 else ""
                text = f"선택 신호 빠짐 {signal_name(port.name, number)}{more}"
                self.report("E-MUX-PORT", *port.first, text)

    def slices(self, group: Group) -> None:
        """나눠 적은 필드가 0번 비트부터 이어지는지 본다."""
        expected = 0
        for msb, lsb in sorted((group.span(f) for _, f in group.members), key=lambda b: b[1]):
            if lsb != expected:
                gap = lsb > expected
                span = (lsb - 1, expected) if gap else (min(msb, expected - 1), lsb)
                text = f"구간 {'빈틈' if gap else '겹침'} {_slice(group.name, *span)}"
                self.report("E-SLICE-GAP", *group.members[0], text)
                return
            expected = msb + 1

    def array(self, group: Group, lanes: dict[Number, list[Member]]) -> None:
        """배열의 번호와 비트가 출력 포트를 빈틈과 겹침 없이 채우는지 본다."""
        rule = "E-MUX-GAP" if group.is_muxed else "E-SLICE-GAP"
        row = group.shape[-1] if group.shape else 1  # 마지막 차원의 폭
        gaps = []  # (lane의 첫 필드, 번호들, 채운 비트들)
        for lane, members in sorted(lanes.items()):
            first, choices = members[0], group.choices(members)
            if group.is_muxed:
                self.selection(first, choices)
            for choice, bits in sorted(choices.items()):
                numbers, count = (*lane, *choice), Counter(b[0] for b in bits)
                twice = min((at for at, n in count.items() if n > 1), default=None)
                if twice is not None:
                    what = "배열 번호" if group.element else "구간"
                    if group.shape and not group.element:
                        numbers = (*numbers, twice)
                    name = signal_name(group.name, numbers)
                    self.report("E-SLICE-GAP", *first, f"{what} 겹침 {name}")
                    return
                if len(count) < row:
                    gaps.append((first, numbers, count))
        absent = prod(group.dims) - len(lanes)
        if absent:
            at = _first_gap({_join(lane, group.dims) for lane in lanes}, prod(group.dims))
            name = signal_name(group.name, _split(at, group.dims))
            more = f" 외 {absent - 1}" if absent > 1 else ""
            self.report(rule, *group.members[0], f"배열 번호 빠짐 {name}{more}")
        elif gaps:
            first, numbers, count = gaps[0]
            name, at = signal_name(group.name, numbers), _first_gap(count, row)
            if group.is_muxed:
                lost = sum(row - len(count) for *_, count in gaps)
                more = f" 외 {lost - 1}" if lost > 1 else ""
                self.report(rule, *first, f"출력 비트 빠짐 {name}[{at}]{more}")
                return
            end = min((b for b in count if b > at), default=row) - 1
            self.report(rule, *first, f"구간 빈틈 {_slice(name, end, at)}")

    def selection(self, first: Member, choices: dict) -> None:
        """mux 하나의 선택 신호가 필드들을 고를 수 있는지 본다."""
        for n, (name, numbers, (msb, lsb)) in enumerate(parsed(first[1], "MUX")):
            needed = max(c[n] for c in choices).bit_length()
            if needed > msb - lsb + 1:
                text = f"선택 신호 폭 부족 · {signal_name(name, numbers)}는 {needed}비트 이상"
                self.report("E-MUX-WIDTH", *first, text)


def _first_gap(present: Collection[int], size: int) -> int:
    """비어 있는 첫 자리. 자리는 채운 것보다 하나 많이만 보면 나온다."""
    return next(at for at in range(min(size, len(present) + 1)) if at not in present)


# ==== 인스턴스 배치 =======================================================
class _Placed(NamedTuple):
    """인스턴스가 차지한 주소. 배열은 stride마다 size만큼이고, 그 사이는 비어 있다."""

    start: int
    size: int
    dim: int
    stride: int

    @property
    def end(self) -> int:
        return self.start + (self.dim - 1) * self.stride + self.size


def _meet(a: _Placed, b: _Placed) -> bool:
    """두 인스턴스의 요소 중 겹치는 것이 있다. dim이 커도 요소를 다 펼치지 않는다."""
    if a.dim > b.dim:
        a, b = b, a
    # a의 요소 중 b의 처음과 끝 사이에 걸치는 것만 본다. b의 요소에 대한 위치는 되풀이된다
    first = max(0, (b.start - a.start - a.size) // a.stride + 1)
    last = min(a.dim - 1, (b.end - 1 - a.start) // a.stride)
    count = min(last - first + 1, b.stride // gcd(a.stride, b.stride))
    for n in range(first, first + count):
        into = (a.start + n * a.stride - b.start) % b.stride  # b의 요소 시작에서 떨어진 거리
        if into < b.size or into + a.size > b.stride:
            return True
    return False


def _check_placement(project: Project) -> list[Issue]:
    top, maps = project.top, project.maps
    out = _Reporter(project)
    if not _IDENT.fullmatch(top.name):
        out.add("E-NAME-FORMAT", top, top.name, "이름 형식 오류")
    out.unread(top, top.name)
    for repair in project.repairs:
        out.add(repair.id, repair.obj, repair.path, repair.message)
    if top.name in maps:
        message = f"IP와 맵 이름 중복 {top.name} · :renmap 으로 고치기"
        out.add("E-TOP-DUP", maps[top.name], top.name, message)
    out.same_names(top.instances, lambda i: f"{top.name}/{i.name}")
    placed = []
    for inst in sorted(top.instances, key=attrgetter("offset")):
        path = f"{top.name}/{inst.name}"
        if not _IDENT.fullmatch(inst.name):
            out.add("E-NAME-FORMAT", inst, path, "이름 형식 오류")
        out.unread(inst, path)
        for key in inst.attrs:
            if key not in project.config.registry and key != "override":  # 4.4에서 예약한 키
                out.add("W-ATTR-UNKNOWN", inst, path, f"알 수 없는 속성 {key}")
        regmap = maps.get(inst.map)
        if regmap is None:
            out.add("E-INST-NOMAP", inst, path, "없는 맵")
            continue
        if inst.bad or regmap.bad:
            continue
        size, stride = regmap.size, inst.stride or regmap.size
        end = inst.offset + (inst.dim - 1) * stride + size
        if top.base + end > 1 << top.addr_width and not top.bad:
            out.add("E-INST-OUT", inst, path, "주소 공간 초과")
        if inst.dim > 1 and stride < size:
            out.add("E-ARR-STRIDE", inst, path, "STRIDE < 맵 크기")
        if size and inst.offset % size:
            out.add("W-ALIGN-SIZE", inst, path, "크기 정렬 아님")
        if size > 0:
            placed.append((_Placed(inst.offset, size, inst.dim, stride), inst, path))
    overlaps: dict[int, str] = {}
    nearby: list[tuple[_Placed, Instance]] = []  # 마지막 요소가 아직 끝나지 않은 인스턴스
    for place, inst, _ in placed:
        nearby = [(p, i) for p, i in nearby if p.end > place.start]
        for other, neighbor in nearby:
            if _meet(place, other):
                overlaps.setdefault(id(inst), neighbor.name)
                overlaps.setdefault(id(neighbor), inst.name)
        nearby.append((place, inst))
    for _, inst, path in placed:
        if id(inst) in overlaps:
            out.add("E-INST-OVERLAP", inst, path, f"주소 겹침 {overlaps[id(inst)]}")
    used = {inst.map for inst in top.instances}
    for regmap in maps.values():
        if not regmap.bad and (regmap.size < 1 or regmap.size & (regmap.size - 1)):
            out.add("W-MAP-POW2", regmap, regmap.name, "크기가 2의 거듭제곱 아님")
        if regmap.name not in used:
            out.add("W-MAP-UNUSED", regmap, regmap.name, "사용되지 않는 맵")
    return out.found
