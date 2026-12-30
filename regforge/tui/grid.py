"""표 위젯. 화면에 보이는 줄만 그린다. TUI 사양 9.3, 9.12, 9.13."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.cells import cell_len, set_cell_size
from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widget import Widget

from regforge.core import cells
from regforge.core.tree import Row, has_children

from . import splash, theme

if TYPE_CHECKING:
    from .app import RegForgeApp


def fit(text: str, width: int) -> str:
    """표시 폭에 맞춰 채우거나, 넘치면 자르고 …를 붙인다. 줄바꿈 등은 한 칸짜리 기호로 바꾼다."""
    if not text.isprintable():
        text = "".join(c if c.isprintable() else "␤" if c == "\n" else "·" for c in text)
    if width > 0 and cell_len(text) > width:
        return set_cell_size(text, width - 1) + "…"
    return set_cell_size(text, width)


class Header(Widget):
    """열 머리글 한 줄."""

    app: RegForgeApp

    def render_line(self, y: int) -> Strip:
        if self.app.is_blank:
            return splash.line(self.region.y + y, self.region.x, self.size.width, self.app.size)
        layout, width = self.app.layout, self.size.width
        parts = [
            Segment(fit("#".rjust(layout.number_width - 1), layout.number_width), theme.header)
        ]
        x = layout.number_width
        for n, slot in enumerate(layout.slots):
            if slot.x > x:
                parts.append(Segment(" " * (slot.x - x), theme.header))
            if slot.key:
                title = self.app.registry[slot.key].title
                style = theme.header + Style(bold=slot.key == self.app.col)
                parts.append(Segment(fit(title, slot.width), style))
            else:
                parts.append(Segment(fit(f"⋮{slot.count}", slot.width), theme.header_mark))
            x = slot.x + slot.width
            if n == 0:
                mark = "«" if layout.offset else " "
                parts.append(Segment(mark, theme.header_mark))
                x += 1
        room = max(0, width - x)
        right = layout.right[-room:] if room else ""
        parts.append(Segment(" " * (room - cell_len(right)), theme.header))
        parts.append(Segment(right, theme.header_mark))
        return Strip(parts).adjust_cell_length(width, theme.header)


class Grid(ScrollView, can_focus=True, inherit_bindings=False):
    app: RegForgeApp

    def on_mount(self) -> None:
        self.styles.scrollbar_size_vertical = 1

    # ---- 스크롤 ----
    def fit_rows(self, follow: bool) -> None:
        """행 수를 맞추고, follow면 커서 행이 보이도록 스크롤한다."""
        rows = len(self.app.session.rows)
        self.virtual_size = Size(self.size.width, rows)
        if follow and self.size.height:
            cursor, height = self.app.session.cursor, self.size.height
            top = min(self.scroll_offset.y, max(0, rows - height))
            top = max(cursor - height + 1, min(top, cursor))
            if top != self.scroll_offset.y:
                self.scroll_to(y=top, animate=False, immediate=True, force=True)

    def visible_rows(self) -> list[Row]:
        top = self.scroll_offset.y
        return self.app.session.rows[top : top + self.size.height]

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)
        if round(old) != round(new):
            self.app.scrolled()

    # ---- 그리기 ----
    def render_line(self, y: int) -> Strip:
        app, width = self.app, self.size.width
        if app.is_blank:
            return splash.line(self.region.y + y, self.region.x, width, app.size)
        n = self.scroll_offset.y + y
        if not 0 <= n < len(app.session.rows):
            return Strip.blank(width, theme.base)
        row, layout = app.session.rows[n], app.layout
        in_lines = app.mode == "line" and app.row_range()[0] <= n <= app.row_range()[1]
        color = (
            theme.LINE_ROW
            if in_lines
            else theme.CURSOR_ROW
            if n == app.session.cursor
            else theme.BG
        )
        back = Style(bgcolor=color, color=theme.TEXT)
        number = str(n + 1).rjust(layout.number_width - 1) + " "
        parts = [Segment(number, back + theme.dim)]
        x = layout.number_width
        for slot in layout.slots:
            if slot.x > x:
                parts.append(Segment(" " * (slot.x - x), back))
            if slot.key is None:
                parts.append(Segment(fit("┊", slot.width), back + theme.fold_line))
            else:
                parts += self._cell(n, row, slot.key, slot.width, back)
            x = slot.x + slot.width
        return Strip(parts).adjust_cell_length(width, back)

    def _cell(self, n: int, row: Row, key: str, width: int, back: Style) -> list[Segment]:
        app = self.app
        shown = cells.cell(app.session, row, key)
        style, prefix = self._style(row, key, shown), ""
        text = shown.text
        if key == "NAME":
            mark = (
                "▾ " if app.is_open(n) else "▸ " if has_children(app.session.project, row) else "  "
            )
            prefix = "  " * row.depth + mark
        style = back + style
        if (preview := app.preview.get((n, key))) is not None:
            return self._parts(prefix, preview, width, back, style + theme.preview)
        at_cursor = n == app.session.cursor and key == app.col
        selected = app.in_block(n, key)
        if app.ui.unit == "char" and (at_cursor or selected):
            return self._char_cell(n, row, key, width, back, style, prefix, text, selected)
        if app.pattern and app.is_match(row, key):
            style += theme.found
        if at_cursor or selected:
            mark = theme.cursor if at_cursor else theme.block
            return [Segment(fit(prefix + text, width), style + mark)]
        return self._parts(prefix, text, width, back, style)

    @staticmethod
    def _parts(prefix: str, text: str, width: int, back: Style, style: Style) -> list[Segment]:
        prefix = fit(prefix, min(width, cell_len(prefix)))
        return [Segment(prefix, back), Segment(fit(text, width - cell_len(prefix)), style)]

    def _char_cell(self, n, row, key, width, back, style, prefix, text, selected) -> list[Segment]:
        """커서 글자나 글자 블록만 강조한다. 커서가 보이게 밀고, 잘린 쪽에 …를 붙인다."""
        app = self.app
        value = app.text_of(row, key)
        suffix = text[len(value) :] if text.startswith(value) else ""
        first, last = app.char_range() if selected else (app.char_at(), app.char_at())
        focus = app.char if selected and n == app.session.cursor else first
        full = (value + suffix).ljust(max(last, focus) + 1)
        room, skip = width - cell_len(prefix), 0

        def cut() -> bool:
            """오른쪽이 잘리는지."""
            return cell_len(full[skip:]) + (skip > 0) > room > 2

        while skip < focus and cell_len(full[skip : focus + 1]) + (skip > 0) + cut() > room:
            skip += 1
        end = width - cut()
        parts = [Segment(prefix + ("…" if skip else ""), back)]
        used = cell_len(parts[0].text)
        for i, char in enumerate(full[skip:], skip):
            char = fit(char, max(1, cell_len(char)))
            if used + cell_len(char) > end:
                break
            hit = first <= i <= last
            mark = theme.block if selected else theme.cursor
            if selected and n == app.session.cursor and i == focus:
                mark = theme.cursor
            parts.append(Segment(char, style + mark if hit else style))
            used += cell_len(char)
        parts.append(Segment(" " * (end - used) + "…" * (width - end), back))
        return parts

    def _style(self, row: Row, key: str, shown: cells.Cell) -> Style:
        if key == "NAME":
            level = cells.inner_level(self.app.session, row) if row.kind != "top" else None
            if level:
                return theme.NAME[row.level] + (theme.error if level == "error" else theme.warning)
            return theme.NAME["top" if row.kind == "top" else row.level]
        if key == "CHK":
            return theme.error if shown.text.startswith("E") else theme.warning
        if shown.bad:
            return theme.error
        if shown.dim:
            return theme.dim
        if key == "SW":
            return theme.SW.get(shown.text, Style.null())
        return Style.null()

    # ---- 입력 ----
    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        self.app.on_grid_key(event)

    def on_paste(self, event: events.Paste) -> None:
        event.stop()
        self.app.on_grid_paste()

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.app.commit_edit()

    def on_click(self, event: events.Click) -> None:
        self.focus()
        if self.app.is_blank:
            return
        n = self.scroll_offset.y + event.y
        if n < len(self.app.session.rows):
            self.app.click_cell(n, event.x, double=event.chain == 2)
