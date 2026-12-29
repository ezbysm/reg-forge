"""IP 파일(*.reg.yaml) 읽기와 쓰기. TUI 사양 6.3, 6.4.

ruamel.yaml로 노드(값과 줄·칸 위치)까지만 읽고, 텍스트는 이 모듈이 직접 쓴다.
같은 데이터를 항상 같은 텍스트로 저장하고, 주석을 위치가 아니라 객체에 붙여
행을 옮기거나 지워도 다른 객체의 주석이 따라 움직이지 않게 하려는 것이다.
"""

import copy
import json
import re
from bisect import bisect_right
from collections.abc import Iterable
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from . import numfmt
from .attrs import SIGNAL_TYPES, Registry
from .cellfmt import ACCESS, FIELD_TYPES
from .model import (
    Field,
    Instance,
    KeyTrivia,
    Project,
    ProjectConfig,
    Register,
    RegMap,
    Top,
    Trivia,
    new_uid,
)

RESERVED = "reserved"
MAX_FLOW_DESCRIPTION = 60

_KEYS = {
    "top": ("ip", "base", "addr_width", "description", "instances", "maps"),
    "instance": ("map", "offset", "dim", "stride", "attrs"),
    "map": ("size", "title", "description", "registers", "attrs"),
    "register": ("offset", "title", "description", "fields", "attrs"),
    "field": ("bits", "type", "sw", "reset", "title", "description", "attrs"),
}


class LoadError(Exception):
    """파일을 열 수 없는 이유. 검사 규칙에 있는 오류면 id가 있다."""

    def __init__(self, message: str, line: int | None = None, id: str | None = None):
        self.message, self.line, self.id = message, line, id
        where = f" ({line}줄)" if line else ""
        super().__init__(f"{id}: {message}{where}" if id else f"{message}{where}")


class IntText(int):
    """선언되지 않은 속성의 정수. `0x10`처럼 적힌 모양을 그대로 보존한다."""

    text: str

    def __new__(cls, value: int, text: str = ""):
        self = super().__new__(cls, value)
        self.text = text
        return self


class PlainText(str):
    """따옴표 없이 적힌 실수·날짜 등. 해석하지 않고 적힌 대로 보존한다."""


# ==== 읽기 ================================================================
Pairs = dict[str, tuple[Node, Node]]  # 키 → (키 노드, 값 노드)


def _line(node: Node) -> int:
    return node.start_mark.line + 1


def _compose(text: str) -> Node | None:
    """C 파서가 네 배쯤 빠르다. 오류가 나면 이유와 줄 번호가 정확한 파이썬 파서로 다시 읽는다."""
    try:
        return YAML(typ="safe").compose(text)
    except YAMLError:
        return YAML(typ="safe", pure=True).compose(text)


def _is_null(node: Node) -> bool:
    return isinstance(node, ScalarNode) and str(node.tag).endswith(":null")


class _Loader:
    def __init__(self, text: str, config: ProjectConfig):
        self.text = text
        self.config = config
        self.anchors: dict[int, tuple[Trivia, str]] = {}  # 줄 → 그 줄의 주석이 붙을 자리

    # ---- 공통 ----
    def pairs(self, node: Node, what: str, allowed: Iterable[str] | None = None) -> Pairs:
        if _is_null(node):
            return {}
        if not isinstance(node, MappingNode):
            raise LoadError(f"{what} · 이름: 값 형태여야 함", _line(node))
        found: Pairs = {}
        for key, value in node.value:
            if not isinstance(key, ScalarNode):
                raise LoadError(f"{what} · 이름은 글자여야 함", _line(key))
            if key.value in found:
                raise LoadError(f"이름 중복 {key.value}", _line(key), "E-DUP-NAME")
            found[key.value] = (key, value)
        for name, (key, _) in found.items() if allowed else ():
            if name not in allowed:
                raise LoadError(f"{what} · 쓸 수 없는 키 {name}", _line(key))
        return found

    def anchor(self, trivia: Trivia, key: str, node: Node) -> None:
        self.anchors.setdefault(node.start_mark.line, (trivia, key))

    def anchor_keys(self, trivia: Trivia, pairs: Pairs) -> None:
        for name, (key, value) in pairs.items():
            self.anchor(trivia, name, key)
            if name == "attrs":
                self.anchor_nested(trivia, name, value)

    def anchor_nested(self, trivia: Trivia, path: str, node: Node) -> None:
        children = node.value if isinstance(node, MappingNode | SequenceNode) else ()
        for n, child in enumerate(children):
            key, value = child if isinstance(child, tuple) else (child, child)
            self.anchor(trivia, f"{path}.{n}", key)
            self.anchor_nested(trivia, f"{path}.{n}", value)

    def scalar(self, node: Node, what: str) -> str:
        if not isinstance(node, ScalarNode):
            raise LoadError(f"{what} · 값 하나여야 함", _line(node))
        return "" if _is_null(node) else node.value

    def text_of(self, pairs: Pairs, key: str) -> str:
        return self.scalar(pairs[key][1], key) if key in pairs else ""

    def number(self, pairs: Pairs, key: str, default: int | None = None, what: str = "") -> int:
        if key not in pairs:
            if default is None:
                raise LoadError(f"{what} · {key} 없음")
            return default
        node = pairs[key][1]
        try:
            value = numfmt.parse(self.scalar(node, key))
        except ValueError as e:
            raise LoadError(f"{key} · {e}", _line(node)) from None
        if value < 0:
            raise LoadError(f"{key} · 음수는 쓸 수 없음", _line(node))
        return value

    def require(self, pairs: Pairs, what: str, line: int, *keys: str) -> None:
        for key in keys:
            if key not in pairs:
                raise LoadError(f"{what} · {key} 없음", line)

    # ---- 객체 ----
    def project(self) -> Project:
        try:
            root = _compose(self.text)
        except YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            reason = getattr(e, "problem", None) or str(e).splitlines()[0]
            line = mark.line + 1 if mark else None
            raise LoadError(f"YAML 형식 오류 · {reason}", line) from None
        if root is None:
            raise LoadError("파일이 비어 있음")

        pairs = self.pairs(root, "파일 맨 위")
        if "registers" in pairs:
            line = _line(pairs["registers"][0])
            raise LoadError("최상위에는 레지스터를 둘 수 없음", line, "E-TOP-REG")
        pairs = self.pairs(root, "파일 맨 위", _KEYS["top"])
        if not self.text_of(pairs, "ip"):
            raise LoadError("IP 이름 없음")
        if "base" not in pairs:
            raise LoadError("base 없음")

        top = Top(
            name=self.text_of(pairs, "ip"),
            base=self.number(pairs, "base"),
            instances=[],
            addr_width=self.number(pairs, "addr_width", 32),
            description=self.text_of(pairs, "description"),
        )
        self.anchor_keys(top.trivia, pairs)
        if "instances" in pairs:
            for name, nodes in self.pairs(pairs["instances"][1], "instances").items():
                top.instances.append(self.instance(name, *nodes))
        maps = {}
        if "maps" in pairs:
            for name, (key, value) in self.pairs(pairs["maps"][1], "maps").items():
                if name == top.name:
                    raise LoadError(f"IP와 맵 이름 중복 {name}", _line(key), "E-TOP-DUP")
                maps[name] = self.regmap(name, key, value)
        project = Project(None, top.name, top, maps, self.config)
        self.attach_comments(root, project)
        return project

    def instance(self, name: str, key: Node, node: Node) -> Instance:
        pairs = self.pairs(node, name, _KEYS["instance"])
        self.require(pairs, name, _line(key), "map", "offset")
        if (dim := self.number(pairs, "dim", 1)) < 1:
            raise LoadError(f"{name} · dim은 1 이상이어야 함", _line(pairs["dim"][1]))
        instance = Instance(
            uid=new_uid(),
            name=name,
            map=self.text_of(pairs, "map"),
            offset=self.number(pairs, "offset"),
            dim=dim,
            stride=self.number(pairs, "stride", 0),
            attrs=self.attrs(pairs),
        )
        self.anchor(instance.trivia, "", key)
        self.anchor_keys(instance.trivia, pairs)
        return instance

    def regmap(self, name: str, key: Node, node: Node) -> RegMap:
        pairs = self.pairs(node, name)
        if "instances" in pairs:
            line = _line(pairs["instances"][0])
            raise LoadError("맵 안에는 인스턴스를 둘 수 없음", line, "E-MAP-INST")
        pairs = self.pairs(node, name, _KEYS["map"])
        self.require(pairs, name, _line(key), "size")
        regmap = RegMap(
            name=name,
            size=self.number(pairs, "size"),
            registers=[],
            title=self.text_of(pairs, "title"),
            description=self.text_of(pairs, "description"),
            attrs=self.attrs(pairs),
        )
        self.anchor(regmap.trivia, "", key)
        self.anchor_keys(regmap.trivia, pairs)
        if "registers" in pairs:
            for reg_name, nodes in self.pairs(pairs["registers"][1], "registers").items():
                regmap.registers.append(self.register(reg_name, *nodes))
        return regmap

    def register(self, name: str, key: Node, node: Node) -> Register:
        pairs = self.pairs(node, name, _KEYS["register"])
        self.require(pairs, name, _line(key), "offset")
        register = Register(
            uid=new_uid(),
            name=name,
            offset=self.number(pairs, "offset"),
            fields=[],
            title=self.text_of(pairs, "title"),
            description=self.text_of(pairs, "description"),
            attrs=self.attrs(pairs),
        )
        self.anchor(register.trivia, "", key)
        self.anchor_keys(register.trivia, pairs)
        if "fields" in pairs:
            for field_name, (fkey, fnode) in self.pairs(pairs["fields"][1], "fields").items():
                is_list = isinstance(fnode, SequenceNode)
                if is_list != (field_name == RESERVED):
                    rule = "목록으로 적어야 함" if not is_list else "목록은 reserved에만 씀"
                    raise LoadError(f"{field_name} · {rule}", _line(fkey))
                if is_list:
                    self.anchor(register.trivia, "fields.reserved", fkey)
                    items = [self.field(RESERVED, item, item) for item in fnode.value]
                    register.fields.extend(items)
                else:
                    register.fields.append(self.field(field_name, fkey, fnode))
        register.sort_fields()
        return register

    def field(self, name: str, key: Node, node: Node) -> Field:
        pairs = self.pairs(node, name, _KEYS["field"])
        self.require(pairs, name, _line(key), "bits", "sw")
        bits = self.text_of(pairs, "bits")
        body = bits[1:-1] if bits.startswith("[") and bits.endswith("]") else bits
        m = re.fullmatch(r"\s*([0-9]+)\s*(?::\s*([0-9]+)\s*)?", body)
        if not m:
            raise LoadError(f"{name} · 비트 범위가 아님: {bits!r}", _line(pairs["bits"][1]))
        sw = self.text_of(pairs, "sw")
        type_ = self.text_of(pairs, "type") or FIELD_TYPES[0]
        fld = Field(
            name=name,
            msb=int(m[1]),
            lsb=int(m[2] or m[1]),
            sw=sw.upper() if sw.upper() in ACCESS else sw,
            type=type_.lower() if type_.lower() in FIELD_TYPES else type_,
            reset=self.number(pairs, "reset") if self.text_of(pairs, "reset") else None,
            title=self.text_of(pairs, "title"),
            description=self.text_of(pairs, "description"),
            attrs=self.attrs(pairs),
        )
        self.anchor(fld.trivia, "", key)
        self.anchor_keys(fld.trivia, pairs)
        return fld

    def attrs(self, pairs: Pairs) -> dict[str, Any]:
        if "attrs" not in pairs:
            return {}
        found = {}
        for name, (_, node) in self.pairs(pairs["attrs"][1], "attrs").items():
            attr = self.config.registry.get(name)
            if attr and attr.type in SIGNAL_TYPES:
                found[name] = self.scalar(node, name)
            else:
                found[name] = self.value(node)
        return found

    def value(self, node: Node) -> Any:
        if isinstance(node, MappingNode):
            return {k: self.value(v) for k, (_, v) in self.pairs(node, "attrs").items()}
        if isinstance(node, SequenceNode):
            return [self.value(item) for item in node.value]
        text, kind = node.value, str(node.tag).rsplit(":", 1)[-1]
        if kind == "null":
            return None
        if kind == "bool":
            return text.lower() == "true"
        if kind == "int":
            try:
                return IntText(numfmt.parse(text), text)
            except ValueError:
                return PlainText(text)
        return text if kind == "str" else PlainText(text)

    # ---- 주석 ----
    def attach_comments(self, root: Node, project: Project) -> None:
        lines = re.split(r"\r\n|[\n\r\x85\u2028\u2029]", self.text)  # ruamel이 줄을 세는 기준
        if lines[-1] == "":
            lines.pop()
        spans = _scalar_spans(root)
        anchored = sorted(self.anchors)
        for number, line in enumerate(lines):
            start = _comment_start(line, spans.get(number, ()))
            if start is None:
                continue
            body = line[:start]
            own_line = not body.strip()
            if not own_line and number in self.anchors:
                trivia, key = self.anchors[number]
                slot = trivia.setdefault(key, KeyTrivia())
                slot.eol, slot.column = line[start:], start
                slot.gap = start - len(body.rstrip())
                continue
            after = bisect_right(anchored, number)
            if after == len(anchored):
                project.tail.append(line if own_line else line[start:])
                continue
            trivia, key = self.anchors[anchored[after]]
            slot = trivia.setdefault(key, KeyTrivia())
            slot.before.append(line.rstrip() if own_line else line[start:])


def _scalar_spans(root: Node) -> dict[int, list[tuple[int, float]]]:
    """줄마다 값이 차지하는 칸. 그 안의 '#'과 빈 줄은 주석이 아니다."""
    spans: dict[int, list[tuple[int, float]]] = {}
    stack, seen = [root], set()
    while stack:
        node = stack.pop()
        if isinstance(node, MappingNode | SequenceNode):
            if id(node) in seen:
                continue
            seen.add(id(node))
            for child in node.value:
                stack.extend(child if isinstance(child, tuple) else (child,))
            continue
        a, b = node.start_mark, node.end_mark
        for line in range(a.line, b.line + 1):
            left = a.column if line == a.line else 0
            right = b.column if line == b.line else float("inf")
            if right > left:
                spans.setdefault(line, []).append((left, right))
    return spans


def _comment_start(line: str, spans: Iterable[tuple[int, float]]) -> int | None:
    """주석이나 빈 줄이면 시작하는 칸, 아니면 None."""
    if not line.strip():
        return None if spans else len(line)
    for m in re.finditer("#", line):
        if not any(a <= m.start() < b for a, b in spans):
            return m.start()
    return None


def loads(text: str, config: ProjectConfig | None = None) -> Project:
    """IP 파일의 텍스트를 읽는다. 열 수 없으면 LoadError."""
    return _Loader(text, config or ProjectConfig()).project()


# ==== 쓰기 ================================================================
_YAML_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "y", "n"}
_NOT_A_STRING = re.compile(
    r"""[-+]?[0-9][0-9_,:]*(\.[0-9_]*)?([eE][-+]?[0-9]+)?   # 정수, 실수, 60진수
      | [-+]?\.[0-9_]+([eE][-+]?[0-9]+)?
      | [-+]?0[xob][0-9a-fA-F_]+
      | [-+]?\.(inf|nan)
      | [0-9]{4}-[0-9]{1,2}-[0-9]{1,2}.*                     # 날짜
      | ~ | = | <<
    """,
    re.X | re.I,
)
_UNPRINTABLE = re.compile("[\x7f-\x9f\u2028\u2029\ud800-\udfff\ufeff\ufffe\uffff]")


def _quote(text: str) -> str:
    body = json.dumps(text, ensure_ascii=False)
    return _UNPRINTABLE.sub(lambda m: f"\\u{ord(m[0]):04X}", body)


def _string(text: str, flow: bool) -> str:
    """따옴표가 없어도 같은 글자로 읽히면 그대로, 아니면 큰따옴표로 쓴다."""
    plain = (
        text
        and text == text.strip()
        and text[0] not in "-?:,[]{}#&*!|>'\"%@`"
        and text[-1] != ":"
        and text.isprintable()
        and ": " not in text
        and " #" not in text
        and not (flow and re.search(r"[,\[\]{}:]", text))
        and text.lower() not in _YAML_WORDS
        and not text.startswith(("---", "..."))
        and not _NOT_A_STRING.fullmatch(text)
    )
    return text if plain else _quote(text)


def _name(name: str) -> str:
    """키로 쓰는 이름."""
    plain = re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) and name.lower() not in _YAML_WORDS
    return name if plain else _quote(name)


def _flow(items: Iterable[tuple[str, str]]) -> str:
    body = ", ".join(f"{key}: {value}" for key, value in items)
    return f"{{ {body} }}" if body else "{}"


def _value(value: Any) -> str:
    """선언된 타입이 없는 속성 값."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, IntText) and value.text:
        return value.text
    if isinstance(value, PlainText):
        return str(value)
    if isinstance(value, str):
        return _string(value, flow=True)
    if isinstance(value, dict):
        return _flow((_name(k), _value(v)) for k, v in value.items())
    if isinstance(value, list):
        return "[" + ", ".join(map(_value, value)) + "]"
    return str(value)


def _attr_items(attrs: dict[str, Any], registry: Registry) -> list[tuple[str, str]]:
    """선언된 속성은 열 순서로, 모르는 속성은 그 뒤에 이름 순서로."""
    order = {key: n for n, key in enumerate(registry.keys())}
    items = []
    for key in sorted(attrs, key=lambda k: (order.get(k, len(order)), k)):
        value, attr = attrs[key], registry.get(key)
        if attr:
            is_default = type(value) is type(attr.default) and value == attr.default
            if value is None or value == "" or is_default:
                continue
        if attr and attr.type in SIGNAL_TYPES:
            text = _quote(str(value))
        elif attr and isinstance(value, int) and not isinstance(value, bool):
            text = numfmt.format_reset(value) if attr.type == "hex" else str(int(value))
        else:
            text = _value(value)
        items.append((_name(key), text))
    return items


class _Writer:
    def __init__(self, project: Project):
        self.project = project
        self.registry = project.config.registry
        self.lines: list[str] = []

    # ---- 줄과 주석 ----
    def put(self, indent: int, text: str | None, trivia: Trivia, keys: Iterable[str]) -> None:
        """keys에 붙은 주석과 함께 한 줄을 쓴다. text가 None이면 주석만 남긴다."""
        pad, eol = " " * indent, None
        for slot in [trivia[k] for k in keys if k in trivia]:
            self.lines += slot.before
            if slot.eol and (eol or text is None):
                self.lines.append(pad + slot.eol)
            elif slot.eol:
                eol = slot
        if text is None:
            return
        line = pad + text
        if eol:
            gap = 1 if eol.gap == 1 else max(1, eol.column - len(line))
            line += " " * gap + eol.eol
        self.lines.append(line)

    def text(self, indent: int, key: str, value: str, trivia: Trivia) -> None:
        line = f"{key}: {_string(value, flow=False)}" if value else None
        self.put(indent, line, trivia, [key])

    def attrs(self, indent: int, attrs: dict[str, Any], trivia: Trivia) -> None:
        items = _attr_items(attrs, self.registry)
        keys = [k for k in trivia if k == "attrs" or k.startswith("attrs.")]
        self.put(indent, f"attrs: {_flow(items)}" if items else None, trivia, keys)

    # ---- 객체 ----
    def file(self) -> str:
        top, trivia = self.project.top, self.project.top.trivia
        self.put(0, f"ip: {_string(top.name, flow=False)}", trivia, ["ip"])
        self.put(0, f"base: {numfmt.format_offset(top.base)}", trivia, ["base"])
        width = f"addr_width: {top.addr_width}" if top.addr_width != 32 else None
        self.put(0, width, trivia, ["addr_width"])
        self.text(0, "description", top.description, trivia)
        self.put(0, "instances:" if top.instances else "instances: {}", trivia, ["instances"])
        for instance in sorted(top.instances, key=lambda i: i.offset):
            self.instance(instance)
        self.put(0, "maps:" if self.project.maps else "maps: {}", trivia, ["maps"])
        for regmap in self.project.maps.values():
            self.regmap(regmap)
        return "\n".join(self.lines + self.project.tail) + "\n"

    def instance(self, instance: Instance) -> None:
        items = [
            ("map", _string(instance.map, flow=True)),
            ("offset", numfmt.format_offset(instance.offset)),
        ]
        if instance.dim != 1:
            items.append(("dim", str(instance.dim)))
        if instance.stride:
            items.append(("stride", numfmt.format_size(instance.stride)))
        if attrs := _attr_items(instance.attrs, self.registry):
            items.append(("attrs", _flow(attrs)))
        self.put(2, f"{_name(instance.name)}: {_flow(items)}", instance.trivia, instance.trivia)

    def regmap(self, regmap: RegMap) -> None:
        trivia = regmap.trivia
        self.put(2, f"{_name(regmap.name)}:", trivia, [""])
        self.put(4, f"size: {numfmt.format_size(regmap.size)}", trivia, ["size"])
        self.text(4, "title", regmap.title, trivia)
        self.text(4, "description", regmap.description, trivia)
        line = "registers:" if regmap.registers else "registers: {}"
        self.put(4, line, trivia, ["registers"])
        for register in sorted(regmap.registers, key=lambda r: r.offset):
            self.register(register)
        self.attrs(4, regmap.attrs, trivia)

    def register(self, register: Register) -> None:
        trivia = register.trivia
        self.put(6, f"{_name(register.name)}:", trivia, [""])
        self.put(8, f"offset: {numfmt.format_offset(register.offset)}", trivia, ["offset"])
        self.text(8, "title", register.title, trivia)
        self.text(8, "description", register.description, trivia)
        self.put(8, "fields:" if register.fields else "fields: {}", trivia, ["fields"])
        fields = sorted(register.fields, key=lambda f: f.lsb)
        for fld in fields:
            if fld.name != RESERVED:
                self.field(10, f"{_name(fld.name)}:", fld)
        reserved = [f for f in fields if f.name == RESERVED]
        self.put(10, f"{RESERVED}:" if reserved else None, trivia, ["fields.reserved"])
        for fld in reserved:
            self.field(12, "-", fld)
        self.attrs(8, register.attrs, trivia)

    def field(self, indent: int, head: str, fld: Field) -> None:
        bits = f"{fld.msb}:{fld.lsb}" if fld.msb != fld.lsb else str(fld.lsb)
        block = len(fld.description) > MAX_FLOW_DESCRIPTION
        items = [("bits", f'"{bits}"')]
        if fld.type != FIELD_TYPES[0]:
            items.append(("type", _string(fld.type, not block)))
        items.append(("sw", _string(fld.sw, not block)))
        if fld.reset is not None:
            items.append(("reset", numfmt.format_reset(fld.reset)))
        if fld.title:
            items.append(("title", _string(fld.title, not block)))
        if fld.description:
            items.append(("description", _string(fld.description, not block)))
        if attrs := _attr_items(fld.attrs, self.registry):
            items.append(("attrs", _flow(attrs)))
        if not block:
            self.put(indent, f"{head} {_flow(items)}", fld.trivia, fld.trivia)
            return

        written = [key for key, _ in items]
        # 블록으로 쓸 때 자리가 없어진 키의 주석은 이름 줄에 함께 남긴다
        loose = [k for k in fld.trivia if k.split(".")[0] not in written]
        if head == "-":
            first, *items = items
            keys = [*loose, first[0]]
            self.put(indent, f"- {first[0]}: {first[1]}", fld.trivia, keys)
        else:
            self.put(indent, head, fld.trivia, loose)
        for key, value in items:
            keys = [k for k in fld.trivia if k.split(".")[0] == key]
            self.put(indent + 2, f"{key}: {value}", fld.trivia, keys)


def regmap_text(project: Project, regmap: RegMap) -> str:
    """맵의 내용만 적은 텍스트. 이름과 주석은 뺀다. 두 맵이 같은지 비교할 때 쓴다."""
    plain = copy.deepcopy(regmap)
    for obj in [plain, *plain.registers, *(f for r in plain.registers for f in r.fields)]:
        obj.trivia = {}
    writer = _Writer(project)
    writer.regmap(plain)
    return "\n".join(writer.lines[1:])


def dumps(project: Project) -> str:
    """프로젝트를 저장할 텍스트로 바꾼다. 같은 데이터면 항상 같은 텍스트다."""
    return _Writer(project).file()
