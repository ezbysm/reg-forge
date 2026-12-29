"""개인 화면 설정 .regforge/ui.yaml. TUI 사양 6.2, 9.4, 9.5, 9.12. IP 이름별로 나눠 둔다."""

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


@dataclass
class UiState:
    path: Path
    ip: str
    unit: str = "cell"  # "cell" | "char"
    view: str = ""
    auto_fold: bool = True  # 빈 열 자동 접기
    views: dict[str, list[str]] = field(default_factory=dict)
    hidden: dict[str, list[str]] = field(default_factory=dict)  # 뷰 → 숨긴 열
    widths: dict[str, int] = field(default_factory=dict)

    @staticmethod
    def file_for(ip_file: Path) -> Path:
        return ip_file.parent / ".regforge/ui.yaml"

    @classmethod
    def load(cls, ip_file: Path, ip: str) -> "UiState":
        """읽을 수 없는 파일이나 값은 무시하고 기본값을 쓴다."""
        state = cls(cls.file_for(ip_file), ip)
        saved = _read(state.path).get(ip)
        for f in fields(cls):
            if isinstance(saved, dict) and f.name not in ("path", "ip") and f.name in saved:
                if type(saved[f.name]) is type(getattr(state, f.name)):
                    setattr(state, f.name, saved[f.name])
        return state

    def save(self) -> None:
        data = _read(self.path)
        data[self.ip] = {f.name: getattr(self, f.name) for f in fields(self)[2:]}
        self.path.parent.mkdir(exist_ok=True)
        with self.path.open("w", encoding="utf-8", newline="\n") as f:
            YAML(typ="safe", pure=True).dump(data, f)


def _read(path: Path) -> dict[str, Any]:
    try:
        data = YAML(typ="safe", pure=True).load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, YAMLError):
        return {}
    return data if isinstance(data, dict) else {}
