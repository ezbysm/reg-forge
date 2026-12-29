import pytest

from regforge.core import numfmt


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("0x1C", 0x1C),
        ("0x4001_001C", 0x4001001C),
        ("28", 28),
        ("4K", 4096),
        ("64K", 65536),
        ("1M", 1 << 20),
        ("+0x40", 0x40),
        ("-4", -4),
        (" 0 ", 0),
    ],
)
def test_parse_accepts_every_documented_form(text, value):
    assert numfmt.parse(text) == value


@pytest.mark.parametrize("text", ["", "_", "abc", "0x", "0xZZ", "1.5", "0x4K", "--4", "4 K", "٣"])
def test_parse_rejects_anything_else(text):
    with pytest.raises(ValueError, match="숫자가 아님"):
        numfmt.parse(text)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0, "0x000"),
        (0x1C, "0x01C"),
        (0x1000, "0x1000"),
        (0x10000, "0x0001_0000"),
        (0x40010000, "0x4001_0000"),
        (0x1_0000_0000, "0x0001_0000_0000"),
    ],
)
def test_offset_format(value, text):
    assert numfmt.format_offset(value) == text


@pytest.mark.parametrize(
    ("value", "text"), [(0x40, "0x40"), (0x1000, "0x1000"), (0x10000, "0x0001_0000")]
)
def test_size_format_is_not_padded_to_three_digits(value, text):
    assert numfmt.format_size(value) == text


def test_reset_format_has_no_padding():
    assert numfmt.format_reset(0) == "0x0"
    assert numfmt.format_reset(0x3C) == "0x3C"
