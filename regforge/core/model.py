"""레지스터 맵 데이터 모델. TUI 사양 4장."""

import itertools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .attrs import DEFAULT_VIEWS, Registry
from .history import History

_uids = itertools.count(1)


def new_uid() -> int:
    """세션 안에서만 유일한 번호. 저장하지 않는다."""
    return next(_uids)


@dataclass
class KeyTrivia:
    """YAML 키 하나에 붙은 주석. 저장할 때 같은 키 옆에 다시 쓴다."""

    before: list[str] = field(default_factory=list)  # 바로 위의 주석 줄과 빈 줄(원문 그대로)
    eol: str | None = None  # 줄 끝 주석. '#'부터
    column: int = 0  # 줄 끝 주석이 시작하는 칸
    gap: int = 1  # 값과 줄 끝 주석 사이의 공백 수


Trivia = dict[str, KeyTrivia]  # 객체 안의 키 경로 → 주석. ""는 객체 이름이 적힌 줄


def _trivia() -> Any:
    return field(default_factory=dict, repr=False, compare=False, kw_only=True)


class Broken:
    """표로 읽을 수 없지만 고칠 수 있게 남겨 둔 것이 있는 객체."""

    bad: dict[str, str]  # 열 키 → 적힌 그대로의 글자. ""는 빠진 값. 정식 필드에는 임시값이 있다
    extra: list[tuple[str, str]]  # 쓸 수 없는 키와 겹친 키. (키, YAML로 적은 값)


def _bad() -> Any:
    return field(default_factory=dict, repr=False, kw_only=True)


def _extra() -> Any:
    return field(default_factory=list, repr=False, kw_only=True)


@dataclass
class Field(Broken):
    name: str  # 식별자 + 선택적 [번호]…[구간]. reserved 말고는 레지스터 안에서 유일
    msb: int
    lsb: int
    sw: str
    type: str = "configuration"
    reset: int | None = None  # 시프트하기 전 값. None은 미지정이며 0과 다르다
    title: str = ""
    description: str = ""
    attrs: dict[str, Any] = field(default_factory=dict)
    trivia: Trivia = _trivia()
    bad: dict[str, str] = _bad()
    extra: list[tuple[str, str]] = _extra()

    @property
    def width(self) -> int:
        return self.msb - self.lsb + 1

    @property
    def mask(self) -> int:
        """레지스터 안에서 차지하는 비트. 범위가 잘못된 필드는 0."""
        return ((1 << self.width) - 1) << self.lsb if self.width > 0 else 0


@dataclass
class Register(Broken):
    uid: int
    name: str
    offset: int
    fields: list[Field]
    title: str = ""
    description: str = ""
    attrs: dict[str, Any] = field(default_factory=dict)
    trivia: Trivia = _trivia()
    bad: dict[str, str] = _bad()
    extra: list[tuple[str, str]] = _extra()

    def sort_fields(self) -> None:
        self.fields.sort(key=lambda f: f.lsb)

    @property
    def reset(self) -> int | None:
        """필드 리셋을 합친 값. 미지정 필드는 0으로 보고, 모두 미지정이면 None."""
        known = [f for f in self.fields if f.reset is not None]
        if not known:
            return None
        value = 0
        for f in known:
            value |= (f.reset << f.lsb) & f.mask
        return value

    @property
    def used_bits(self) -> int:
        mask = 0
        for f in self.fields:
            mask |= f.mask
        return mask.bit_count()


@dataclass
class Instance(Broken):
    uid: int
    name: str
    map: str
    offset: int  # base 기준
    dim: int = 1
    stride: int = 0  # 0이면 대상 맵의 size
    attrs: dict[str, Any] = field(default_factory=dict)
    trivia: Trivia = _trivia()
    bad: dict[str, str] = _bad()
    extra: list[tuple[str, str]] = _extra()


@dataclass
class RegMap(Broken):
    name: str
    size: int
    registers: list[Register]
    title: str = ""
    description: str = ""
    attrs: dict[str, Any] = field(default_factory=dict)
    trivia: Trivia = _trivia()
    bad: dict[str, str] = _bad()
    extra: list[tuple[str, str]] = _extra()


@dataclass
class Top(Broken):
    name: str
    base: int
    instances: list[Instance]
    addr_width: int = 32
    description: str = ""
    attrs: dict[str, Any] = field(default_factory=dict)
    trivia: Trivia = _trivia()
    bad: dict[str, str] = _bad()
    extra: list[tuple[str, str]] = _extra()


@dataclass
class ProjectConfig:
    """내장 기본값에 공용 설정을 덮은 결과. TUI 사양 6.2."""

    path: Path | None = None  # 공용 설정 파일. 없으면 None
    reg_width: int = 32
    rtl: dict[str, Any] = field(default_factory=dict)
    c_name: str = "{map_prefix}_{reg}{_field}"
    registry: Registry = field(default_factory=Registry)
    views: dict[str, list[str]] = field(
        default_factory=lambda: {name: list(keys) for name, keys in DEFAULT_VIEWS.items()}
    )
    checks: dict[str, str] = field(default_factory=dict)
    outputs: list[dict[str, Any]] = field(default_factory=list)
    jump_each_instance: bool = False  # ]e가 같은 문제를 인스턴스마다 멈출지(10.4)


@dataclass
class Repair:
    """열면서 프로그램이 고친 것. 저장할 때까지 오류로 알린다."""

    id: str
    obj: Any
    path: str
    message: str


@dataclass
class Project:
    path: Path | None
    name: str
    top: Top
    maps: dict[str, RegMap]
    config: ProjectConfig
    tail: list[str] = field(default_factory=list, repr=False, compare=False)  # 파일 끝의 주석
    saved_text: str | None = field(default=None, repr=False, compare=False)
    disk_stamp: tuple[int, int] | None = field(default=None, repr=False, compare=False)
    repairs: list[Repair] = field(default_factory=list, repr=False, compare=False)
    history: History = field(default_factory=History, repr=False, compare=False)

    def address(self, instance: Instance, register: Register | None = None, index: int = 0) -> int:
        """절대 주소 = base + 인스턴스 offset + 요소 번호 × stride + 레지스터 offset."""
        if not 0 <= index < instance.dim:
            raise IndexError(f"{instance.name}[{index}]는 없음 (dim {instance.dim})")
        address = self.top.base + instance.offset
        if index:
            address += index * (instance.stride or self.maps[instance.map].size)
        return address + (register.offset if register else 0)

    def usage(self) -> dict[str, int]:
        """맵마다 최상위에서 쓰인 횟수. 배열은 dim만큼 센다."""
        count = dict.fromkeys(self.maps, 0)
        for instance in self.top.instances:
            if instance.map in count:
                count[instance.map] += instance.dim
        return count

    def c_name(self, regmap: RegMap, register: Register, fld: Field | None = None) -> str:
        field_name = re.sub(r"[\[:]", "_", fld.name).replace("]", "") if fld else ""
        return self.config.c_name.format(
            map_prefix=regmap.name.removesuffix("_map").upper(),
            reg=register.name,
            field=field_name,
            _field=f"_{field_name}" if fld else "",
        )


def fitting_size(registers: Iterable[Register]) -> int:
    """레지스터가 모두 들어가는 가장 작은 2의 거듭제곱."""
    end = max((r.offset + 4 for r in registers), default=4)
    return 1 << (end - 1).bit_length()


def free_name(taken: Iterable[str], name: str) -> str:
    """겹치면 _2, _3을 붙인다. 대괄호는 기본 이름 뒤에 그대로 둔다."""
    taken = set(taken)
    if name not in taken:
        return name
    base, bracket, rest = name.partition("[")
    n = 2
    while f"{base}_{n}{bracket}{rest}" in taken:
        n += 1
    return f"{base}_{n}{bracket}{rest}"
