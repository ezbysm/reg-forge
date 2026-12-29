"""C 헤더. TUI 사양 11.3."""

from pathlib import Path

from regforge.core.model import Project

from .base import check_unique, render, view_instances, view_map


def c_header(project: Project, map_name: str, template: Path | None = None) -> str:
    """맵 하나의 오프셋, 리셋, 비트 위치 매크로."""
    view = view_map(project, project.maps[map_name])
    macros = []
    for reg in view.registers:
        reg.fields = [f for f in reg.fields if f.name != "reserved"]
        macros.append(f"{reg.c_name}_OFFSET")
        macros += [f"{reg.c_name}_RESET"] if reg.reset is not None else []
        macros += [f"{f.c_name}{end}" for f in reg.fields for end in ("_Pos", "_Msk")]
    check_unique(macros, "C 매크로")
    guard = f"{project.name}_{map_name}_REGS_H".upper()
    return render("c_header.h.j2", template, ip=project.name, map=view, guard=guard)


def base_header(project: Project, template: Path | None = None) -> str:
    """인스턴스마다의 베이스 주소 매크로."""
    instances = view_instances(project)
    check_unique([i.name.upper() for i in instances], "C 매크로")
    wide = any(i.address + i.dim * i.stride > 1 << 32 for i in instances)
    return render(
        "c_base.h.j2", template, ip=project.name, base=project.top.base, instances=instances,
        guard=f"{project.name}_BASE_H".upper(), suffix="ull" if wide else "u",
    )  # fmt: skip
