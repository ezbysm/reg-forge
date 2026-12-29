"""펌웨어 작성자가 보는 HTML 레지스터 문서. TUI 사양 11.3."""

import json
from pathlib import Path
from typing import Any

from regforge.core.cellfmt import ACCESS
from regforge.core.model import Project, RegMap
from regforge.core.validate import groups_of

from .base import render, view_instances, view_map

_SCRIPT = Path(__file__).parent / "templates/html_doc.js"


def _short(**values: Any) -> dict[str, Any]:
    """비어 있는 값은 적지 않는다. 리셋 미지정은 키가 없는 것으로 구분한다."""
    return {key: value for key, value in values.items() if value not in (None, "", False)}


def _wide(regmap: RegMap) -> list[dict[str, Any]]:
    """여러 필드로 나눠 적은 필드. p는 (레지스터, 필드, 전체에서의 msb, lsb)."""
    registers = sorted(regmap.registers, key=lambda r: r.offset)
    places = {id(f): (r, n) for r, reg in enumerate(registers) for n, f in enumerate(reg.fields)}
    found = []
    for group in groups_of(regmap).values():
        parts: dict[tuple[int, ...], list] = {}
        for _, fld in group.members:
            numbers, bits = group.place(fld)
            parts.setdefault(numbers, []).append([*places[id(fld)], *bits])
        for numbers, pieces in sorted(parts.items()):
            if len(pieces) > 1:
                name = group.name + "".join(f"[{n}]" for n in numbers)
                found.append({"n": name, "w": max(p[2] for p in pieces) + 1, "p": pieces})
    return found


def _map(project: Project, regmap: RegMap) -> dict[str, Any]:
    view = view_map(project, regmap)
    registers = [
        _short(n=reg.name, c=reg.c_name, t=reg.title, d=reg.description) | {
            "off": reg.offset,
            "f": [
                _short(n=f.name, c=f.c_name, sw=f.sw, t=f.title, d=f.description, v=f.volatile,
                       r=None if f.reset is None else hex(f.reset)) | {"msb": f.msb, "lsb": f.lsb}
                for f in reg.fields
            ],
        }
        for reg in view.registers
    ]  # fmt: skip
    return _short(t=view.title, d=view.description) | {"regs": registers, "wide": _wide(regmap)}


def html_doc(project: Project, template: Path | None = None) -> str:
    """IP 전체를 담은 HTML 파일 하나. 주소가 없는(배치하지 않은) 맵은 넣지 않는다."""
    instances = view_instances(project)
    used = {i.map for i in instances}
    maps = {m.name: _map(project, m) for m in project.maps.values() if m.name in used}
    names = {f["sw"] for m in maps.values() for r in m["regs"] for f in r["f"]}
    data = _short(d=project.top.description) | {
        "ip": project.name,
        "width": project.config.reg_width,
        "access": {name: rule for name, rule in ACCESS.items() if name in names},
        "insts": [
            {"n": i.name, "m": i.map, "addr": hex(i.address), "dim": i.dim, "stride": i.stride}
            for i in instances
        ],
        "maps": maps,
    }
    # <를 바꿔 두면 설명에 </script>가 있어도 문서가 깨지지 않는다
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return render("html_doc.html.j2", template, ip=project.name, data=text,
                  script=_SCRIPT.read_text(encoding="utf-8"))  # fmt: skip
