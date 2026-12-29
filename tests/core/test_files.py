"""백업, 외부 변경 감지, 자동 저장, 변경 보기."""

import os
import shutil

import pytest
from helpers import SMALL

from regforge.core import autosave
from regforge.core import project as projects
from regforge.core.diff import diff_lines
from regforge.core.io_yaml import dumps
from regforge.core.project import ChangedOnDisk


@pytest.fixture
def ip_file(tmp_path):
    shutil.copy(SMALL, tmp_path)
    return tmp_path / "soc_top.reg.yaml"


def test_every_save_keeps_the_previous_file_up_to_twenty(ip_file):
    project = projects.load(ip_file)
    original = ip_file.read_bytes()
    for n in range(23):
        project.top.base = n
        projects.save(project)
        if n == 0:
            backups = list((ip_file.parent / ".regforge/backup").iterdir())
            assert [b.read_bytes() for b in backups] == [original]
    backups = sorted((ip_file.parent / ".regforge/backup").iterdir())
    assert len(backups) == 20 and all(b.name.startswith("soc_top.reg.yaml.") for b in backups)
    assert "base: 0x015\n" in backups[-1].read_text(encoding="utf-8")


def test_outside_changes_stop_the_save(ip_file):
    project = projects.load(ip_file)
    project.top.base = 0x10
    changed = ip_file.read_text(encoding="utf-8") + "# 다른 사람\n"
    ip_file.write_text(changed, encoding="utf-8")
    os.utime(ip_file, ns=(1, 1))
    with pytest.raises(ChangedOnDisk):
        projects.save(project)
    assert ip_file.read_text(encoding="utf-8") == changed
    assert projects.save(project, force=True)
    project.top.base = 0x20
    assert projects.save(project)  # 강제로 저장한 뒤에는 다시 평소처럼 저장된다


def test_a_deleted_file_counts_as_an_outside_change(ip_file):
    project = projects.load(ip_file)
    project.top.base = 0x10
    ip_file.unlink()
    with pytest.raises(ChangedOnDisk):
        projects.save(project)
    assert projects.save(project, force=True) and ip_file.is_file()


def test_autosave_can_be_recovered(ip_file):
    project = projects.load(ip_file)
    assert autosave.find(project) is None
    project.top.base = 0x10
    autosave.write(project)
    fresh = projects.load(ip_file)
    text = autosave.find(fresh)
    recovered = autosave.recover(fresh, text)
    assert dumps(recovered) == dumps(project)
    assert recovered.history.changes == 1 and recovered.path == project.path
    assert projects.save(recovered)
    autosave.discard(recovered)
    assert autosave.find(projects.load(ip_file)) is None


def test_autosave_equal_to_the_file_is_ignored(ip_file):
    project = projects.load(ip_file)
    autosave.write(project)
    assert autosave.find(project) is None


def test_diff_shows_where_each_change_is(ip_file):
    project = projects.load(ip_file)
    regs = project.maps["uart_map"].registers
    regs[0].fields[0].reset = 0
    del regs[1]
    project.top.base = 0
    lines = diff_lines(project.saved_text, dumps(project))
    assert lines[:3] == ["최상위", "- base: 0x4000_0000", "+ base: 0x000"]
    assert "uart_map · CTRL" in lines and "uart_map · STATUS" in lines
    assert any(x.startswith("- ") and "EN:" in x and "0x1" in x for x in lines)
    assert sum(x.startswith("+ ") for x in lines) == 2
    assert diff_lines("a\n", "a\n") == []
