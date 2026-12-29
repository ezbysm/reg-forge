import re
from pathlib import Path

import pytest

from regforge.core import attrs

SPEC = (Path(__file__).parents[2] / "regforge-tui-spec.html").read_text(encoding="utf-8")


def _table(section, next_section):
    part = SPEC[SPEC.index(f'id="{section}"') : SPEC.index(f'id="{next_section}"')]
    rows = re.findall(r"<tr>(.*?)</tr>", part, re.S)
    cells = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) for row in rows]
    return [[re.sub(r"<[^>]+>", "", c).strip() for c in row] for row in cells if row]


def test_builtin_attributes_match_spec_table():
    expected = [(row[0], row[1]) for row in _table("s5-2", "s5-3")]
    assert len(expected) == 25
    assert [(a.key, a.levels) for a in attrs.BUILTIN] == expected


def test_sheet_labels_match_spec_table():
    expected = {row[1]: row[0] for row in _table("s5-6", "s6")}
    assert len(expected) == 17
    assert {a.key: a.label for a in attrs.BUILTIN if a.label} == expected


def test_sw_choices_are_the_25_uvm_names():
    assert len(attrs.SW_VALUES) == 25
    assert "W1C" in attrs.SW_VALUES and "R/W" not in attrs.SW_VALUES


def test_registry_adds_user_columns_after_builtins():
    registry = attrs.Registry(
        [attrs.AttrDef("SAFETY", "SAFETY", None, "RF", "bool", 6, "사용자", builtin=False)]
    )
    assert registry["SAFETY"].type == "bool"
    assert registry.keys()[-1] == "SAFETY"
    assert "FOO" not in registry


def test_registry_rejects_redefining_a_builtin():
    with pytest.raises(ValueError, match="SW"):
        attrs.Registry([attrs.AttrDef("SW", "SW", None, "F", "text", 6, "사용자")])
