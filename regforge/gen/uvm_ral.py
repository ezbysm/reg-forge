"""UVM 레지스터 모델. TUI 사양 11.3."""

from pathlib import Path

from regforge.core.model import Project

from .base import check_unique, render, view_instances, view_map


def uvm_ral(project: Project, template: Path | None = None) -> str:
    """맵마다 uvm_reg_block, 그것을 배치한 최상위 블록 하나."""
    used = {i.map for i in project.top.instances}
    maps = [view_map(project, m) for m in project.maps.values() if m.name in used]
    for regmap in maps:
        for reg in regmap.registers:
            check_unique([f.flat for f in reg.fields], f"{regmap.name}.{reg.name} 필드")
    return render("uvm_ral.sv.j2", template, ip=project.name, base=project.top.base, maps=maps,
                  instances=view_instances(project))  # fmt: skip
