"""속성(열) 레지스트리. TUI 사양 5장."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from . import cellfmt

SW_VALUES = list(cellfmt.ACCESS)
VALUE_TYPES = (
    "text", "int", "hex", "enum", "bool", "bits", "port", "net", "net_active", "mux", "override",
)  # fmt: skip
SIGNAL_TYPES = ("port", "net", "net_active", "mux", "override")


@dataclass
class AttrDef:
    key: str  # 열 이름. 대문자
    title: str  # 머리글 표시
    label: str | None  # 레지스터 맵 포맷의 열 라벨. 포맷에 없으면 None
    levels: str  # 값이 있는 단계: "I", "R", "F"의 조합
    type: str  # VALUE_TYPES 중 하나
    width: int  # 기본 표시 폭(글자 수)
    group: str  # 열 설정 팝업의 분류
    choices: list[str] | None = None
    default: Any = None  # 비어 있을 때 쓰는 값. 저장하지 않는다
    derived: bool = False  # 계산 속성이면 편집 불가
    summary: str | None = None  # 접힌 레지스터 행의 요약 방식
    builtin: bool = True
    whole: bool = False  # 잘리면 다른 값으로 읽히는 열. 표에서 내용에 맞춰 넓힌다(9.3)


_WHOLE = "NAME ADDR OFF TYPE MAP SIZE DIM STRIDE BITS W SW RESET VOL RTZ".split()


def _attr(key, label, levels, type_, width, group, **options) -> AttrDef:
    whole = key in _WHOLE
    return AttrDef(key, key, label, levels, type_, width, group, whole=whole, **options)


BUILTIN: list[AttrDef] = [
    _attr("NAME", "Identifier", "IRF", "text", 32, "식별"),
    _attr("ADDR", None, "IR", "hex", 11, "주소", derived=True),
    _attr("OFF", "Offset", "IR", "hex", 11, "주소"),
    _attr("TYPE", "Type", "IRF", "enum", 13, "식별",
          choices=list(cellfmt.FIELD_TYPES), default="configuration"),
    _attr("MAP", None, "I", "text", 13, "주소"),
    _attr("SIZE", None, "I", "hex", 6, "주소"),
    _attr("DIM", None, "I", "int", 4, "주소"),
    _attr("STRIDE", None, "I", "hex", 7, "주소"),
    _attr("BITS", "Position", "F", "bits", 6, "비트", summary="count"),
    _attr("W", None, "F", "int", 3, "비트", derived=True),
    _attr("SW", "Access", "F", "enum", 6, "접근",
          choices=SW_VALUES, summary="same_or_mixed"),
    _attr("RESET", "Reset Value", "F", "hex", 11, "리셋"),
    _attr("VOL", "Hardware Volatile", "RF", "enum", 9, "접근",
          choices=["true", "false", "calculate"]),
    _attr("RTZ", "Return To Zero", "F", "bool", 5, "리셋", default=False),
    _attr("IN", "Input Value", "F", "net", 14, "RTL"),
    _attr("LOAD", "Load Enable", "F", "net_active", 14, "RTL"),
    _attr("OUT", "Output Port", "F", "port", 14, "RTL"),
    _attr("CLK", "Clock Domain", "F", "port", 14, "RTL"),
    _attr("MUX", "Mux Selection", "F", "mux", 20, "RTL"),
    _attr("OVR_EN", "Override Enable", "F", "override", 14, "RTL"),
    _attr("OVR_VAL", "Override Value", "F", "override", 14, "RTL"),
    _attr("TITLE", "Title", "IRF", "text", 16, "문서"),
    _attr("C_NAME", None, "RF", "text", 24, "펌웨어", derived=True),
    _attr("DESC", "Description", "IRF", "text", 24, "문서"),
    _attr("CHK", None, "IRF", "text", 20, "식별", derived=True),
]  # fmt: skip

# 내장 뷰(6.2)
DEFAULT_VIEWS = {
    name: columns.split()
    for name, columns in {
        "기본": "NAME ADDR OFF BITS W TYPE SW RESET DESC CHK",
        "주소": "NAME ADDR OFF MAP SIZE DIM STRIDE BITS W CHK",
        "RTL": "NAME ADDR OFF BITS W TYPE SW RESET RTZ IN LOAD OUT CLK MUX OVR_EN OVR_VAL CHK",
        "FW": "NAME ADDR OFF BITS W SW RESET VOL C_NAME DESC",
        "검증": "NAME ADDR OFF BITS TYPE SW RESET VOL RTZ CHK",
        "문서": "NAME ADDR OFF BITS SW RESET TITLE DESC",
    }.items()
}


def allows_line_breaks(attr: AttrDef) -> bool:
    """값에 줄바꿈을 쓸 수 있는 열. Description과, 설정에서 더한 글자 열."""
    return attr.key == "DESC" or (attr.type == "text" and attr not in BUILTIN)


class Registry:
    """내장 속성 뒤에 공용 설정의 사용자 속성을 붙인 순서 있는 목록."""

    def __init__(self, user: Iterable[AttrDef] = ()):
        self._attrs = {a.key: a for a in BUILTIN}
        for attr in user:
            if attr.key in self._attrs:
                raise ValueError(f"이미 있는 열: {attr.key}")
            self._attrs[attr.key] = attr

    def __getitem__(self, key: str) -> AttrDef:
        return self._attrs[key]

    def __contains__(self, key: object) -> bool:
        return key in self._attrs

    def __iter__(self) -> Iterator[AttrDef]:
        return iter(self._attrs.values())

    def get(self, key: str) -> AttrDef | None:
        return self._attrs.get(key)

    def keys(self) -> list[str]:
        return list(self._attrs)
