"""테스트가 함께 쓰는 짧은 도우미."""

from pathlib import Path

from regforge.core import project as projects
from regforge.core.io_yaml import loads
from regforge.core.session import Session

ROOT = Path(__file__).parents[1]
SMALL = ROOT / "tests/fixtures/small/soc_top.reg.yaml"
ERRORS = ROOT / "tests/fixtures/errors"


def fields_ip(*lines, size="0x40"):
    """레지스터 R 하나에 필드 줄들을 넣은 IP 파일."""
    body = "".join(f"          {line}\n" for line in lines)
    return loads(
        "ip: chip\nbase: 0x000\ninstances:\n  a: { map: m, offset: 0x000 }\nmaps:\n  m:\n"
        f"    size: {size}\n    registers:\n      R:\n        offset: 0x000\n"
        f"        fields:\n{body}"
    )


def path_of(row):
    """행을 가리키는 짧은 경로: 'soc_top', 'timer[1]', 'uart0#CTRL.EN'."""
    if row.kind == "top":
        return row.key
    path = row.key.partition("#")[0].partition("/")[2]
    path += f"#{row.reg.name}" if row.reg else ""
    return path + (f".{row.field.name}" if row.field else "")


def small_session(*opened):
    """작은 샘플을 열고 'uart0', 'uart0#CTRL' 같은 경로를 차례로 펼친다."""
    session = Session(projects.load(SMALL))
    for path in opened:
        session.opened.add(row(session, path).key)
        session.rebuild()
    return session


def row(session, path):
    """'uart0#CTRL.EN' 경로의 화면 행."""
    found = [r for r in session.rows if path_of(r) == path]
    assert len(found) == 1, (path, [path_of(r) for r in session.rows])
    return found[0]


def rows(session, *paths):
    return [row(session, p) for p in paths]


def rtl_config(**changes):
    return {
        "bus": {"protocol": "apb"},
        "clock": {"port": "pclk"},
        "reset": {"port": "rst_n", "active": "low", "timing": "async"},
        "port_name": "{reg_lower}_{name_lower}",
        "input_affix": {"prefix": "", "suffix": "_i"},
        "output_affix": {"prefix": "", "suffix": "_o"},
        "sync": "two_stage",
    } | changes
