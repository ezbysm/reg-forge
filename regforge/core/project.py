"""IP 파일과 공용 설정을 열고 저장한다. TUI 사양 6.1, 6.2, 6.4."""

import glob
import io
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedSeq
from ruamel.yaml.error import YAMLError

from .attrs import VALUE_TYPES, AttrDef, Registry
from .io_yaml import UNTITLED, LoadError, dumps, loads
from .model import Project, ProjectConfig, Top
from .validate import FIXED_RULES, RULES

CONFIG_NAME = "regforge.yaml"
BACKUPS = 20
CHECK_LEVELS = ("off", "warning", "error")

_CONFIG_KEYS = {
    "version": int, "reg_width": int, "rtl": dict, "naming": dict,
    "columns": list, "views": dict, "checks": dict, "outputs": list, "jump_each_instance": bool,
}  # fmt: skip

_COLUMN_KEYS = set("key title label levels type width group choices default summary".split())


# ---- 공용 설정 -----------------------------------------------------------
def find_config(folder: Path) -> Path | None:
    """folder에서 상위로 올라가며 처음 만나는 regforge.yaml."""
    folder = folder.resolve()
    for candidate in (folder, *folder.parents):
        if (candidate / CONFIG_NAME).is_file():
            return candidate / CONFIG_NAME
    return None


def load_config(path: Path | None) -> ProjectConfig:
    """내장 기본값에 공용 설정을 덮는다. path가 None이면 내장 기본값만."""
    config = ProjectConfig()
    if path is None:
        return config
    try:
        data = YAML(typ="safe", pure=True).load(path.read_text(encoding="utf-8-sig")) or {}
    except YAMLError as e:
        raise LoadError(f"{path.name} · YAML 형식 오류 · {str(e).splitlines()[0]}") from None
    try:
        _apply_config(config, data)
    except ValueError as e:
        raise LoadError(f"{path.name} · {e}") from None
    config.path = path.resolve()
    return config


def _apply_config(config: ProjectConfig, data: Any) -> None:
    if not isinstance(data, dict):
        raise ValueError("이름: 값 형태여야 함")
    for key, value in data.items():
        if key not in _CONFIG_KEYS:
            raise ValueError(f"쓸 수 없는 키 {key}")
        if not isinstance(value, _CONFIG_KEYS[key]):
            raise ValueError(f"{key} · 형식 오류")
    if data.get("version", 1) != 1:
        raise ValueError(f"version {data['version']}은 읽을 수 없음")
    if data.get("reg_width", 32) != 32:
        raise ValueError("reg_width는 32만 쓸 수 있음")
    config.rtl = data.get("rtl", {})
    config.outputs = data.get("outputs", [])
    config.jump_each_instance = data.get("jump_each_instance", False)
    config.c_name = data.get("naming", {}).get("c_name", config.c_name)
    try:
        config.c_name.format(map_prefix="M", reg="R", field="F", _field="_F")
    except (KeyError, IndexError, ValueError, AttributeError):
        raise ValueError(f"naming.c_name 형식 오류: {config.c_name!r}") from None
    config.registry = Registry(_column(c) for c in data.get("columns", []))
    for name, columns in data.get("views", {}).items():
        if not isinstance(columns, list) or columns[:1] != ["NAME"]:
            raise ValueError(f"뷰 {name} · NAME이 첫 열이어야 함")
        config.views[str(name)] = columns
    for rule, level in data.get("checks", {}).items():
        if rule in FIXED_RULES:
            raise ValueError(f"checks {rule} · 바꿀 수 없는 규칙")
        if rule not in RULES:
            raise ValueError(f"checks · 없는 규칙 {rule}")
        if level not in CHECK_LEVELS:
            raise ValueError(f"checks {rule} · {level}은 off, warning, error 중 하나가 아님")
        config.checks[rule] = level


def _column(data: Any) -> AttrDef:
    if not isinstance(data, dict) or not isinstance(data.get("key"), str):
        raise ValueError("columns · key 없음")
    key = data["key"]
    unknown = data.keys() - _COLUMN_KEYS
    if unknown:
        raise ValueError(f"열 {key} · 쓸 수 없는 키 {min(unknown)}")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
        raise ValueError(f"열 {key} · 이름은 대문자여야 함")
    levels = data.get("levels")
    if not isinstance(levels, str) or not levels or set(levels) - set("IRF"):
        raise ValueError(f"열 {key} · levels는 I, R, F의 조합이어야 함")
    if data.get("type") not in VALUE_TYPES:
        raise ValueError(f"열 {key} · 모르는 type {data.get('type')}")
    if data["type"] == "enum" and not data.get("choices"):
        raise ValueError(f"열 {key} · enum에는 choices가 필요함")
    return AttrDef(
        key=key,
        title=data.get("title", key),
        label=data.get("label"),
        levels=levels,
        type=data["type"],
        width=data.get("width", 10),
        group=data.get("group", "사용자"),
        choices=data.get("choices"),
        default=data.get("default"),
        summary=data.get("summary"),
        builtin=False,
    )


# ---- IP 파일 -------------------------------------------------------------
def load(path: str | Path, config_path: str | Path | None = None) -> Project:
    """IP 파일을 연다. 열 수 없으면 LoadError."""
    path = Path(path).resolve()
    config = load_config(Path(config_path) if config_path else find_config(path.parent))
    stamp = _stamp(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeError:
        raise LoadError("UTF-8이 아님") from None
    name = path.name.removesuffix(".reg.yaml")
    project = loads(text, config, name if name.isidentifier() and name.isascii() else UNTITLED)
    project.path = path
    # 열면서 고친 것이 있으면 저장할 것이 남아 있다
    project.saved_text = text if project.repairs else dumps(project)
    project.disk_stamp = stamp
    return project


def blank(config_path: str | Path | None = None) -> Project:
    """파일 없이 시작하는 빈 IP. 공용 설정은 실행한 폴더에서 찾는다."""
    config = load_config(Path(config_path) if config_path else find_config(Path.cwd()))
    return Project(None, UNTITLED, Top(UNTITLED, 0, []), {}, config)


class ChangedOnDisk(Exception):
    """연 뒤에 다른 프로그램이 파일을 바꾸거나 지웠다."""


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_mtime_ns, info.st_size


def _back_up(path: Path) -> None:
    """저장하기 직전의 파일을 .regforge/backup에 남긴다. 최근 20개만 둔다(6.4)."""
    if not path.exists():
        return
    folder = path.parent / ".regforge/backup"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    same_second = sorted(folder.glob(f"{glob.escape(path.name)}.{stamp}-*"))
    number = int(same_second[-1].name[-3:]) + 1 if same_second else 0
    shutil.copy2(path, folder / f"{path.name}.{stamp}-{number:03d}")
    for old in sorted(folder.glob(f"{glob.escape(path.name)}.*"))[:-BACKUPS]:
        old.unlink()


def write_atomically(path: Path, text: str) -> None:
    """임시 파일에 쓴 뒤 한 번에 바꾼다. 실패하면 원래 파일이 그대로 남는다."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            shutil.copymode(path, temporary)
        else:
            os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def save(project: Project, force: bool = False) -> bool:
    """바뀐 것이 있으면 저장하고 True. 밖에서 바뀌었으면 force가 아닌 한 ChangedOnDisk."""
    if project.path is None:
        raise ValueError("저장할 파일 경로가 없음")
    text = dumps(project)
    if text == project.saved_text and not force:
        return False
    if not force and project.disk_stamp != _stamp(project.path):
        raise ChangedOnDisk(project.path.name)
    _back_up(project.path)
    write_atomically(project.path, text)
    project.disk_stamp = _stamp(project.path)
    project.saved_text = text
    return True


def save_team_view(project: Project, name: str, columns: list[str]) -> Path:
    """공용 설정의 views에 뷰 하나를 쓴다. 다른 내용과 주석은 그대로 둔다(9.6)."""
    path = project.config.path or project.path.parent / CONFIG_NAME
    yaml = YAML()
    yaml.preserve_quotes, yaml.width = True, 4096
    text = path.read_text(encoding="utf-8") if path.exists() else "version: 1\n"
    data = yaml.load(text)
    row = CommentedSeq(columns)
    row.fa.set_flow_style()
    data.setdefault("views", {})[name] = row
    out = io.StringIO()
    yaml.dump(data, out)
    write_atomically(path, out.getvalue())
    project.config.path = path
    project.config.views[name] = list(columns)
    return path
