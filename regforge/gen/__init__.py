"""생성기. 공용 설정의 outputs:에 따라 파일을 만든다. TUI 사양 6.2, 11.3."""

import csv
import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

from regforge.core.io_table import TableError, legacy_rows, sheet_rows
from regforge.core.model import Project
from regforge.core.project import write_atomically
from regforge.core.validate import validate

from .base import GenError
from .c_header import base_header, c_header
from .html_doc import html_doc
from .sv_regblock import sv_regblock
from .uvm_ral import uvm_ral

__all__ = [
    "GenError", "base_header", "c_header", "csv_text", "export_html", "generate", "html_doc",
    "legacy_mapping", "sv_regblock", "uvm_ral",
]  # fmt: skip


def csv_text(rows: list[list[str]]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def _folder(project: Project) -> Path:
    """상대 경로의 기준: 공용 설정이 있는 폴더, 없으면 IP 파일이 있는 폴더."""
    return (project.config.path or project.path or Path("x").resolve()).parent


def legacy_mapping(project: Project) -> Path | None:
    """outputs의 csv_legacy에 적힌 매핑 파일."""
    for output in project.config.outputs:
        if output.get("kind") == "csv_legacy" and output.get("mapping"):
            return _folder(project) / output["mapping"]
    return None


def _sheet(project: Project, *_: Any) -> str:
    try:
        return csv_text(sheet_rows(project))
    except TableError as e:
        raise GenError(f"csv · {e}") from None


def _legacy(project: Project, output: dict[str, Any], _: Path | None) -> str:
    if not output.get("mapping"):
        raise GenError("outputs csv_legacy: mapping 없음")
    try:
        return csv_text(legacy_rows(project, _folder(project) / output["mapping"]))
    except (TableError, OSError) as e:
        raise GenError(f"csv_legacy · {e}") from None


_PER_MAP: dict[str, Callable] = {"c_header": c_header, "sv_regblock": sv_regblock}
_PER_IP: dict[str, Callable] = {
    "c_header": lambda p, _, t: base_header(p, t),
    "uvm_ral": lambda p, _, t: uvm_ral(p, t),
    "html": lambda p, _, t: html_doc(p, t),
    "csv": _sheet,
    "csv_legacy": _legacy,
}
KINDS = sorted({*_PER_MAP, *_PER_IP})


def _path(project: Project, output: dict[str, Any], map_name: str | None) -> Path:
    names = {"ip": project.name} | ({"map": map_name} if map_name else {})
    try:
        return _folder(project) / str(output["out"]).format(**names)
    except (KeyError, IndexError, ValueError) as e:
        raise GenError(f"outputs {output['kind']}: out에 쓸 수 없는 이름 {e}") from None


def _refuse_errors(project: Project) -> None:
    errors = validate(project).errors
    if errors:
        raise GenError(f"오류 {errors}개 · 고친 뒤 생성 · regforge check 로 확인")


def export_html(project: Project, path: Path) -> None:
    """공용 설정 없이 HTML 문서 하나를 쓴다."""
    _refuse_errors(project)
    write_atomically(path, html_doc(project))


def generate(project: Project, only: str | None = None) -> list[Path]:
    """outputs를 모두 만든 뒤 한꺼번에 쓴다. 하나라도 안 되면 아무것도 쓰지 않는다."""
    _refuse_errors(project)
    if not project.config.outputs:
        raise GenError("outputs 없음 · regforge.yaml에 outputs: 추가")
    texts: dict[Path, str] = {}
    for output in project.config.outputs:
        kind = output.get("kind") if isinstance(output, dict) else output
        if kind not in KINDS:
            raise GenError(f"모르는 생성기 {kind} · {' '.join(KINDS)}")
        if not output.get("out"):
            raise GenError(f"outputs {kind}: out 없음")
        if only and kind != only:
            continue
        template = _folder(project) / output["template"] if output.get("template") else None
        per_map = output.get("per", "map" if kind == "sv_regblock" else "ip") == "map"
        if per_map and kind not in _PER_MAP:
            raise GenError(f"outputs {kind}: per: map 을 쓸 수 없음")
        if per_map:
            made = [(_path(project, output, name), _PER_MAP[kind](project, name, template))
                    for name in project.maps]  # fmt: skip
        else:
            if kind not in _PER_IP:
                raise GenError(f"outputs {kind}: per: map 이어야 함")
            made = [(_path(project, output, None), _PER_IP[kind](project, output, template))]
        for path, text in made:
            if path in texts:
                raise GenError(f"같은 파일에 두 번 씀: {path.name} · out에 {{map}} 추가")
            texts[path] = text
    if not texts:
        raise GenError(f"outputs에 {only} 없음")
    for path, text in texts.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomically(path, text)
    return list(texts)
