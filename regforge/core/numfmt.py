"""숫자 입력 문법(TUI 사양 6.5)과 저장 형식(6.4)."""

import re

_SUFFIX = {"": 1, "K": 1 << 10, "M": 1 << 20}


def parse(text: str) -> int:
    """`0x1C`, `0x4001_001C`, `28`, `4K`, `+0x40`, `-4`를 정수로 바꾼다."""
    body = text.strip().replace("_", "")
    if m := re.fullmatch(r"([+-]?)0[xX]([0-9a-fA-F]+)", body):
        value = int(m[2], 16)
    elif m := re.fullmatch(r"([+-]?)([0-9]+)([KkMm]?)", body):
        value = int(m[2]) * _SUFFIX[m[3].upper()]
    else:
        raise ValueError(f"숫자가 아님: {text!r}")
    return -value if m[1] == "-" else value


def _hex(value: int, min_digits: int) -> str:
    digits = f"{value:0{min_digits}X}"
    if len(digits) <= 4:
        return "0x" + digits
    digits = digits.zfill(max(8, (len(digits) + 3) // 4 * 4))
    return "0x" + "_".join(digits[i : i + 4] for i in range(0, len(digits), 4))


def format_offset(value: int) -> str:
    """오프셋과 주소: `0x01C`, `0x4001_0000`."""
    return _hex(value, 3)


def format_size(value: int) -> str:
    """크기와 간격: `0x40`, `0x1000`, `0x0001_0000`."""
    return _hex(value, 1)


def format_reset(value: int) -> str:
    return f"0x{value:X}"


def format_word(value: int) -> str:
    """32비트 값을 모두 적는다: `0x4001_001C`."""
    return _hex(value, 8)


def format_short_size(value: int) -> str:
    """화면에 보이는 크기: `4K`, `64K`, `0x40`."""
    for unit, shift in (("G", 30), ("M", 20), ("K", 10)):
        if value and value % (1 << shift) == 0:
            return f"{value >> shift}{unit}"
    return format_size(value)
