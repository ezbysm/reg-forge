"""생성기 공통: 템플릿에 넘기는 평탄화 데이터와 이름 규칙. TUI 사양 11.3."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import jinja2

from regforge.core.cellfmt import ACCESS
from regforge.core.model import Field, Project, Register, RegMap

_SV_WORDS = set(
    "alias always and assert assign automatic begin bit break buf byte case cell class clocking "
    "config const constraint context continue cover default define disable do edge else end enum "
    "event export extends extern final for force foreach forever fork function generate if iff "
    "import initial inout input inside instance int integer interface join library local logic "
    "longint module nand new nor not null or output package packed parameter priority program "
    "property protected pull0 pull1 pure rand randc real ref reg release repeat return sequence "
    "shortint signed small solve specify static string strong0 strong1 struct super supply0 "
    "supply1 table tagged task this time tri type typedef union unique unsigned use var virtual "
    "void wait wand weak0 weak1 while wire with within wor xnor xor".split()
)


class GenError(Exception):
    """생성할 수 없는 이유."""


def flat_name(fld: Field) -> str:
    """대괄호를 밑줄로 바꾼 이름. reserved는 비트 번호를 붙여 구분한다."""
    if fld.name == "reserved":
        return f"reserved_{fld.lsb}"
    return re.sub(r"[\[:]", "_", fld.name).replace("]", "")


def sv_name(name: str) -> str:
    return f"{name}_" if name in _SV_WORDS else name


def storage_name(reg: Register, fld: Field) -> str:
    """RTL에서 필드 값을 담는 신호. UVM backdoor 경로도 이 이름을 쓴다."""
    return f"q_{reg.name}_{flat_name(fld)}".lower()


@dataclass
class FieldView:
    name: str
    flat: str
    c_name: str
    storage: str
    msb: int
    lsb: int
    width: int
    mask: int  # 시프트하기 전
    sw: str
    type: str
    reset: int | None
    volatile: bool
    readable: bool
    writable: bool
    title: str
    description: str
    attrs: dict[str, Any]


@dataclass
class RegisterView:
    name: str
    c_name: str
    offset: int
    reset: int | None
    fields: list[FieldView]
    title: str
    description: str
    attrs: dict[str, Any]

    @property
    def rights(self) -> str:
        reads = any(f.readable for f in self.fields)
        writes = any(f.writable for f in self.fields)
        return "RO" if not writes else "RW" if reads else "WO"


@dataclass
class MapView:
    name: str
    prefix: str
    size: int
    registers: list[RegisterView]
    title: str
    description: str
    attrs: dict[str, Any]


@dataclass
class InstanceView:
    name: str
    map: str
    offset: int
    address: int
    dim: int
    stride: int


def _volatile(fld: Field) -> bool:
    """VOL이 없거나 calculate면 하드웨어 입력(IN)이 있는지로 정한다."""
    value = fld.attrs.get("VOL")
    if value in (None, "") or str(value).lower() == "calculate":
        return bool(fld.attrs.get("IN"))
    return str(value).lower() in ("true", "1")


def view_field(project: Project, regmap: RegMap, reg: Register, fld: Field) -> FieldView:
    access = ACCESS[fld.sw]
    return FieldView(
        name=fld.name, flat=flat_name(fld), c_name=project.c_name(regmap, reg, fld),
        storage=storage_name(reg, fld), msb=fld.msb, lsb=fld.lsb, width=fld.width,
        mask=(1 << fld.width) - 1, sw=fld.sw, type=fld.type, reset=fld.reset,
        volatile=_volatile(fld), readable=access["read"], writable=access["write"],
        title=fld.title, description=fld.description, attrs=fld.attrs,
    )  # fmt: skip


def view_map(project: Project, regmap: RegMap) -> MapView:
    registers = [
        RegisterView(
            reg.name, project.c_name(regmap, reg), reg.offset, reg.reset,
            [view_field(project, regmap, reg, f) for f in reg.fields],
            reg.title, reg.description, reg.attrs,
        )
        for reg in sorted(regmap.registers, key=lambda r: r.offset)
    ]  # fmt: skip
    prefix = regmap.name.removesuffix("_map").upper()
    return MapView(regmap.name, prefix, regmap.size, registers, regmap.title,
                   regmap.description, regmap.attrs)  # fmt: skip


def view_instances(project: Project) -> list[InstanceView]:
    return [
        InstanceView(i.name, i.map, i.offset, project.top.base + i.offset, i.dim,
                     i.stride or project.maps[i.map].size)
        for i in sorted(project.top.instances, key=lambda i: i.offset)
    ]  # fmt: skip


# ---- 템플릿 --------------------------------------------------------------
def _comment(text: str) -> str:
    """한 줄 주석에 넣을 수 있게 줄바꿈과 주석 닫는 기호를 없앤다."""
    return " ".join(text.split()).replace("*/", "* /").replace("/*", "/ *").rstrip("\\")


@lru_cache
def _environment(folder: str) -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(folder), undefined=jinja2.StrictUndefined,
        trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True,
    )  # fmt: skip
    env.filters["comment"] = _comment
    env.filters["sv"] = sv_name
    return env


def render(name: str, template: Path | None = None, /, **data: Any) -> str:
    """기본 템플릿이나 사용자가 지정한 템플릿 파일을 채운다."""
    folder = template.parent if template else Path(__file__).parent / "templates"
    try:
        return _environment(str(folder)).get_template(template.name if template else name).render(
            **data
        )  # fmt: skip
    except jinja2.TemplateNotFound:
        raise GenError(f"템플릿 없음: {template or name}") from None
    except jinja2.TemplateError as e:
        raise GenError(f"템플릿 오류: {template or name} · {e}") from None


def check_unique(names: list[str], what: str) -> None:
    seen = set()
    for name in names:
        if name in seen:
            raise GenError(f"{what} 이름 중복: {name}")
        seen.add(name)
