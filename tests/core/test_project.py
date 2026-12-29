import os
import shutil
from pathlib import Path

import pytest

from regforge.core import project as projects
from regforge.core.io_yaml import LoadError

SMALL = Path(__file__).parents[1] / "fixtures/small"

SHARED = """\
version: 1
columns:
  - { key: SAFETY, levels: RF, type: bool, width: 6, group: 사용자 }
  - { key: GRP, title: 그룹, levels: F, type: enum, choices: [A, on] }
views:
  기본: [NAME, OFF, SAFETY]
  우리: [NAME, GRP]
checks: { W-ALIGN-SIZE: off, E-RESET-WIDTH: error }
"""


@pytest.fixture
def ip_file(tmp_path):
    shutil.copy(SMALL / "soc_top.reg.yaml", tmp_path)
    return tmp_path / "soc_top.reg.yaml"


def test_expected_addresses_of_the_small_sample(ip_file):
    project = projects.load(ip_file)
    instances = {i.name: i for i in project.top.instances}

    def address(name, register, index=0):
        regs = {r.name: r for r in project.maps[instances[name].map].registers}
        return project.address(instances[name], regs[register], index)

    expected = {
        ("uart0", "CTRL", 0): 0x4001_0000,
        ("uart1", "INT_EN", 0): 0x4001_101C,
        ("dma_ch", "CFG", 3): 0x4002_0100,
        ("timer", "LOAD", 2): 0x4003_4000,
    }
    assert {key: address(*key) for key in expected} == expected
    project.top.base += 0x1000_0000
    assert {key: address(*key) - 0x1000_0000 for key in expected} == expected


def test_expected_usage_of_the_small_sample(ip_file):
    assert projects.load(ip_file).usage() == {
        "uart_map": 2, "i2c_map": 1, "dma_map": 1, "dma_ch_map": 8, "timer_map": 3,
    }  # fmt: skip


def test_opens_without_a_shared_config(ip_file):
    config = projects.load(ip_file).config
    assert config.path is None
    assert config.views["기본"][0] == "NAME" and "RTL" in config.views


def test_shared_config_is_found_in_a_parent_folder(ip_file):
    folder = ip_file.parent / "a/b"
    folder.mkdir(parents=True)
    moved = Path(shutil.move(ip_file, folder))
    (ip_file.parent / "regforge.yaml").write_text(SHARED, encoding="utf-8")
    config = projects.load(moved).config
    assert config.path == (ip_file.parent / "regforge.yaml").resolve()
    assert config.registry["SAFETY"].type == "bool"
    assert config.registry["GRP"].title == "그룹"
    assert config.registry["GRP"].choices == ["A", "on"]
    assert config.views["기본"] == ["NAME", "OFF", "SAFETY"]
    assert list(config.views)[-1] == "우리" and "RTL" in config.views
    assert config.checks == {"W-ALIGN-SIZE": "off", "E-RESET-WIDTH": "error"}


def test_the_nearest_shared_config_wins_and_can_be_overridden(ip_file):
    other = ip_file.parent / "other.yaml"
    other.write_text("version: 1\nviews: { X: [NAME] }\n", encoding="utf-8")
    (ip_file.parent / "regforge.yaml").write_text(SHARED, encoding="utf-8")
    assert "우리" in projects.load(ip_file).config.views
    assert "X" in projects.load(ip_file, config_path=other).config.views


def test_spec_example_of_shared_config_loads(ip_file):
    import html
    import re

    spec = (Path(__file__).parents[2] / "regforge-tui-spec.html").read_text(encoding="utf-8")
    part = spec[spec.index('id="s6-2"') : spec.index('id="s6-3"')]
    text = html.unescape(re.sub("<[^>]+>", "", re.search(r"<pre[^>]*>(.*?)</pre>", part, re.S)[1]))
    (ip_file.parent / "regforge.yaml").write_text(text, encoding="utf-8")
    config = projects.load(ip_file).config
    assert config.rtl["clock"] == {"port": "pclk"}
    assert [o["kind"] for o in config.outputs] == ["c_header", "csv_legacy"]
    builtin = projects.load_config(None).views
    assert config.views == builtin  # 사양의 예가 곧 내장 뷰다


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("version: 2\n", "version"),
        ("version: 1\nreg_width: 64\n", "reg_width"),
        ("version: 1\ncolors: {}\n", "colors"),
        ("version: 1\ncolumns: [{ key: SW, levels: F, type: text }]\n", "SW"),
        ("version: 1\ncolumns: [{ key: low, levels: F, type: text }]\n", "low"),
        ("version: 1\ncolumns: [{ key: A, levels: X, type: text }]\n", "levels"),
        ("version: 1\ncolumns: [{ key: A, levels: F, type: odd }]\n", "type"),
        ("version: 1\ncolumns: [{ key: A, levels: F, type: enum }]\n", "choices"),
        ("version: 1\nchecks: { W-ALIGN-SIZE: maybe }\n", "W-ALIGN-SIZE"),
        ("version: 1\nviews: { X: [SW, NAME] }\n", "NAME"),
        ("version: [\n", "YAML"),
    ],
)
def test_bad_shared_config_is_rejected(ip_file, text, message):
    (ip_file.parent / "regforge.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(LoadError, match=message):
        projects.load(ip_file)


def test_unchanged_project_is_not_written_even_if_not_canonical(ip_file):
    ip_file.write_text("base: 0\nip: chip\n", encoding="utf-8")
    assert projects.save(projects.load(ip_file)) is False
    assert ip_file.read_text(encoding="utf-8") == "base: 0\nip: chip\n"


def test_save_writes_changes_once_and_keeps_file_mode(ip_file):
    os.chmod(ip_file, 0o640)
    project = projects.load(ip_file)
    project.top.base = 0x5000_0000
    assert projects.save(project) is True
    assert "base: 0x5000_0000\n" in ip_file.read_text(encoding="utf-8")
    assert ip_file.stat().st_mode & 0o777 == 0o640
    assert projects.save(project) is False
    assert sorted(p.name for p in ip_file.parent.iterdir()) == [".regforge", ip_file.name]


def test_failed_save_leaves_the_original_file(ip_file, monkeypatch):
    original = ip_file.read_bytes()
    project = projects.load(ip_file)
    project.top.base = 1

    def fail(*_):
        raise OSError("디스크 오류")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="디스크 오류"):
        projects.save(project)
    assert ip_file.read_bytes() == original
    assert sorted(p.name for p in ip_file.parent.iterdir()) == [".regforge", ip_file.name]


def test_core_does_not_import_the_screen():
    import re

    for source in (Path(__file__).parents[2] / "regforge/core").glob("*.py"):
        text = source.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+(textual|\.*\s*tui|regforge\.tui)", text, re.M)
