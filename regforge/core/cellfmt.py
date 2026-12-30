"""레지스터 맵 포맷의 셀 값 파서.

문법의 기준은 spreadsheet-column-reference.md 3장이고, 그 문서 6장의 참조 파서와
같은 결과를 내야 한다(tests/core/test_cellfmt.py가 비교한다).
"""

import re
from collections.abc import Callable
from typing import Any

Bits = tuple[int, int]

# ---- 숫자 ----------------------------------------------------------------
_VERILOG = {"b": (2, "01"), "o": (8, "0-7"), "d": (10, "0-9"), "h": (16, "0-9a-f")}


def integer(s: str) -> int:
    t = s.lower()
    if re.fullmatch(r"[0-9]+", t):
        return int(t)
    if re.fullmatch(r"0x[0-9a-f]+", t):
        return int(t, 16)
    if re.fullmatch(r"0b[01]+", t):
        return int(t, 2)
    if m := re.fullmatch(r"([0-9]+)'([bodh])([0-9a-f]+)", t):
        width, (base, digits) = int(m[1]), _VERILOG[m[2]]
        if re.fullmatch(f"[{digits}]+", m[3]) and int(m[3], base) < 2**width:
            return int(m[3], base)
    raise ValueError(f"Integer가 아님: {s!r}")


def hexadecimal(s: str) -> int:
    if not re.fullmatch(r"0[xX][0-9a-fA-F]+", s):
        raise ValueError(f"0x 16진수가 아님: {s!r}")
    return int(s, 16)


def bin_or_hex(s: str) -> int:
    if re.fullmatch(r"0[bB][01]+", s):
        return int(s, 2)
    return hexadecimal(s)


# ---- 위치 ----------------------------------------------------------------
def position(s: str) -> Bits:
    """`[7:0]`, `7:0`, `[0]` → (msb, lsb)."""
    body = s[1:-1] if s.startswith("[") and s.endswith("]") else s
    m = re.fullmatch(r"\s*([0-9]+)\s*(?::\s*([0-9]+)\s*)?", body)
    if not m:
        raise ValueError(f"Position이 아님: {s!r}")
    msb, lsb = int(m[1]), int(m[2] if m[2] is not None else m[1])
    if msb < lsb:
        raise ValueError(f"msb가 lsb보다 작음: {s!r}")
    return msb, lsb


# ---- 단어 ----------------------------------------------------------------
def _enum(*words: str) -> Callable[[str], str]:
    def parse(s: str) -> str:
        if s.lower() not in words:
            raise ValueError(f"{words} 중 하나가 아님: {s!r}")
        return s.lower()

    return parse


def boolean(s: str) -> bool:
    return _enum("true", "false")(s) == "true"


def volatile(s: str) -> bool | str:
    word = _enum("0", "1", "true", "false", "calculate")(s)
    return {"0": False, "1": True, "true": True, "false": False}.get(word, word)


def identifier(s: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s):
        raise ValueError(f"Identifier가 아님: {s!r}")
    return s


def object_identifier(s: str) -> tuple[str, tuple[int, ...], Bits | None]:
    """`test[3][4:0]` → ("test", (3,), (4, 0)). 마지막 대괄호가 비트 구간이다."""
    m = re.fullmatch(r"([^\[\]]+)((?:\[[^\[\]]*\])*)", s)
    if not m:
        raise ValueError(f"Identifier가 아님: {s!r}")
    *indices, bits = re.findall(r"\[[^\[\]]*\]", m[2]) or [None]
    if not all(re.fullmatch(r"\[[0-9]+\]", i) for i in indices):
        raise ValueError(f"배열 번호는 숫자 하나여야 함: {s!r}")
    return identifier(m[1]), tuple(int(i[1:-1]) for i in indices), bits and position(bits)


# ---- 접근 권한 -----------------------------------------------------------
def _acc(read, read_effect, write, write_function, once=False) -> dict[str, Any]:
    return {
        "read": read,
        "read_effect": read_effect,
        "write": write,
        "write_function": write_function,
        "write_once": once,
    }


ACCESS: dict[str, dict[str, Any]] = {
    "RO": _acc(True, None, False, None),
    "RW": _acc(True, None, True, "normal"),
    "RC": _acc(True, "clear", False, None),
    "RS": _acc(True, "set", False, None),
    "WRC": _acc(True, "clear", True, "normal"),
    "WRS": _acc(True, "set", True, "normal"),
    "WC": _acc(True, None, True, "clear"),
    "WS": _acc(True, None, True, "set"),
    "WSRC": _acc(True, "clear", True, "set"),
    "WCRS": _acc(True, "set", True, "clear"),
    "W1C": _acc(True, None, True, "one_clear"),
    "W1S": _acc(True, None, True, "one_set"),
    "W1T": _acc(True, None, True, "one_toggle"),
    "W0C": _acc(True, None, True, "zero_clear"),
    "W0S": _acc(True, None, True, "zero_set"),
    "W0T": _acc(True, None, True, "zero_toggle"),
    "W1SRC": _acc(True, "clear", True, "one_set"),
    "W1CRS": _acc(True, "set", True, "one_clear"),
    "W0SRC": _acc(True, "clear", True, "zero_set"),
    "W0CRS": _acc(True, "set", True, "zero_clear"),
    "WO": _acc(False, None, True, "normal"),
    "WOC": _acc(False, None, True, "clear"),
    "WOS": _acc(False, None, True, "set"),
    "W1": _acc(True, None, True, "normal", True),
    "WO1": _acc(False, None, True, "normal", True),
}


def access(s: str) -> dict[str, Any]:
    if s.upper() not in ACCESS:
        raise ValueError(f"Access 값이 아님: {s!r}")
    return ACCESS[s.upper()]


# ---- Port 계열 -----------------------------------------------------------
_PORT = {("port", None)}
_LOW = {("port", "activelow")}
_REF = {("field", None), ("field", "activelow")}
_NUM = {("number", None)}


def _port_name(s: str) -> tuple[str, tuple[tuple[int, ...], Bits] | None]:
    """`x[0][7:0]` → ("x", ((0,), (7, 0))). 대괄호가 없으면 자리는 None."""
    name, numbers, bits = object_identifier(s)
    return name, bits and (numbers, bits)


def _connection(allowed: set, ranged: bool = True) -> Callable[[str], tuple]:
    """(종류, 수식어, 인자, 포트의 자리 또는 None)을 돌려주는 파서를 만든다.

    포트의 자리는 `(배열 번호들, 비트 구간)`이다. 마지막 대괄호를 비트 구간으로 읽는다.
    """

    def parse(s: str) -> tuple:
        m = re.fullmatch(r"([a-z]+)(?:\s+([a-z]+))?\s*:\s*(.*)", s, re.I)
        key = (m[1].lower(), m[2].lower() if m[2] else None) if m else None
        if key not in allowed:
            raise ValueError(f"허용되지 않는 연결: {s!r}")
        kind, modifier = key
        arg: Any = m[3].strip()
        place = None
        if kind == "port" and ranged and arg:
            arg, place = _port_name(arg)
        elif kind == "port":
            arg = identifier(arg) if arg else None
        elif kind == "number":
            arg = integer(arg)
        else:  # 레지스터.필드, 나눠 적은 필드 전체는 이름만
            arg = tuple(identifier(part) for part in arg.split("."))
            if len(arg) > 2:
                raise ValueError(f"reg.field 꼴이 아님: {s!r}")
        return kind, modifier, arg, place

    return parse


port = _connection(_PORT)
clock = _connection(_PORT, ranged=False)
net = _connection(_PORT | _REF | _NUM)
net_with_active = _connection(_PORT | _LOW | _REF | _NUM)
_field_ref = _connection({("field", None)})


# ---- 사용자 속성 ---------------------------------------------------------
def mux_selection(s: str) -> tuple[tuple[str, tuple[int, ...], Bits], ...]:
    """`port: a[1:0], port: b[0][2:0]` → (("a", (), (1, 0)), ("b", (0,), (2, 0)))."""
    signals = []
    for part in s.split(","):
        m = re.fullmatch(
            r"port\s*:\s*([^\[\]\s]+)((?:\[[0-9]+\])*)(\[\s*[0-9]+\s*:\s*[0-9]+\s*\])",
            part.strip(), re.I,
        )  # fmt: skip
        if not m:
            raise ValueError(f"신호마다 port: 이름[msb:lsb] 꼴이어야 함: {s!r}")
        numbers = tuple(int(i) for i in re.findall(r"[0-9]+", m[2]))
        signals.append((identifier(m[1]), numbers, position(m[3])))
    return tuple(signals)


def override_value(s: str) -> tuple:
    """(종류, 이름 또는 경로, 포트의 자리 또는 None)."""
    if m := re.fullmatch(r"port\s*:\s*(\S.*)", s, re.I):
        return "port", *_port_name(m[1])
    kind, _, path, _ = _field_ref(s)
    return kind, path, None


def override_enable(s: str) -> tuple:
    signal = override_value(s)
    if signal[2] and signal[2][1][0] != signal[2][1][1]:
        raise ValueError(f"1비트가 아님: {s!r}")
    return signal


# ---- 열 → 파서 -----------------------------------------------------------
FIELD_TYPES = ("configuration", "status", "constant")
object_type = _enum("addressmap", "register", *FIELD_TYPES)

COLUMNS: dict[str, Callable[[str], Any]] = {
    "Identifier": object_identifier,
    "Type": object_type,
    "Offset": hexadecimal,
    "Position": position,
    "Access": access,
    "Hardware Volatile": volatile,
    "Reset Value": bin_or_hex,
    "Return To Zero": boolean,
    "Input Value": net,
    "Output Port": port,
    "Load Enable": net_with_active,
    "Clock Domain": clock,
    "Title": str,
    "Description": str,
    "Mux Selection": mux_selection,
    "Override Enable": override_enable,
    "Override Value": override_value,
}
_LABELS = {label.lower(): label for label in COLUMNS}
_BLANK = {"Return To Zero": False}  # 빈 셀에 값이 정의된 열. 나머지는 None(미지정)


def parse_cell(label: str, value: Any, row_type: str | None = None) -> Any:
    """시트의 셀 하나를 해석한다. 문법에 맞지 않으면 ValueError."""
    label = _LABELS.get(label.strip().lower(), label)
    text = "" if value is None else str(value).strip()
    if not text:
        if label == "Type":
            raise ValueError("Type은 비울 수 없음")
        return _BLANK.get(label)
    if label == "Identifier" and row_type and "[" in text:
        if object_type(row_type) not in FIELD_TYPES:
            raise ValueError(f"대괄호는 field에만 붙일 수 있음: {text!r}")
    return COLUMNS.get(label, str)(text)  # 모르는 라벨은 문자열로 보존
