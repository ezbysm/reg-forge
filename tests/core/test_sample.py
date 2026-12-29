from regforge.core.io_yaml import dumps, loads
from regforge.core.sample import make_sample
from regforge.core.tree import all_open, build_rows
from regforge.core.validate import validate


def test_default_sample_matches_the_spec():
    project = make_sample()
    usage = project.usage()
    assert sum(usage[n] * len(m.registers) for n, m in project.maps.items()) == 5880
    assert sum(len(m.registers) for m in project.maps.values()) == 2901
    assert 19_000 < len(build_rows(project, all_open(project))) < 21_000
    issues = validate(project)
    assert ([i.id for i in issues.all], issues.warnings) == (["E-REG-DUP-ADDR"] * 2, 0)
    assert {i.name for i in project.top.instances} >= {"uart3", "ddrc0", "ddrc1", "usb_ep"}


def test_sample_is_always_the_same_and_loads_back():
    text = dumps(make_sample(1900))
    assert text == dumps(make_sample(1900))
    assert dumps(loads(text)) == text


def test_register_count_is_adjustable():
    project = make_sample(2000)
    assert len(project.maps["ddrc_map"].registers) == 60
