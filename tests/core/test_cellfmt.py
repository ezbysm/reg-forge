"""레지스터 맵 포맷 문서(spreadsheet-column-reference.md)와 셀 파서가 같은지 확인한다."""

import re
from pathlib import Path

import pytest

from regforge.core import cellfmt

DOC = (Path(__file__).parents[2] / "spreadsheet-column-reference.md").read_text(encoding="utf-8")


def _documented_examples():
    """2장 표의 '입력 예' 칸을 (라벨, 값)으로 모은다."""
    chapter = DOC[DOC.index("\n## 2. ") : DOC.index("\n## 3. ")]
    found = []
    for line in chapter.splitlines():
        cells = [c.strip() for c in line.strip("|").split(" | ")]
        label = re.fullmatch(r"`([^`]+)`", cells[0].strip("| "))
        if label and len(cells) == 5:
            found += [(label[1], example) for example in re.findall(r"`([^`]+)`", cells[2])]
    return found


EXAMPLES = _documented_examples()


def test_examples_cover_all_seventeen_columns():
    assert len({label for label, _ in EXAMPLES}) == 17


@pytest.mark.parametrize(("label", "text"), EXAMPLES)
def test_documented_example_parses(label, text):
    assert cellfmt.parse_cell(label, text) is not None


def _reference_parser():
    code = re.search(r"```python\n(.*?)```", DOC, re.S)[1]
    namespace = {}
    exec(compile(code, "spreadsheet-column-reference.md", "exec"), namespace)
    return namespace["parse_cell"]


CORPUS = [
    "",
    "  ",
    "0",
    "1",
    "12",
    "0x3c",
    "0X3C",
    "0b11",
    "8'hFF",
    "4'hFF",
    "3c",
    "[7:0]",
    "7:0",
    "[0]",
    "0:7",
    "true",
    "FALSE",
    "calculate",
    "RW",
    "w1c",
    "R/W",
    "port:",
    "PORT: a",
    "port:a",
    "port activelow:",
    "port activelow: a",
    "field: r.f",
    "field: key",
    "field: a.b.c",
    "field activelow: r.f",
    "number: 0",
    "number: 4'hF",
    "number:",
    "port: a[1:0]",
    "port:a[3]",
    "port: a[0:1]",
    "port: a[x]",
    "port: [1:0]",
    "port: a [1:0]",
    "port activelow: a[2]",
    "port: a[1:0], port: b[2:0]",
    "PORT:a[1:0] ,port : b[0][2:0]",
    "port: a[1:0], b[2:0]",
    "port: a[1:0],",
    "port: a[1:0] port: b[2:0]",
    "port: a[0]",
    "port: a[0][2:0]",
    "port: a[1][0]",
    "port:a[1][0][2:0]",
    "port: a[1][x]",
    "port: a[1][0:2]",
    "port: a[0] [1]",
    "port activelow: a[1][2]",
    "port: a[1][0][2:0], port: b[1:0]",
    "port: a[1:0][2:0]",
    "port: a[0][2]",
    "port: ovr[4:0]",
    "ctrl",
    "1ctrl",
    "key[127:96]",
    "test[3][4]",
    "test[3:0][4:0]",
    "test[3][4:0]",
    "test[",
    "register",
    "status",
    "한글 설명",
]


@pytest.mark.parametrize("label", sorted({label for label, _ in EXAMPLES}) + ["MY_ATTR"])
def test_agrees_with_reference_parser(label):
    reference = _reference_parser()

    def outcome(parser, *args):
        try:
            return parser(*args)
        except ValueError:
            return "ValueError"

    for text in CORPUS:
        for row_type in (None, "register", "configuration"):
            args = (label, text, row_type)
            assert outcome(cellfmt.parse_cell, *args) == outcome(reference, *args), args


def test_every_selector_has_its_own_port_prefix():
    parsed = cellfmt.parse_cell("Mux Selection", "port: a[1:0], port: b[0][2:0]")
    assert parsed == (("a", (), (1, 0)), ("b", (0,), (2, 0)))
    for text in ("port: a[1:0], b[0][2:0]", "a[1:0], port: b[2:0]", "port: a[1:0],"):
        with pytest.raises(ValueError):
            cellfmt.parse_cell("Mux Selection", text)
