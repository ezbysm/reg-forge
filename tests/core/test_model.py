import pytest

from regforge.core.model import Field, Instance, Project, ProjectConfig, Register, RegMap, Top


def make_project():
    ctrl = Register(
        1,
        "CTRL",
        0x0,
        [
            Field("EN", 0, 0, "RW", reset=1),
            Field("MODE", 7, 4, "RW", reset=0xC),
            Field("SPARE", 9, 8, "RW"),
        ],
    )
    ch = RegMap("ch_map", 0x40, [ctrl, Register(2, "RAW", 0x4, [Field("D", 31, 0, "RO")])])
    top = Top(
        "ip0",
        0x4000_0000,
        [
            Instance(3, "one", "ch_map", 0x100),
            Instance(4, "arr", "ch_map", 0x200, dim=8, stride=0x80),
            Instance(5, "tight", "ch_map", 0x800, dim=2),
        ],
    )
    return Project(None, "ip0", top, {"ch_map": ch}, ProjectConfig())


def test_field_width():
    assert Field("MODE", 7, 4, "RW").width == 4


def test_register_reset_combines_fields_and_treats_unset_as_zero():
    assert make_project().maps["ch_map"].registers[0].reset == 0xC1


def test_register_reset_is_unset_when_no_field_has_one():
    assert make_project().maps["ch_map"].registers[1].reset is None


def test_register_reset_masks_values_wider_than_the_field():
    assert Register(1, "R", 0, [Field("A", 4, 0, "RO", reset=0x41)]).reset == 1


def test_used_bits_counts_overlap_once():
    fields = [Field("A", 9, 0, "RW"), Field("B", 15, 8, "RW")]
    assert Register(1, "R", 0, fields).used_bits == 16


def test_addresses_follow_base_instance_stride_and_offset():
    project = make_project()
    one, arr, tight = project.top.instances
    raw = project.maps["ch_map"].registers[1]
    assert project.address(one) == 0x4000_0100
    assert project.address(arr, raw, index=3) == 0x4000_0200 + 3 * 0x80 + 4
    assert project.address(tight, index=1) == 0x4000_0840  # stride 0 = 맵 크기


def test_address_rejects_an_element_that_does_not_exist():
    project = make_project()
    with pytest.raises(IndexError):
        project.address(project.top.instances[1], index=8)


def test_usage_counts_array_elements():
    assert make_project().usage() == {"ch_map": 11}


def test_c_name():
    project = make_project()
    regmap, reg = project.maps["ch_map"], project.maps["ch_map"].registers[0]
    assert project.c_name(regmap, reg) == "CH_CTRL"
    assert project.c_name(regmap, reg, reg.fields[0]) == "CH_CTRL_EN"
    assert project.c_name(regmap, reg, Field("key[63:32]", 31, 0, "RW")) == "CH_CTRL_key_63_32"
