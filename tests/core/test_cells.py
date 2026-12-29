from helpers import fields_ip, row, small_session

from regforge.core.cells import cell
from regforge.core.session import Session

s = small_session("uart0", "uart0#CTRL", "uart0#STATUS", "timer", "timer[1]", "dma_ch")


def show(path, key):
    c = cell(s, row(s, path), key)
    return (c.text, c.dim)


def test_addresses_and_offsets():
    assert show("soc_top", "ADDR")[0] == "0x4000_0000"
    assert show("soc_top", "OFF")[0] == "0x4000_0000"
    assert show("uart0", "ADDR")[0] == "0x4001_0000"
    assert show("uart0", "OFF")[0] == "0x0001_0000"
    assert show("uart0#STATUS", "ADDR")[0] == "0x4001_0004"
    assert show("uart0#STATUS", "OFF")[0] == "0x004"
    assert show("timer[1]", "OFF") == ("+0x1000", True)
    assert show("dma_ch[3]", "OFF")[0] == "+0x0C0"
    assert show("uart0#CTRL.EN", "ADDR")[0] == ""


def test_instance_columns():
    assert show("uart0", "SIZE")[0] == "4K"
    assert show("dma_ch", "SIZE")[0] == "0x40"
    assert show("soc_top", "SIZE") == ("4G", True)
    assert show("uart0", "DIM")[0] == "" and show("timer", "DIM")[0] == "3"
    assert show("timer", "STRIDE")[0] == "0x1000"
    assert show("uart0", "TYPE") == ("addressmap", True)
    assert show("uart0", "MAP")[0] == "uart_map"


def test_register_summaries_are_dim():
    assert show("uart0#CTRL", "BITS") == ("5/32", True)
    assert show("uart0#CTRL", "SW") == ("RW", True)
    assert show("uart0#CTRL", "W")[0] == "32"
    assert show("uart0#CTRL", "RESET")[0] == "0x0000_0001"
    assert show("uart0#CTRL", "TYPE") == ("register", True)


def test_mixed_access_summary():
    register = row(s, "uart0#STATUS").reg
    register.fields[0].sw = "RW"
    try:
        assert show("uart0#STATUS", "SW") == ("혼합", True)
    finally:
        register.fields[0].sw = "RO"


def test_field_columns():
    assert show("uart0#CTRL.PARITY", "BITS")[0] == "7:6"
    assert show("uart0#CTRL.EN", "BITS")[0] == "0"
    assert show("uart0#CTRL.PARITY", "RESET")[0] == ""
    assert show("uart0#CTRL.EN", "RESET")[0] == "0x1"
    assert show("uart0#CTRL.EN", "TYPE") == ("configuration", True)
    assert show("uart0#STATUS.TX_FULL", "TYPE") == ("status", False)
    assert show("uart0#CTRL.EN", "C_NAME")[0] == "UART_CTRL_EN"
    assert show("uart0#STATUS.TX_FULL", "IN")[0] == "port:"


def test_check_column():
    assert show("soc_top", "CHK")[0] == "E 4 · W 0"
    assert show("timer[1]#LOAD", "CHK")[0] == "E 주소 중복 LOAD_B"
    assert show("uart0", "CHK")[0] == "! 내부 1"
    assert show("uart0#CTRL", "CHK")[0] == ""
    assert show("uart0#FIFO_LVL", "CHK")[0] == "E 필드 1"


def test_values_that_cannot_be_used_are_marked():
    line = 'A: { bits: "x", sw: R/W, type: odd, reset: 0xG }'
    session = Session(fields_ip(line))
    session.open_all()
    last = session.rows[-1]
    for key, text in (("BITS", "x"), ("SW", "R/W"), ("TYPE", "odd"), ("RESET", "0xG")):
        assert cell(session, last, key) == (text, False, True)
    assert cell(session, last, "W").text == "" and not cell(session, last, "NAME").bad
