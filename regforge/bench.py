"""성능 기준(TUI 사양 14장)을 재서 표로 보여 준다."""

import asyncio
import resource
import subprocess
import sys
import time
from collections.abc import Callable

from .core import ops
from .core import project as projects
from .core.query import parse_query
from .core.session import Session
from .core.validate import validate

_START = """
import asyncio, sys
from regforge.core import project
from regforge.tui.app import RegForgeApp
async def main():
    app = RegForgeApp(project.load(sys.argv[1]))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
asyncio.run(main())
"""


def _best(action: Callable[[], object], repeat: int = 5) -> float:
    """가장 빨랐던 시간(ms)."""
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        action()
        times.append((time.perf_counter() - start) * 1000)
    return min(times)


async def _key_time(path: str) -> float:
    """모두 펼친 상태에서 j 한 번을 처리하고 보이는 줄을 다시 그리는 시간(ms)."""
    from .tui.app import RegForgeApp

    app = RegForgeApp(projects.load(path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("z", "R")
        await pilot.pause()
        middle = len(app.session.rows) // 2
        app.goto_row(middle)

        def step() -> None:
            app.feed("j")
            for y in range(app.grid.size.height):
                app.grid.render_line(y)

        return _best(step, 20)


def run(path: str) -> int:
    project = projects.load(path)
    session = Session(project)
    start = _best(lambda: subprocess.run([sys.executable, "-c", _START, path], check=True), 3)
    results = [
        ("시작 ~ 첫 화면", start, 1500),
        ("키 입력 → 화면", asyncio.run(_key_time(path)), 30),
    ]
    results.append(("zR 모두 펼치기", _best(session.open_all), 200))
    results.append(("전체 검사", _best(lambda: validate(project)), 50))
    fields = [r for r in session.rows if r.kind == "field"]
    if fields:
        target = ops.Selection([fields[-1]], ["RESET"])

        def edit() -> None:
            session.apply(ops.op_set, target, "1")
            session.undo()

        results.append(("연산 1회와 실행 취소", _best(edit), 150))
    results.append(
        ("필터 적용", _best(lambda: session.set_matcher(parse_query(session, "acc:W1C"))), 100)
    )
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (
        1e6 if sys.platform == "darwin" else 1e3
    )
    session.set_matcher(None)
    print(f"{path} · 모두 펼치면 {len(session.rows)}행")
    ok = True
    for name, value, limit in [*results, ("메모리", rss, 300)]:
        unit = "MB" if name == "메모리" else "ms"
        ok &= value <= limit
        verdict = "통과" if value <= limit else "초과"
        print(f"  {verdict}  {value:8.1f} {unit} / {limit} {unit}  {name}")
    return 0 if ok else 1
