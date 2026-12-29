"""마지막 저장 이후 바뀐 줄을 맵과 레지스터별로 보여 준다(:diff). TUI 사양 9.8."""

import difflib
import re


def _places(lines: list[str]) -> list[str]:
    """줄마다 속한 곳: '최상위', 'uart_map', 'uart_map · CTRL'."""
    places, place, regmap, in_maps = [], "최상위", "", False
    for line in lines:
        if re.match(r"\S", line):
            in_maps, place = line.startswith("maps:"), "최상위"
        elif in_maps and (m := re.match(r'( {2}| {6})("?)([^\s"#][^":]*)\2:', line)):
            if len(m[1]) == 2:
                regmap = place = m[3]
            else:
                place = f"{regmap} · {m[3]}"
        places.append(place)
    return places


def diff_lines(old: str, new: str) -> list[str]:
    a, b = old.splitlines(), new.splitlines()
    from_, to = _places(a), _places(b)
    found, shown = [], None

    def add(mark: str, line: str, place: str) -> None:
        nonlocal shown
        if place != shown:
            found.append(place)
            shown = place
        found.append(f"{mark} {line.strip()}")

    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in _opcodes(matcher, a, b):
        if tag != "equal":
            for n in range(i1, i2):
                add("-", a[n], from_[n])
            for n in range(j1, j2):
                add("+", b[n], to[n])
    return found


def _opcodes(matcher: difflib.SequenceMatcher, a: list[str], b: list[str]):
    """앞뒤의 같은 줄을 먼저 떼어 내 큰 파일에서도 빠르게 비교한다."""
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    matcher.set_seqs(a[start : len(a) - end], b[start : len(b) - end])
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        yield tag, i1 + start, i2 + start, j1 + start, j2 + start
