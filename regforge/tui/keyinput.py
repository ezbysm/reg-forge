"""키 이벤트를 키 표의 글자로 바꾼다. TUI 사양 12.7."""

_BASE = dict(
    zip(
        "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ",
        "qwertyuiopasdfghjklzxcvbnm",
        strict=True,
    )
)
_SHIFT = dict(zip("ㅃㅉㄸㄲㅆㅒㅖ", "QWERTOP", strict=True))
_PAIRS = {
    "ㅘ": "ㅗㅏ", "ㅙ": "ㅗㅐ", "ㅚ": "ㅗㅣ", "ㅝ": "ㅜㅓ", "ㅞ": "ㅜㅔ", "ㅟ": "ㅜㅣ",
    "ㅢ": "ㅡㅣ", "ㄳ": "ㄱㅅ", "ㄵ": "ㄴㅈ", "ㄶ": "ㄴㅎ", "ㄺ": "ㄹㄱ", "ㄻ": "ㄹㅁ", 
    "ㄼ": "ㄹㅂ", "ㄽ": "ㄹㅅ", "ㄾ": "ㄹㅌ", "ㄿ": "ㄹㅍ", "ㅀ": "ㄹㅎ", "ㅄ": "ㅂㅅ",
}  # fmt: skip
_FIRST = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_MIDDLE = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_LAST = ["", *"ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"]

_NAMED = {
    "up": "<up>", "down": "<down>", "left": "<left>", "right": "<right>", "home": "<home>",
    "end": "<end>", "pageup": "<pgup>", "pagedown": "<pgdn>", "enter": "<enter>",
    "escape": "<esc>", "tab": "<tab>", "space": "<space>",
}  # fmt: skip


def _jamo(char: str) -> str:
    """'캐' → 'ㅋㅐ'. 조합된 글자를 자판에서 누른 순서로 푼다."""
    code = ord(char) - 0xAC00
    if 0 <= code < 11172:
        parts = _FIRST[code // 588] + _MIDDLE[code % 588 // 28] + _LAST[code % 28]
    else:
        parts = char
    return "".join(_PAIRS.get(c, c) for c in parts)


def to_latin(text: str) -> str:
    """한글 자판 상태에서 들어온 글자를 같은 자리의 영문 키로 바꾼다."""
    return "".join(_SHIFT.get(j) or _BASE.get(j, j) for c in text for j in _jamo(c))


def translate(key: str, character: str | None) -> list[str]:
    """Textual 키 하나 → 키 표의 글자들. 모르는 키는 빈 목록."""
    if key.startswith("ctrl+"):
        return [f"<c-{to_latin(key[5:])}>"]
    if key in _NAMED:
        return [_NAMED[key]]
    if character and character.isprintable():
        text = to_latin(character)
        # Shift를 따로 알려 주는 단말에서는 한글 글자도 대문자 키로 읽는다
        return list(text.upper() if key.startswith("shift+") else text)
    return []
