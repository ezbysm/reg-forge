"""비정상 종료에 대비한 임시 저장. TUI 사양 16장."""

from pathlib import Path

from .io_yaml import LoadError, dumps, loads
from .model import Project


def _path(project: Project) -> Path:
    return project.path.parent / ".regforge/autosave" / project.path.name


def write(project: Project) -> None:
    path = _path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(project), encoding="utf-8", newline="\n")


def find(project: Project) -> str | None:
    """복구할 임시 저장. 없거나, 읽을 수 없거나, 파일과 내용이 같으면 None."""
    try:
        text = _path(project).read_text(encoding="utf-8")
        return text if dumps(loads(text, project.config)) != dumps(project) else None
    except (OSError, UnicodeError, LoadError):
        return None


def recover(project: Project, text: str) -> Project:
    """임시 저장의 내용으로 연 프로젝트. 아직 저장하지 않은 변경으로 취급한다."""
    recovered = loads(text, project.config)
    recovered.path, recovered.saved_text = project.path, project.saved_text
    recovered.disk_stamp = project.disk_stamp
    recovered.history.mark_unsaved()
    return recovered


def discard(project: Project) -> None:
    _path(project).unlink(missing_ok=True)
