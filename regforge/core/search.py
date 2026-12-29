"""찾기와 찾아 바꾸기. TUI 사양 7.16, 7.17, 12.6."""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import cells
from .attrs import Registry
from .model import Project
from .ops import OpResult, edit_cells, fail
from .tree import Row

if TYPE_CHECKING:
    from .session import Session


class CommandError(ValueError):
    """명령을 해석할 수 없는 이유."""


class Pattern:
    """찾을 말. 대문자가 없으면 대소문자를 무시하고, 정규식이 아니면 글자 그대로 찾는다."""

    def __init__(self, text: str, ignore_case: bool = False):
        self.text = text
        flags = re.I if ignore_case or text == text.lower() else 0
        try:
            self.regex = re.compile(text, flags)
        except re.error:
            self.regex = re.compile(re.escape(text), flags)
        self.search = self.regex.search

    @classmethod
    def exact(cls, text: str) -> "Pattern":
        """칸 전체가 text와 똑같은 것만 찾는다(`*` 키)."""
        self = cls(text)
        self.regex = re.compile(re.escape(text))
        self.search = self.regex.fullmatch
        return self


def search_text(context: cells.Context, row: Row, key: str) -> str:
    """찾기 대상 글자. NAME은 이름만 본다."""
    if key == "NAME":
        obj = row.field or row.reg or row.inst or context.project.top
        return obj.name
    return cells.cell(context, row, key).text


@dataclass
class Match:
    key: str
    col: str
    number: int  # 일치하는 행 중 몇 번째인지
    total: int
    wrapped: bool


def find(session: "Session", pattern: Pattern, cols: list[str], step: int) -> Match | None:
    """접힌 행까지 포함해 다음(step=1)이나 이전(-1) 일치 행을 찾는다."""
    placed = [c for c in cols if c == "ADDR"]
    others = [c for c in cols if c != "ADDR"]
    cache: dict[int, str | None] = {}

    def first_col(row: Row) -> str | None:
        if row.level == "I":
            hits = [c for c in cols if pattern.search(search_text(session, row, c))]
        else:
            uid = id(row.field or row.reg)
            if uid not in cache:
                texts = ((c, search_text(session, row, c)) for c in others)
                cache[uid] = next((c for c, text in texts if pattern.search(text)), None)
            hits = [c for c in placed if pattern.search(search_text(session, row, c))]
            hits += [cache[uid]] if cache[uid] else []
        return min(hits, key=cols.index) if hits else None

    rows = session.all_rows()
    here = session.current.key
    position = next((n for n, r in enumerate(rows) if r.key == here), 0)
    found = [(n, col) for n, r in enumerate(rows) if (col := first_col(r))]
    if not found:
        return None
    if step > 0:
        index = next((i for i, (n, _) in enumerate(found) if n > position), None)
    else:
        index = next((i for i in reversed(range(len(found))) if found[i][0] < position), None)
    wrapped = index is None
    if wrapped:
        index = 0 if step > 0 else len(found) - 1
    n, col = found[index]
    return Match(rows[n].key, col, index + 1, len(found), wrapped)


# ==== 찾아 바꾸기 =========================================================
@dataclass
class Substitute:
    everywhere: bool
    find: str
    replace: str
    flags: str
    cols: list[str] | None


def parse_substitute(text: str, registry: Registry) -> Substitute:
    """`[%]s/찾을말/바꿀말/[gin] [열,열]`."""
    m = re.fullmatch(r"(?:'<,'>)?(%?)s([^\w\s])(.*)", text.strip(), re.S)
    if not m:
        raise CommandError("형식: :s/찾을말/바꿀말/[gin] [열,열]")
    everywhere, mark, rest = bool(m[1]), m[2], m[3]
    parts, current, n = [], "", 0
    while n < len(rest):
        if rest[n] == "\\" and rest[n + 1 : n + 2] == mark:
            current += mark
            n += 2
            continue
        if rest[n] == mark and len(parts) < 2:
            parts.append(current)
            current = ""
        else:
            current += rest[n]
        n += 1
    parts.append(current)
    if len(parts) < 2 or not parts[0]:
        raise CommandError("형식: :s/찾을말/바꿀말/[gin] [열,열]")
    flags, _, names = (parts[2] if len(parts) > 2 else "").partition(" ")
    if set(flags) - set("gin"):
        raise CommandError(f"모르는 플래그: {flags} · g i n 만 쓸 수 있음")
    cols = [c.strip().upper() for c in names.split(",") if c.strip()]
    known = [c for c in cols if c in registry]
    if cols and not known:
        raise CommandError(f"없는 열: {','.join(cols)}")
    return Substitute(everywhere, parts[0], parts[1], flags, known or None)


def op_substitute(
    project: Project, command: Substitute, rows: list[Row], cols: list[str]
) -> OpResult:
    """cols는 열을 적지 않았을 때 쓸 열(현재 뷰나 블록의 열)."""
    pattern = Pattern(command.find, ignore_case="i" in command.flags)

    def expand(m: re.Match) -> str:
        def group(ref: re.Match) -> str:
            n = int(ref[1])
            return (m[n] or "") if n <= (m.re.groups or 0) else ref[0]

        return re.sub(r"\$([0-9])", group, command.replace)

    edits, seen, matches = [], set(), 0
    for row in rows:
        for key in command.cols or cols:
            target = cells.target(project, row, key)
            if target is None or (id(target), key) in seen:
                continue
            seen.add((id(target), key))
            old = cells.raw(project, row, key) or ""
            new, count = pattern.regex.subn(expand, old, count=0 if "g" in command.flags else 1)
            matches += count
            if count and (new != old or "n" in command.flags):
                edits.append((row, key, new))
    if "n" in command.flags:
        return OpResult(0, 0, f"일치 {matches}곳 · {len(edits)}칸 (바꾸지 않음)")
    if not edits:
        return fail("바뀌는 칸이 없음" if matches else "일치하는 칸이 없음")
    label = f"s/{command.find}/{command.replace}/"
    result = edit_cells(project, label, edits, lambda n: f"바꿈 {n}칸")
    if result.ok and command.everywhere:
        head, mark, tail = result.message.partition(" · 공유 정의")
        result.message = f"{head} · 전체{mark}{tail}"
    return result
