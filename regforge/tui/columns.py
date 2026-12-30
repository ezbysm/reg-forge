"""뷰의 열 목록과 화면 배치 계산. TUI 사양 9.3~9.5. Textual과 무관하다."""

from dataclasses import dataclass, field

from regforge.core.attrs import Registry
from regforge.core.uistate import UiState

ALL = "모두"
FOLD_WIDTH = 3
MIN_STRETCH = 8
RIGHT_MARK = 6  # 오른쪽 끝의 "12›⋮3" 자리


@dataclass
class Slot:
    x: int
    width: int
    key: str | None = None  # 열. None이면 숨긴 열 표시
    count: int = 0  # 숨긴 열 수


@dataclass
class Layout:
    number_width: int = 3
    slots: list[Slot] = field(default_factory=list)
    keys: list[str] = field(
        default_factory=lambda: ["NAME"]
    )  # 숨기지 않은 열 전부(가로 스크롤 포함)
    offset: int = 0  # 가로로 밀려 왼쪽에 잘린 항목 수
    right: str = ""  # 오른쪽 끝 표시

    def slot(self, key: str) -> Slot | None:
        return next((s for s in self.slots if s.key == key), None)

    def at(self, x: int) -> Slot | None:
        return next((s for s in self.slots if s.x <= x <= s.x + s.width), None)


class Columns:
    def __init__(self, registry: Registry, team: dict[str, list[str]], ui: UiState):
        self.registry, self.team, self.ui = registry, team, ui

    def names(self) -> list[str]:
        return [*dict.fromkeys([*self.team, *self.ui.views]), ALL]

    def of(self, view: str) -> list[str]:
        """뷰의 열. 항상 NAME으로 시작하고 모르는 열은 뺀다."""
        cols = self.ui.views.get(view) or self.team.get(view) or self.registry.keys()
        known = [c for c in cols if c in self.registry and c != "NAME"]
        return ["NAME", *dict.fromkeys(known)]

    def hidden(self, view: str) -> list[str]:
        return [c for c in self.ui.hidden.get(view, []) if c in self.of(view)]

    def shown(self, view: str) -> list[str]:
        """직접 숨긴 열만 뺀 목록. 찾기와 바꾸기의 대상이다."""
        hidden = self.hidden(view)
        return [c for c in self.of(view) if c not in hidden]

    def is_modified(self, view: str) -> bool:
        return view in self.ui.views or bool(self.hidden(view))

    def width(self, key: str) -> int:
        return self.ui.widths.get(key) or self.registry[key].width

    # ---- 바꾸기 ----
    def hide(self, view: str, key: str) -> None:
        self.ui.hidden[view] = [*self.hidden(view), key]

    def unhide(self, view: str, keys: list[str]) -> None:
        rest = [k for k in self.hidden(view) if k not in keys]
        if rest:
            self.ui.hidden[view] = rest
        else:
            self.ui.hidden.pop(view, None)

    def show_after(self, view: str, key: str) -> list[str]:
        """key 바로 뒤에 연속으로 숨은 열들을 다시 보인다. 없으면 모두(9.5)."""
        cols, hidden = self.of(view), self.hidden(view)
        run = []
        for c in cols[cols.index(key) + 1 :] if key in cols else []:
            if c not in hidden:
                break
            run.append(c)
        run = run or hidden
        self.unhide(view, run)
        return run

    def set_order(self, view: str, cols: list[str]) -> None:
        self.ui.views[view] = cols

    def reset(self, view: str) -> None:
        for key in self.of(view):
            self.ui.widths.pop(key, None)
        self.ui.views.pop(view, None)
        self.ui.hidden.pop(view, None)
        for key in self.of(view):
            self.ui.widths.pop(key, None)

    # ---- 배치 ----
    def layout(
        self,
        view: str,
        total: int,
        rows: int,
        empty: set[str],
        needs: dict[str, int],
        cursor: str,
        offset: int,
    ) -> Layout:
        """empty는 지금 화면에서 모두 비어 접을 열, needs는 자르지 않는 열에 필요한 폭.

        cursor 열이 보이도록 offset을 맞춘다.
        """
        hidden = set(self.hidden(view)) | (empty if self.ui.auto_fold else set())
        items: list[str | int] = []  # 열 이름 또는 숨긴 열 수
        for key in self.of(view)[1:]:
            if key not in hidden:
                items.append(key)
            elif items and isinstance(items[-1], int):
                items[-1] += 1
            else:
                items.append(1)
        tail = items.pop() if items and isinstance(items[-1], int) else 0
        result = Layout(
            len(str(rows)) + 1, keys=["NAME", *(i for i in items if isinstance(i, str))]
        )
        name_width = min(32, max(16, int(total * 0.45)))
        space = total - result.number_width - 1 - RIGHT_MARK  # NAME과 다른 열 하나가 나눠 쓸 폭
        keys = [i for i in items if isinstance(i, str)]
        whole = {k: max(self.width(k), needs[k]) for k in keys if k in needs}
        whole = {k: min(w, max(MIN_STRETCH, space - name_width)) for k, w in whole.items()}
        # 함께 담을 수 없으면 커서가 있는 열이 먼저다
        room = whole.get(cursor, MIN_STRETCH) if cursor in keys else 0
        name_width = max(name_width, min(needs.get("NAME", 0), space - room))
        rest_width = max(MIN_STRETCH, space - name_width)
        widths = {k: whole.get(k) or min(self.width(k), rest_width) for k in keys}
        start = result.number_width + name_width + 1
        target = items.index(cursor) if cursor in items else 0
        offset = min(offset, target)
        limit = total - (RIGHT_MARK if tail else 0)
        while True:
            slots, shown = self._place(items, widths, offset, start, limit)
            if offset + shown < len(items):
                slots, shown = self._place(items, widths, offset, start, total - RIGHT_MARK)
            if target < offset + shown or offset >= target:
                break
            offset += 1
        rest = sum(isinstance(i, str) for i in items[offset + shown :])
        result.right = (f"{rest}›" if rest else "") + (f"⋮{tail}" if tail else "")
        result.offset = offset
        result.slots = [Slot(result.number_width, name_width, "NAME"), *slots]
        last = result.slots[-1]
        if not rest and last.key in ("DESC", "CHK"):
            last.width = max(MIN_STRETCH, limit - last.x)
        return result

    def _place(self, items, widths, offset: int, x: int, limit: int) -> tuple[list[Slot], int]:
        slots = []
        for n, item in enumerate(items[offset:]):
            width = FOLD_WIDTH if isinstance(item, int) else widths[item]
            if x + width > limit:
                is_last = offset + n == len(items) - 1
                if not (is_last and item in ("DESC", "CHK") and x + MIN_STRETCH <= limit):
                    break
                width = limit - x
            if isinstance(item, int):
                slots.append(Slot(x, width, None, item))
            else:
                slots.append(Slot(x, width, item))
            x += width + 1
        return slots, len(slots)
