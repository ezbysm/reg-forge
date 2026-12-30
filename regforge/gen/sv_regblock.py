"""SystemVerilog 레지스터 블록. TUI 사양 11.3의 RTL 동작 규칙.

여기서 신호와 식을 모두 정하고, 템플릿은 그것을 늘어놓기만 한다. 필드 값을 담는
F/F은 버스 클럭에서 돈다. Clock Domain이 다른 필드는 입력과 출력을 동기화 회로로 건넌다.
"""

import re
from dataclasses import dataclass, field
from math import prod
from pathlib import Path
from typing import Any

from regforge.core.cellfmt import ACCESS
from regforge.core.model import Field, Project, Register, RegMap
from regforge.core.validate import (
    BAD,
    Group,
    Place,
    connection,
    groups_of,
    is_whole,
    owners_of,
    parsed,
    port_place,
    port_problems,
    port_shape,
    ports_of,
    selectors_of,
    signal_name,
    split_name,
)

from .base import GenError, flat_name, render, storage_name


@dataclass
class Port:
    direction: str  # "input" | "output"
    name: str
    msb: int  # 배열이면 원소 하나의 비트 구간
    lsb: int
    dims: tuple[int, ...] = ()  # 배열이면 비트 앞에 오는 차원들

    @property
    def range(self) -> str:
        front = "".join(f"[{n - 1}:0]" for n in self.dims)
        return f"{front}[{self.msb}:{self.lsb}] " if self.msb or front else ""


@dataclass
class Store:
    """필드 하나의 값. constant가 있으면 F/F 없이 고정값이다."""

    name: str
    width: int
    comment: str
    reset: str = ""
    unset: bool = False  # 리셋 값이 적혀 있지 않아 0으로 둔 것
    constant: str | None = None
    steps: list[tuple[str, str]] = field(default_factory=list)  # (조건, 다음 값). 앞이 우선
    once: str = ""  # 한 번만 쓰는 필드의 쓰기 조건


@dataclass
class Sync:
    name: str
    width: int
    clock: str
    source: str
    reset: str


@dataclass
class Mux:
    name: str
    width: int
    clock: str
    select: str
    select_width: int
    reset: str
    cases: list[tuple[int, str]]


@dataclass
class ReadBack:
    index: int
    parts: list[tuple[int, int, str]]  # (msb, lsb, 신호)


def literal(value: int, width: int) -> str:
    return f"{width}'h{value:X}"


def _rtl(project: Project) -> dict[str, Any]:
    """공용 설정의 rtl:. 정해지지 않은 값을 대신 정하지 않는다."""
    rtl = project.config.rtl
    if not rtl:
        raise GenError("RTL 설정 없음 · regforge.yaml에 rtl: 추가")
    wanted = {
        "bus": ("protocol",), "clock": ("port",), "reset": ("port", "active", "timing"),
        "port_name": (), "input_affix": ("prefix", "suffix"), "output_affix": ("prefix", "suffix"),
    }  # fmt: skip
    for key, inner in wanted.items():
        value = rtl.get(key)
        if value is None:
            raise GenError(f"rtl.{key} 없음 · regforge.yaml에 추가")
        for name in inner:
            if not isinstance(value, dict) or value.get(name) is None:
                raise GenError(f"rtl.{key}.{name} 없음 · regforge.yaml에 추가")
    if rtl["bus"]["protocol"] != "apb":
        raise GenError(f"지원하지 않는 버스 {rtl['bus']['protocol']} · apb만 가능")
    if rtl["reset"]["active"] not in ("low", "high"):
        raise GenError("rtl.reset.active는 low 또는 high")
    if rtl["reset"]["timing"] not in ("async", "sync"):
        raise GenError("rtl.reset.timing은 async 또는 sync")
    if rtl.get("sync") not in (None, "two_stage"):
        raise GenError(f"지원하지 않는 rtl.sync {rtl['sync']} · two_stage만 가능")
    return rtl


_BUS_PORTS = ("psel", "penable", "pwrite", "paddr", "pwdata", "prdata", "pready", "pslverr")


class _Block:
    def __init__(self, project: Project, regmap: RegMap):
        self.rtl, self.map = _rtl(project), regmap
        self.registers = sorted(regmap.registers, key=lambda r: r.offset)
        self.groups, self.selectors = groups_of(regmap), selectors_of(regmap)
        self.owners = owners_of(regmap, self.groups)
        self.shared = ports_of(regmap, self.groups)
        self.merged: set[str] = set()  # 구간들을 합친 포트
        self.fields = {(r.name, f.name): (r, f) for r in self.registers for f in r.fields}
        self.ports: dict[str, Port] = {}
        self.stores: list[Store] = []
        self.wires: list[tuple[int, str, str]] = []  # (폭, 이름, 식)
        self.syncs: dict[str, Sync] = {}
        self.muxes: list[Mux] = []
        self.assigns: list[tuple[str, str]] = []
        self.pieces: list[tuple[int, str, str]] = []  # 조각으로 나눠 내보낼 묶음 (폭, 이름, 식)
        self.has_once = False

        self.clock = self.rtl["clock"]["port"]
        self.reset = self.rtl["reset"]["port"]
        named = self.rtl["bus"].get("ports") or {}
        self.bus = {n: named.get(n, n) for n in _BUS_PORTS}
        self.taken = {self.clock, self.reset, *self.bus.values()}
        self.address_width = max(3, (regmap.size - 1).bit_length())

    # ---- 이름과 포트 ----
    def where(self, reg: Register, fld: Field) -> str:
        return f"{self.map.name}/{reg.name}.{fld.name}"

    def group_of(self, fld: Field) -> Group | None:
        parts = split_name(fld.name) if fld.name[-1:] == "]" else None
        return self.groups[parts[0]] if parts else None

    def auto_name(self, reg: Register, fld: Field, whole: bool) -> str:
        """`port:`만 적었을 때의 기본 이름. 묶음의 포트는 레지스터 이름을 넣지 않는다."""
        if group := self.group_of(fld):
            return group.name.lower() if whole else flat_name(fld).lower()
        try:
            return self.rtl["port_name"].format(
                reg=reg.name, reg_lower=reg.name.lower(), name=flat_name(fld),
                name_lower=flat_name(fld).lower(), map=self.map.name,
                map_lower=self.map.name.lower(),
            )  # fmt: skip
        except (KeyError, IndexError, ValueError) as e:
            raise GenError(f"rtl.port_name 형식 오류: {e}") from None

    def port(
        self, direction: str, base: str, msb: int, lsb: int = 0, dims: tuple[int, ...] = ()
    ) -> str:
        affix = self.rtl[f"{direction}_affix"]
        name = f"{affix['prefix']}{base}{affix['suffix']}"
        port, old = Port(direction, name, msb, lsb, dims), self.ports.get(name)
        if name in self.taken or (old and (direction == "output" or old != port)):
            raise GenError(f"포트 이름이 겹침: {name} · port: 이름 으로 다르게 지정")
        self.ports[name] = port
        return name

    def part(self, direction: str, base: str, place: Place, where: str) -> str:
        """대괄호를 적은 포트의 한 부분. 이름이 같은 것들은 포트 하나가 된다."""
        uses = self.shared[direction, base]
        if port_problems(direction, base, uses):
            raise GenError(f"{where} · 포트 {base}의 비트 구간 오류 · regforge check 로 확인")
        dims, width = port_shape(uses)
        affix = self.rtl[f"{direction}_affix"]
        name = f"{affix['prefix']}{base}{affix['suffix']}"
        if name not in self.merged:
            self.port(direction, base, width - 1, dims=dims)
            self.merged.add(name)
        numbers, bits = place
        return signal_name(name, numbers, None if width == 1 else bits)

    def domain(self, fld: Field) -> str:
        """필드의 클럭 신호. CLK가 비어 있으면 버스 클럭."""
        clk = parsed(fld, "CLK")
        if not clk or clk[2] is None or clk[2] == self.clock:
            return self.clock
        if self.rtl.get("sync") is None:
            raise GenError(f"rtl.sync 없음 · {fld.name}의 CLK가 버스 클럭과 다름")
        return self.port("input", clk[2], 0)

    def cross(self, source: str, width: int, clock: str, reset: str, tag: str) -> str:
        """source를 clock 도메인으로 건넨 신호."""
        name = re.sub(r"\W+", "_", f"sync_{tag}_{source}").lower().rstrip("_")
        while name in self.syncs and (self.syncs[name].source, self.syncs[name].reset) != (
            source,
            reset,
        ):
            name += "_"  # 구간을 적은 포트, 또는 같은 신호를 다른 값으로 리셋해야 하는 경우
        self.syncs.setdefault(name, Sync(name, width, clock, source, reset))
        return name

    # ---- 신호 연결 ----
    def reference(self, path: tuple[str, ...], where: str) -> tuple[str, int, int]:
        """`레지스터.필드`나 나눠 적은 필드 전체 → (신호, 폭, 리셋 값)."""
        if len(path) == 2:
            if path not in self.fields:
                raise GenError(f"{where} · 없는 필드 {'.'.join(path)}")
            reg, fld = self.fields[path]
            return storage_name(reg, fld), fld.width, fld.reset or 0
        group = self.groups.get(path[0])
        if group is None or group.is_muxed:
            raise GenError(f"{where} · 없는 필드 {path[0]}")
        bits = self.whole(group) if group.is_even else []
        if len(bits) != group.width:
            raise GenError(f"{where} · {path[0]}에 빠진 필드가 있음 · regforge check 로 확인")
        name = f"whole_{group.name.lower()}"
        if all(w[1] != name for w in self.wires):
            self.wires.append((group.width, name, self.join(bits)))
        return name, group.width, self.reset_of(bits)

    @staticmethod
    def whole(group: Group) -> list:
        """MUX가 없는 묶음의 모든 비트. 자리는 포트 전체에서 센다."""
        bits = []
        for reg, fld in group.members:
            msb, lsb = group.span(fld)
            bits += [(at, reg, fld, at - lsb) for at in range(lsb, msb + 1)]
        return bits

    @staticmethod
    def join(bits: list) -> str:
        """펼친 비트들을 높은 비트부터 이어 붙인 식. 이어지는 비트는 한 조각으로 적는다."""
        pieces: list[list] = []
        for _, reg, fld, at in sorted(bits, key=lambda b: b[0], reverse=True):
            name = storage_name(reg, fld)
            if pieces and pieces[-1][0] == name and pieces[-1][2] == at + 1:
                pieces[-1][2] = at
            else:
                pieces.append([name, at, at])
        return "{" + ", ".join(f"{n}[{a}:{b}]" for n, a, b in pieces) + "}"

    @staticmethod
    def reset_of(bits: list) -> int:
        value = 0
        for position, _, fld, at in bits:
            value |= ((fld.reset or 0) >> at & 1) << position
        return value

    def source(self, reg: Register, fld: Field, key: str, clock: str) -> str:
        """IN이나 LOAD의 값. 버스 클럭 도메인에서 쓸 수 있는 식으로 돌려준다."""
        kind, modifier, arg, place = connection(reg, fld, key, self.owners)
        where, group = self.where(reg, fld), self.group_of(fld)
        whole = group is not None and is_whole(group, key)
        sliced = whole and key == "IN"
        if sliced and not group.is_even:
            raise GenError(f"{where} · 대괄호 수가 다름 · regforge check 로 확인")
        dims = group.dims if sliced else ()
        # LOAD는 꺼진 값으로 리셋한다. 아니면 리셋이 풀린 직후에 입력이 실린다
        idle = 1 if key == "LOAD" and modifier == "activelow" else 0
        total = group.width if sliced else fld.width if key == "IN" else 1
        if kind == "number":
            if arg >> total:
                raise GenError(f"{where} · {key} 값 {arg}이 폭 {total}비트를 넘음")
            at = group.span(fld)[1] if sliced else 0
            width = fld.width if key == "IN" else 1
            return literal(arg >> at & (1 << width) - 1, width)
        if kind == "port" and place:
            numbers, bits = port_place(place, total)
            if clock == self.clock and sliced:  # 구간 안에서 이 필드의 자리
                msb, lsb = group.span(fld)
                bits, sliced = (bits[1] + msb, bits[1] + lsb), False
            signal = self.part("input", arg, (numbers, bits), where)
            if clock != self.clock:
                signal = self.cross(signal, total, self.clock, literal(idle, total), "bus")
        elif kind == "port":
            base = arg or self.auto_name(reg, fld, whole) + ("_load" if key == "LOAD" else "")
            signal, width = self.port("input", base, total // prod(dims) - 1, dims=dims), total
            if clock == self.clock and dims:
                numbers, (msb, lsb) = group.place(fld)
                signal += "".join(f"[{n}]" for n in numbers)
                signal += "" if fld.width == group.shape[-1] else f"[{msb}:{lsb}]"
                sliced = False
            elif clock == self.clock:
                sliced = sliced and total > 1  # 1비트 포트에는 구간을 붙일 수 없다
            else:
                signal = self.cross(signal, width, self.clock, literal(idle, width), "bus")
        else:
            signal, width, _ = self.reference(arg, where)
            if width != total:
                raise GenError(f"{where} · {key} 폭 다름 · {total}비트 필요, {width}비트")
        if sliced:
            msb, lsb = group.span(fld)
            signal = f"{signal}[{msb}:{lsb}]"
        return f"~{signal}" if modifier == "activelow" else signal

    # ---- 필드 ----
    def store(self, index: int, reg: Register, fld: Field) -> None:
        where, access = self.where(reg, fld), ACCESS.get(fld.sw)
        signals = {
            k: parsed(fld, k) for k in ("IN", "LOAD", "OUT", "CLK", "MUX", "OVR_EN", "OVR_VAL")
        }
        if access is None or fld.width < 1 or any(v is BAD for v in signals.values()):
            raise GenError(f"{where} · 값 오류 · regforge check 로 확인")
        if fld.reset is not None and fld.reset >> fld.width:
            raise GenError(f"{where} · 리셋값 폭 초과")
        name = storage_name(reg, fld)
        if any(s.name == name for s in self.stores):
            raise GenError(f"{where} · 대소문자만 다른 이름과 겹침")
        reset = literal(fld.reset or 0, fld.width)
        store = Store(name, fld.width, f"{reg.name}.{fld.name} {fld.sw}", reset, fld.reset is None)
        self.stores.append(store)
        if signals["LOAD"] and not signals["IN"]:
            raise GenError(f"{where} · IN 없이 LOAD만 있음")
        changes = signals["IN"] or access["write"] or access["read_effect"]
        if fld.type == "constant" or not changes:
            store.constant = reset
            return
        width = fld.width
        if signals["IN"]:
            clock = self.domain(fld)
            value = self.source(reg, fld, "IN", clock)
            load = self.source(reg, fld, "LOAD", clock) if signals["LOAD"] else "1'b1"
            store.steps.append((load, value))  # 하드웨어가 이긴다
            if not signals["LOAD"]:
                return
        if access["write"]:
            data = f"{self.bus['pwdata']}[{fld.msb}:{fld.lsb}]"
            after = {
                "normal": data, "clear": f"{{{width}{{1'b0}}}}", "set": f"{{{width}{{1'b1}}}}",
                "one_clear": f"{name} & ~{data}", "one_set": f"{name} | {data}",
                "one_toggle": f"{name} ^ {data}", "zero_clear": f"{name} & {data}",
                "zero_set": f"{name} | ~{data}", "zero_toggle": f"{name} ^ ~{data}",
            }[access["write_function"]]  # fmt: skip
            condition = f"write_hit[{index}]"
            if access["write_once"]:
                store.once, self.has_once = condition, True
                condition = f"{condition} && !{name}_written"
            store.steps.append((condition, after))
        if access["read_effect"]:
            bit = "1'b0" if access["read_effect"] == "clear" else "1'b1"
            store.steps.append((f"read_hit[{index}]", f"{{{width}{{{bit}}}}}"))
        if str(fld.attrs.get("RTZ", "")).lower() == "true":
            store.steps.append(("1'b1", f"{{{width}{{1'b0}}}}"))

    # ---- 출력 ----
    def output(self, reg: Register, fld: Field, group: Group | None) -> None:
        """필드 하나나 묶음 하나의 출력 포트."""
        out = parsed(fld, "OUT")
        if not out:
            return
        clock, where = self.domain(fld), self.where(reg, fld)
        if group and group.is_muxed:
            signal, width = self.mux(group, clock, where), group.width
        elif group:
            signal, width, reset = self.reference((group.name,), where)
            signal = self.to_domain(signal, width, clock, reset)
        else:
            signal, width = storage_name(reg, fld), fld.width
            signal = self.to_domain(signal, width, clock, fld.reset or 0)
        dims = group.dims if group else ()
        enable = connection(reg, fld, "OVR_EN", self.owners)
        value = connection(reg, fld, "OVR_VAL", self.owners)
        if enable and value:
            chosen = self.override(value, width, clock, where, "OVR_VAL", dims)
            signal = f"{self.override(enable, 1, clock, where, 'OVR_EN')} ? {chosen} : {signal}"
        if group and not is_whole(group, "OUT"):
            name = f"pieces_{group.name.lower()}"
            self.pieces.append((width, name, signal))
            for reg, fld in group.members:
                msb, lsb = group.span(fld)
                self.assigns.append((self.output_port(reg, fld), f"{name}[{msb}:{lsb}]"))
        elif group:
            self.assigns.append((self.output_port(reg, fld, group), signal))
        else:
            self.assigns.append((self.output_port(reg, fld), signal))

    def output_port(self, reg: Register, fld: Field, whole: Group | None = None) -> str:
        """필드 하나의 출력 포트. whole이면 그 묶음 전체의 포트다."""
        out = parsed(fld, "OUT")
        if not out:
            raise GenError(f"{self.where(reg, fld)} · OUT 없음 · regforge check 로 확인")
        width, dims = (whole.width, whole.dims) if whole else (fld.width, ())
        if out[3]:
            place = port_place(out[3], width)
            return self.part("output", out[2], place, self.where(reg, fld))
        name = out[2] or self.auto_name(reg, fld, whole is not None)
        return self.port("output", name, width // prod(dims) - 1, dims=dims)

    def to_domain(self, signal: str, width: int, clock: str, reset: int) -> str:
        if clock == self.clock:
            return signal
        return self.cross(signal, width, clock, literal(reset, width), clock)

    def override(
        self, signal: tuple, width: int, clock: str, where: str, key: str, dims: tuple = ()
    ) -> str:
        kind, target, place = signal
        if kind == "port" and place:
            place = port_place(place, width)
            found, name = place[1][0] - place[1][1] + 1, self.part("input", target, place, where)
        elif kind == "port":  # 폭을 적지 않으면 출력 포트와 같은 모양
            found = width
            name = self.port("input", target, width // prod(dims) - 1, dims=dims)
        else:
            name, found, reset = self.reference(target, where)
            name = self.to_domain(name, found, clock, reset)
        if found != width:
            raise GenError(f"{where} · {key} 폭 다름 · {width}비트 필요, {found}비트")
        return name

    def mux(self, group: Group, clock: str, where: str) -> str:
        """배열 출력. 고르지 않은 앞 번호마다 mux가 하나씩 있다."""
        if not group.is_even:
            raise GenError(f"{where} · MUX가 배열과 맞지 않음 · regforge check 로 확인")
        lanes = sorted(group.lanes().items(), reverse=True)
        if len(lanes) != prod(group.dims):
            raise GenError(f"{where} · 배열에 빠진 필드가 있음 · regforge check 로 확인")
        names = [self.lane_mux(group, lane, members, clock) for lane, members in lanes]
        return "{" + ", ".join(names) + "}" if group.dims else names[0]

    def lane_mux(self, group: Group, lane: tuple[int, ...], members: list, clock: str) -> str:
        """선택된 필드의 값을 F/F에 싣는다. 고른 필드가 없으면 이전 값을 유지한다.

        리셋 값은 선택 값이 가장 작은 필드의 것이다.
        """
        where, signals = self.where(*members[0]), parsed(members[0][1], "MUX")
        widths = [msb - lsb + 1 for *_, (msb, lsb) in signals]
        width = group.shape[-1] if group.shape else 1
        by_choice = group.choices(members)
        if any(len(b) != width for b in by_choice.values()):
            raise GenError(f"{where} · 배열에 빠진 필드가 있음 · regforge check 로 확인")
        cases = []
        for choice, bits in sorted(by_choice.items()):
            code = 0
            for n, size, (name, *_) in zip(choice, widths, signals, strict=True):
                if n >> size:
                    raise GenError(f"{where} · 선택 신호 {name}의 폭 {size}비트로 {n}번을 못 고름")
                code = code << size | n
            cases.append((code, self.crossed_join(bits, clock)))
        select = ", ".join(self.selector(name, numbers, where) for name, numbers, _ in signals)
        name = "_".join(["mux", group.name.lower(), *map(str, lane)])
        while any(m.name == name for m in self.muxes):  # `t[1]`과 `t_1`
            name += "_"
        reset = literal(self.reset_of(by_choice[min(by_choice)]), width)
        self.muxes.append(Mux(name, width, clock, "{" + select + "}", sum(widths), reset, cases))
        return name

    def selector(self, name: str, numbers: tuple[int, ...], where: str) -> str:
        """선택 신호. 배열이면 모든 원소를 담은 입력 포트 하나의 한 칸이다."""
        port = self.selectors[name]
        if port.odd or port.missing:
            raise GenError(f"{where} · 선택 신호 {name}의 배열 오류 · regforge check 로 확인")
        return signal_name(self.port("input", name, *port.bits, port.dims), numbers)

    def crossed_join(self, bits: list, clock: str) -> str:
        text = self.join(bits)
        if clock != self.clock:
            for _, reg, fld, _ in bits:
                name = storage_name(reg, fld)
                crossed = self.to_domain(name, fld.width, clock, fld.reset or 0)
                if crossed not in text:
                    text = text.replace(f"{name}[", f"{crossed}[")
        return text

    # ---- 전체 ----
    def build(self) -> dict[str, Any]:
        if not self.registers:
            raise GenError(f"{self.map.name} · 레지스터가 없음")
        reads, seen = [], set()
        for index, reg in enumerate(self.registers):
            if reg.offset % 4 or reg.offset + 4 > self.map.size or reg.offset in seen:
                raise GenError(f"{self.map.name}/{reg.name} · 오프셋 오류 · regforge check 로 확인")
            seen.add(reg.offset)
            for fld in reg.fields:
                self.store(index, reg, fld)
            parts = [
                (f.msb, f.lsb, storage_name(reg, f)) for f in reg.fields if ACCESS[f.sw]["read"]
            ]
            reads.append(ReadBack(index, parts))
        done = set()
        for reg in self.registers:
            for fld in reg.fields:
                group = self.group_of(fld)
                if group is None:
                    self.output(reg, fld, None)
                elif group.name not in done:
                    done.add(group.name)
                    self.output(reg, fld, group)
        reset = self.rtl["reset"]
        low = reset["active"] == "low"
        edge = f" or {'negedge' if low else 'posedge'} {self.reset}"
        return {
            "name": f"{self.map.name}_regs", "map": self.map, "bus": self.bus,
            "clock": self.clock, "reset": self.reset,
            "reset_edge": edge if reset["timing"] == "async" else "",
            "in_reset": f"!{self.reset}" if low else self.reset,
            "address_width": self.address_width, "ports": list(self.ports.values()),
            "stores": self.stores, "wires": self.wires, "syncs": list(self.syncs.values()),
            "muxes": self.muxes, "assigns": self.assigns, "pieces": self.pieces, "reads": reads,
            "registers": self.registers,
        }  # fmt: skip


def sv_regblock(project: Project, map_name: str, template: Path | None = None) -> str:
    data = _Block(project, project.maps[map_name]).build()
    return render("sv_regblock.sv.j2", template, ip=project.name, **data)
