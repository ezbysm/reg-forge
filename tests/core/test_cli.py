import json
import shutil

import pytest
from helpers import ERRORS, SMALL

from regforge import cli
from regforge.core import project as projects


def run(capsys, *args):
    code = cli.main([str(a) for a in args])
    out, err = capsys.readouterr()
    return code, out + err


def test_check_fails_on_errors(capsys):
    code, out = run(capsys, "check", SMALL)
    assert code == 1
    assert "uart_map/FIFO_LVL.RX_LVL" in out and "오류 4" in out and "경고 0" in out


def test_check_passes_with_only_warnings(capsys):
    code, out = run(capsys, "check", ERRORS / "W-MAP-POW2.reg.yaml")
    assert code == 0 and "경고 1" in out


def test_check_reports_a_rejected_file_and_continues(capsys):
    code, out = run(capsys, "check", ERRORS / "E-MAP-INST.reg.yaml", ERRORS / "W-MAP-POW2.reg.yaml")
    assert code == 1 and "E-MAP-INST" in out and "W-MAP-POW2" in out


def test_check_json(capsys):
    code, out = run(capsys, "check", SMALL, "--json")
    data = json.loads(out)
    assert code == 1 and len(data) == 4
    assert {"file", "id", "level", "path", "message"} <= data[0].keys()


def test_check_missing_file(capsys):
    code, out = run(capsys, "check", "nope.reg.yaml")
    assert code == 1 and "nope.reg.yaml" in out


def test_check_uses_the_given_config(capsys, tmp_path):
    config = tmp_path / "c.yaml"
    rules = "E-REG-DUP-ADDR E-FLD-OVERLAP E-RESET-WIDTH".split()
    config.write_text("checks: {" + ", ".join(f"{r}: off" for r in rules) + "}", encoding="utf-8")
    assert run(capsys, "check", SMALL, "--config", config)[0] == 0


def test_new_creates_a_file_that_opens(capsys, tmp_path):
    path = tmp_path / "spi.reg.yaml"
    assert run(capsys, "new", path)[0] == 0
    project = projects.load(path)
    assert (project.name, project.top.base, project.maps) == ("spi", 0, {})


def test_new_never_overwrites(capsys, tmp_path):
    path = tmp_path / "soc_top.reg.yaml"
    shutil.copy(SMALL, path)
    code, out = run(capsys, "new", path)
    assert code == 1 and "이미" in out
    assert path.read_bytes() == SMALL.read_bytes()


@pytest.mark.parametrize("name", ["bad.yaml", "1x.reg.yaml"])
def test_new_rejects_bad_names(capsys, tmp_path, name):
    assert run(capsys, "new", tmp_path / name)[0] == 1
    assert list(tmp_path.iterdir()) == []


def test_export_options_choose_columns_and_flatten_names(capsys, tmp_path):
    out = tmp_path / "o.csv"
    code, _ = run(capsys, "export", "csv", SMALL, out, "--cols", "NAME,OUT", "--flat")
    assert code == 0
    assert out.read_text(encoding="utf-8-sig").splitlines()[0] == "Identifier,Output Port"
    code, text = run(capsys, "export", "csv", SMALL, out, "--cols", "NAME,ADDR")
    assert code == 1 and "ADDR" in text
    for option in ("--flat", "--maps"):
        code, text = run(capsys, "export", "html", SMALL, tmp_path / "o.html", option)
        assert code == 1 and "csv" in text and not (tmp_path / "o.html").exists()
    code, _ = run(capsys, "export", "csv", SMALL, out, "--maps", "--cols", "NAME")
    names = out.read_text(encoding="utf-8-sig").splitlines()
    assert code == 0 and names.count("uart_map") == 1 and "uart0" not in names
