"""IP 파일(*.reg.yaml) 읽기와 쓰기. TUI 사양 6.3, 6.4.

ruamel.yaml로 노드(값과 줄·칸 위치)까지만 읽고, 텍스트는 이 모듈이 직접 쓴다.
같은 데이터를 항상 같은 텍스트로 저장하고, 주석을 위치가 아니라 객체에 붙여
행을 옮기거나 지워도 다른 객체의 주석이 따라 움직이지 않게 하려는 것이다.

값 하나를 읽을 수 없다고 파일을 거부하지 않는다. 적힌 글자를 객체의 bad와 extra에
두고 열어 화면에서 고치게 하며, 저장할 때 그대로 다시 쓴다. 오류로 알리는 일은 validate가 한다.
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
    Repair,
    Top,
    Trivia,
    fitting_size,
    free_name,
    new_uid,
)

RESERVED = "reserved"
UNTITLED = "untitled"  # 저장하기 전의 IP 이름
MAX_FLOW_DESCRIPTION = 60

KEYS = {
    "top": ("ip", "base", "addr_width", "description", "instances", "maps"),
    "instance": ("map", "offset", "dim", "stride", "attrs"),
    "map": ("size", "title", "description", "registers", "attrs"),
    "register": ("offset", "title", "description", "fields", "attrs"),
    "field": ("bits", "type", "sw", "reset", "title", "description", "attrs"),
}


class LoadError(Exception):
    """파일을 열 수 없는 이유. 표로 옮길 수 없는 구조일 때만 쓴다."""

    def __init__(self, message: str, line: int | None = None):
        self.message, self.line = message, line
        super().__init__(f"{message} ({line}줄)" if line else message)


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
Rest = list[tuple[Node, Node]]  # 쓸 수 없거나 겹쳐서 Pairs에 넣지 않은 것
_DECIMAL = re.compile(r"[+-]?[0-9_]+")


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


def _node_text(node: Node) -> str:
    """노드를 한 줄로 다시 적은 YAML."""
    if isinstance(node, MappingNode):
        return _flow((_name(_scalar(k)), _node_text(v)) for k, v in node.value)
    if isinstance(node, SequenceNode):
        return "[" + ", ".join(map(_node_text, node.value)) + "]"
    if _is_null(node):
        return "null"
    return _string(node.value, flow=True) if str(node.tag).endswith(":str") else node.value


def _scalar(node: Node) -> str:
    """값 하나의 글자. 목록이나 묶음이 적혀 있으면 그 모양 그대로의 글자."""
    if not isinstance(node, ScalarNode):
        return _node_text(node)
    return "" if _is_null(node) else node.value


def read_number(text: str, from_table: bool) -> int | None:
    """0 이상의 숫자. 읽을 수 없으면 None.

    표에 0x 없이 적힌 `10`은 10인지 0x10인지 알 수 없어 읽지 않는다. 파일에는 따옴표로
    적어 두므로, 따옴표로 적은 10진수도 표에서 온 것으로 본다.
    """
    if from_table and _DECIMAL.fullmatch(text):
        return None
    try:
        value = numfmt.parse(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def bits_of(text: str) -> tuple[int, int] | None:
    """`[7:0]`, `7:0`, `3` → 적힌 순서의 (msb, lsb). 비트 범위가 아니면 None."""
    body = text[1:-1] if text.startswith("[") and text.endswith("]") else text
    m = re.fullmatch(r"\s*([0-9]+)\s*(?::\s*([0-9]+)\s*)?", body)
    return (int(m[1]), int(m[2] or m[1])) if m else None


def place_after(siblings: Iterable[Field], name: str) -> tuple[int, int]:
    """비트를 모르는 필드의 임시 (msb, lsb). 폭이 0이고 파일에서 바로 앞 필드 뒤에 놓인다."""
    same = [f.lsb for f in siblings if (f.name == RESERVED) == (name == RESERVED)]
    lsb = same[-1] if same else 0
    return lsb - 1, lsb


class _Loader:
    def __init__(self, text: str, config: ProjectConfig, name: str):
        self.text = text
        self.config = config
        self.fallback_name = name
        self.anchors: dict[int, tuple[Trivia, str]] = {}  # 줄 → 그 줄의 주석이 붙을 자리

    # ---- 공통 ----
    def children(self, node: Node, what: str) -> list[tuple[str, Node, Node]]:
        """(이름, 키 노드, 값 노드). 겹친 이름도 모두 돌려준다."""
        if _is_null(node):
            return []
        if not isinstance(node, MappingNode):
            raise LoadError(f"{what} · 이름: 값 형태여야 함", _line(node))
        for key, _ in node.value:
            if not isinstance(key, ScalarNode):
                raise LoadError(f"{what} · 이름은 글자여야 함", _line(key))
        return [(key.value, key, value) for key, value in node.value]

    def pairs(self, node: Node, what: str, allowed: Iterable[str]) -> tuple[Pairs, Rest]:
        found: Pairs = {}
        rest: Rest = []
        for name, key, value in self.children(node, what):
            if name in found and _is_null(found[name][1]):
                found[name] = (key, value)  # 값이 없는 키는 적지 않은 것과 같다
            elif name in found and _is_null(value):
                continue
            elif name in found or name not in allowed:
                rest.append((key, value))
            else:
                found[name] = (key, value)
        return found, rest

    def anchor(self, trivia: Trivia, key: str, node: Node) -> None:
        self.anchors.setdefault(node.start_mark.line, (trivia, key))

    def finish(self, obj: Any, pairs: Pairs, rest: Rest) -> None:
        """쓸 수 없는 키를 객체에 남기고, 키마다 주석이 붙을 자리를 정한다."""
        for name, (key, value) in pairs.items():
            self.anchor(obj.trivia, name, key)
            if name == "attrs":
                self.anchor_nested(obj.trivia, name, value)
        for key, value in rest:
            obj.extra.append((key.value, _node_text(value)))
            self.anchor(obj.trivia, f"+{key.value}", key)

    def anchor_nested(self, trivia: Trivia, path: str, node: Node) -> None:
        children = node.value if isinstance(node, MappingNode | SequenceNode) else ()
        for n, child in enumerate(children):
            key, value = child if isinstance(child, tuple) else (child, child)
            self.anchor(trivia, f"{path}.{n}", key)
            self.anchor_nested(trivia, f"{path}.{n}", value)

    def text_of(self, pairs: Pairs, key: str) -> str:
        return _scalar(pairs[key][1]) if key in pairs else ""

    def number(
        self,
        pairs: Pairs,
        key: str,
        column: str,
        bad: dict[str, str],
        missing: int | None,
        default: int | None = None,
        least: int = 0,
    ) -> int | None:
        """숫자 하나. 읽을 수 없으면 글자를 bad에 두고 임시값 missing을 돌려준다."""
        text = self.text_of(pairs, key)
        if not text and default is not None:
            return default
        quoted = key in pairs and getattr(pairs[key][1], "style", None) in ("'", '"')
        value = read_number(text, from_table=quoted)
        if value is not None and value >= least:
            return value
        bad[column] = text
        return missing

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

        pairs, rest = self.pairs(root, "파일 맨 위", KEYS["top"])
        bad: dict[str, str] = {}
        width: dict[str, str] = {}
        top = Top(
            name=self.text_of(pairs, "ip") or self.fallback_name,
            base=self.number(pairs, "base", "OFF", bad, 0),
            instances=[],
            addr_width=self.number(pairs, "addr_width", "addr_width", width, 32, 32),
            description=self.text_of(pairs, "description"),
            bad=bad,
        )
        if width:  # 화면에 없는 값이라 쓸 수 없는 키로 남긴다
            rest.insert(0, pairs.pop("addr_width"))
        self.finish(top, pairs, rest)
        repairs = []
        if not self.text_of(pairs, "ip"):
            message = f"IP 이름 없음 · {top.name}(으)로 엶"
            repairs.append(Repair("E-BAD-VALUE", top, top.name, message))
        if "instances" in pairs:
            for name, key, value in self.children(pairs["instances"][1], "instances"):
                before = top.instances[-1].offset if top.instances else 0
                top.instances.append(self.instance(name, key, value, before))
        maps: dict[str, RegMap] = {}
        if "maps" in pairs:
            found = self.children(pairs["maps"][1], "maps")
            names = {name for name, *_ in found}
            for name, key, value in found:
                # 맵은 이름으로 찾으므로 같은 이름을 둘 수 없다
                new = free_name(names | maps.keys(), name) if name in maps else name
                maps[new] = self.regmap(new, key, value)
                if new != name:
                    message = f"맵 이름 중복 {name} · {new}(으)로 엶"
                    repairs.append(Repair("E-DUP-NAME", maps[new], new, message))
        project = Project(None, top.name, top, maps, self.config, repairs=repairs)
        self.attach_comments(root, project)
        return project

    def instance(self, name: str, key: Node, node: Node, before: int) -> Instance:
        pairs, rest = self.pairs(node, name, KEYS["instance"])
        bad: dict[str, str] = {}
        instance = Instance(
            uid=new_uid(),
            name=name,
            map=self.text_of(pairs, "map"),
            offset=self.number(pairs, "offset", "OFF", bad, before),
            dim=self.number(pairs, "dim", "DIM", bad, 1, 1, least=1),
            stride=self.number(pairs, "stride", "STRIDE", bad, 0, 0),
            attrs=self.attrs(pairs, rest),
            bad=bad,
        )
        self.anchor(instance.trivia, "", key)
        self.finish(instance, pairs, rest)
        return instance

    def regmap(self, name: str, key: Node, node: Node) -> RegMap:
        pairs, rest = self.pairs(node, name, KEYS["map"])
        bad: dict[str, str] = {}
        regmap = RegMap(
            name=name,
            size=self.number(pairs, "size", "SIZE", bad, 0, least=0),
            registers=[],
            title=self.text_of(pairs, "title"),
            description=self.text_of(pairs, "description"),
            attrs=self.attrs(pairs, rest),
            bad=bad,
        )
        self.anchor(regmap.trivia, "", key)
        self.finish(regmap, pairs, rest)
        if "registers" in pairs:
            before = 0
            for reg_name, reg_key, value in self.children(pairs["registers"][1], "registers"):
                register = self.register(reg_name, reg_key, value, before)
                regmap.registers.append(register)
                before = register.offset
        if bad:
            regmap.size = fitting_size(regmap.registers)
        return regmap

    def register(self, name: str, key: Node, node: Node, before: int) -> Register:
        """before는 앞 레지스터의 오프셋. 오프셋을 모르면 그 바로 뒤에 보이게 한다."""
        pairs, rest = self.pairs(node, name, KEYS["register"])
        bad: dict[str, str] = {}
        register = Register(
            uid=new_uid(),
            name=name,
            offset=self.number(pairs, "offset", "OFF", bad, before),
            fields=[],
            title=self.text_of(pairs, "title"),
            description=self.text_of(pairs, "description"),
            attrs=self.attrs(pairs, rest),
            bad=bad,
        )
        self.anchor(register.trivia, "", key)
        self.finish(register, pairs, rest)
        if "fields" in pairs:
            for field_name, fkey, fnode in self.children(pairs["fields"][1], "fields"):
                if field_name == RESERVED:
                    self.anchor(register.trivia, "fields.reserved", fkey)
                if isinstance(fnode, SequenceNode):
                    for item in fnode.value:
                        register.fields.append(self.field(field_name, item, item, register.fields))
                else:
                    register.fields.append(self.field(field_name, fkey, fnode, register.fields))
        register.sort_fields()
        return register

    def field(self, name: str, key: Node, node: Node, before: list[Field]) -> Field:
        pairs, rest = self.pairs(node, name, KEYS["field"])
        bad: dict[str, str] = {}
        if (bits := bits_of(self.text_of(pairs, "bits"))) is None:
            bad["BITS"] = self.text_of(pairs, "bits")
            bits = place_after(before, name)
        sw = self.text_of(pairs, "sw")
        type_ = self.text_of(pairs, "type") or FIELD_TYPES[0]
        has_reset = self.text_of(pairs, "reset")
        fld = Field(
            name=name,
            msb=bits[0],
            lsb=bits[1],
            sw=sw.upper() if sw.upper() in ACCESS else sw,
            type=type_.lower() if type_.lower() in FIELD_TYPES else type_,
            reset=self.number(pairs, "reset", "RESET", bad, None) if has_reset else None,
            title=self.text_of(pairs, "title"),
            description=self.text_of(pairs, "description"),
            attrs=self.attrs(pairs, rest),
            bad=bad,
        )
        self.anchor(fld.trivia, "", key)
        self.finish(fld, pairs, rest)
        return fld

    def attrs(self, pairs: Pairs, rest: Rest) -> dict[str, Any]:
        """묶음이 아니거나 이름이 겹친 attrs는 rest로 넘긴다."""
        if "attrs" not in pairs:
            return {}
        key, node = pairs["attrs"]
        if not isinstance(node, MappingNode) and not _is_null(node):
            rest.append(pairs.pop("attrs"))
            return {}
        found: dict[str, Any] = {}
        for name, name_key, value in self.children(node, "attrs"):
            attr = self.config.registry.get(name)
            if name in found:
                again = MappingNode(
                    node.tag, [(name_key, value)], name_key.start_mark, value.end_mark
                )
                rest.append((key, again))
            elif attr and attr.type in SIGNAL_TYPES:
                found[name] = _scalar(value)
            else:
                found[name] = self.value(value)
        return found

    def value(self, node: Node) -> Any:
        if isinstance(node, MappingNode):
            found: dict[str, Any] = {}
            for name, key, value in self.children(node, "attrs"):
                if name in found:
                    raise LoadError(f"attrs · 이름 중복 {name}", _line(key))
                found[name] = self.value(value)
            return found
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


def loads(text: str, config: ProjectConfig | None = None, name: str = UNTITLED) -> Project:
    """IP 파일의 텍스트를 읽는다. 열 수 없으면 LoadError. name은 파일에 이름이 없을 때 쓴다."""
    return _Loader(text, config or ProjectConfig(), name).project()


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


def quote_value(text: str) -> str:
    """extra에 넣을 글자 하나."""
    return _string(text, flow=True)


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


def _item(obj: Any, column: str, key: str, text: str) -> list[tuple[str, str]]:
    """(키, 값) 하나. 틀린 값이면 적힌 글자 그대로, 빠진 값이면 쓰지 않는다."""
    if column in obj.bad:
        text = _string(obj.bad[column], flow=True) if obj.bad[column] else ""
    return [(key, text)] if text else []


def _extras(obj: Any) -> list[tuple[str, str]]:
    return [(_name(key), text) for key, text in obj.extra]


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

    def value(self, indent: int, obj: Any, column: str, key: str, text: str) -> None:
        items = _item(obj, column, key, text)
        self.put(indent, f"{key}: {items[0][1]}" if items else None, obj.trivia, [key])

    def extras(self, indent: int, obj: Any) -> None:
        """쓸 수 없는 키를 적힌 대로 쓴다. 지운 키의 주석은 남긴다."""
        left = [k for k in obj.trivia if k.startswith("+")]
        for key, text in obj.extra:
            mine = [k for k in left if k == f"+{key}"]
            left = [k for k in left if k not in mine]
            self.put(indent, f"{_name(key)}: {text}", obj.trivia, mine)
        self.put(indent, None, obj.trivia, left)

    def attrs(self, indent: int, attrs: dict[str, Any], trivia: Trivia) -> None:
        items = _attr_items(attrs, self.registry)
        keys = [k for k in trivia if k == "attrs" or k.startswith("attrs.")]
        self.put(indent, f"attrs: {_flow(items)}" if items else None, trivia, keys)

    # ---- 객체 ----
    def file(self) -> str:
        top, trivia = self.project.top, self.project.top.trivia
        self.put(0, f"ip: {_string(top.name, flow=False)}", trivia, ["ip"])
        self.value(0, top, "OFF", "base", numfmt.format_offset(top.base))
        width = f"addr_width: {top.addr_width}" if top.addr_width != 32 else None
        self.put(0, width, trivia, ["addr_width"])
        self.text(0, "description", top.description, trivia)
        self.put(0, "instances:" if top.instances else "instances: {}", trivia, ["instances"])
        for instance in sorted(top.instances, key=lambda i: i.offset):
            self.instance(instance)
        self.put(0, "maps:" if self.project.maps else "maps: {}", trivia, ["maps"])
        for regmap in self.project.maps.values():
            self.regmap(regmap)
        self.extras(0, top)
        return "\n".join(self.lines + self.project.tail) + "\n"

    def instance(self, instance: Instance) -> None:
        items = [
            ("map", _string(instance.map, flow=True)),
            *_item(instance, "OFF", "offset", numfmt.format_offset(instance.offset)),
        ]
        if instance.dim != 1 or "DIM" in instance.bad:
            items += _item(instance, "DIM", "dim", str(instance.dim))
        if instance.stride or "STRIDE" in instance.bad:
            items += _item(instance, "STRIDE", "stride", numfmt.format_size(instance.stride))
        if attrs := _attr_items(instance.attrs, self.registry):
            items.append(("attrs", _flow(attrs)))
        items += _extras(instance)
        self.put(2, f"{_name(instance.name)}: {_flow(items)}", instance.trivia, instance.trivia)

    def regmap(self, regmap: RegMap) -> None:
        trivia = regmap.trivia
        self.put(2, f"{_name(regmap.name)}:", trivia, [""])
        self.value(4, regmap, "SIZE", "size", numfmt.format_size(regmap.size))
        self.text(4, "title", regmap.title, trivia)
        self.text(4, "description", regmap.description, trivia)
        line = "registers:" if regmap.registers else "registers: {}"
        self.put(4, line, trivia, ["registers"])
        for register in sorted(regmap.registers, key=lambda r: r.offset):
            self.register(register)
        self.attrs(4, regmap.attrs, trivia)
        self.extras(4, regmap)

    def register(self, register: Register) -> None:
        trivia = register.trivia
        self.put(6, f"{_name(register.name)}:", trivia, [""])
        self.value(8, register, "OFF", "offset", numfmt.format_offset(register.offset))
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
        self.extras(8, register)

    def field(self, indent: int, head: str, fld: Field) -> None:
        bits = f"{fld.msb}:{fld.lsb}" if fld.msb != fld.lsb else str(fld.lsb)
        block = len(fld.description) > MAX_FLOW_DESCRIPTION
        bits = fld.bad.get("BITS", bits)
        items = [("bits", _quote(bits))] if bits else []
        if fld.type != FIELD_TYPES[0]:
            items.append(("type", _string(fld.type, not block)))
        if fld.sw:
            items.append(("sw", _string(fld.sw, not block)))
        if fld.reset is not None or "RESET" in fld.bad:
            items += _item(fld, "RESET", "reset", numfmt.format_reset(fld.reset or 0))
        if fld.title:
            items.append(("title", _string(fld.title, not block)))
        if fld.description:
            items.append(("description", _string(fld.description, not block)))
        if attrs := _attr_items(fld.attrs, self.registry):
            items.append(("attrs", _flow(attrs)))
        items += _extras(fld)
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
        for n, (key, value) in enumerate(items):
            keys = [k for k in fld.trivia if k.split(".")[0] == key]
            if key in dict(items[:n]):  # 겹친 키. 주석은 앞의 것에 이미 썼다
                keys = []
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
