import shutil
from contextlib import asynccontextmanager

import pytest
from helpers import SMALL, path_of, row

from regforge.core import project as projects
from regforge.tui.app import RegForgeApp


class Driver:
    """키를 넣고 화면 글자를 읽는 도우미."""

    def __init__(self, app, pilot):
        self.app, self.pilot = app, pilot

    @property
    def session(self):
        return self.app.session

    async def press(self, *keys):
        """'gg', 'zR'처럼 붙여 적으면 한 글자씩, '<enter>'는 특수 키로 넣는다."""
        named = {"<enter>": "enter", "<esc>": "escape", "<tab>": "tab", "<space>": "space"}
        for item in keys:
            if item.startswith("<") and len(item) > 1:
                await self.pilot.press(named.get(item, item.strip("<>")))
            else:
                await self.pilot.press(*(" " if c == " " else c for c in item))
        await self.pilot.pause()

    async def command(self, text):
        await self.press(":")
        self.app.query_one("#command").value = text
        await self.press("<enter>")

    async def go(self, path, col=None):
        """행을 펼쳐 커서를 옮긴다."""
        parts = path.partition("#")
        steps = [parts[0].partition("[")[0], parts[0]]
        if parts[2]:
            steps += [f"{parts[0]}#{parts[2].partition('.')[0]}", path]
        for step in dict.fromkeys(steps):
            target = row(self.session, step)
            self.session.move_to(target)
            if step != path:
                self.session.opened.add(target.key)
                self.session.rebuild()
        if col:
            self.app.col = col
        self.app.refresh_all()
        await self.pilot.pause()

    def lines(self):
        """표 머리글과 본문에 보이는 글자."""
        body = self.app.grid
        found = ["".join(s.text for s in self.app.header.render_line(0))]
        for y in range(body.size.height):
            found.append("".join(s.text for s in body.render_line(y)))
        return [line.rstrip() for line in found]

    def line(self, name):
        return next(x for x in self.lines() if f" {name} " in f"{x} ")

    @property
    def here(self):
        return path_of(self.session.current)

    @property
    def message(self):
        return self.app.message

    @property
    def status(self):
        return self.app.status_text()


@pytest.fixture
def ip_file(tmp_path):
    shutil.copy(SMALL, tmp_path)
    return tmp_path / "soc_top.reg.yaml"


@pytest.fixture
def running(ip_file):
    @asynccontextmanager
    async def start(size=(120, 40), project=None):
        app = RegForgeApp(project or projects.load(ip_file))
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            yield Driver(app, pilot)

    return start
