import re

from helpers import SMALL, fields_ip, rtl_config

from regforge.core import project as projects
from regforge.gen import sv_regblock, uvm_ral


def test_fields_are_configured_from_the_attributes():
    project = fields_ip(
        'A: { bits: "7:4", sw: W1SRC, reset: 0x3 }',
        'B: { bits: "0", type: status, sw: RO, attrs: { IN: "port:" } }',
        'C: { bits: "1", sw: RO, attrs: { VOL: false, IN: "port:" } }',
    )
    text = uvm_ral(project)
    calls = dict(re.findall(r"(\w+)\.configure\(this, (.+)\);", text))
    assert calls["A"] == '4, 4, "W1SRC", 0, 32\'h3, 1, 1, 0'
    assert calls["B"] == '1, 0, "RO", 1, 32\'h0, 0, 1, 0'
    assert calls["C"].split(", ")[3] == "0"


def test_blocks_registers_and_backdoor_paths():
    text = uvm_ral(projects.load(SMALL))
    assert "class uart_map_CTRL_reg extends uvm_reg;" in text
    assert "class uart_map_block extends uvm_reg_block;" in text
    assert "class soc_top_block extends uvm_reg_block;" in text
    assert "rand uart_map_block uart0;" in text and "rand dma_ch_map_block dma_ch[8];" in text
    assert 'add_reg(CTRL, \'h0, "RW")' in text and "'h20040 + i * 'h40" in text
    assert 'add_hdl_path_slice("q_ctrl_parity", 6, 2)' in text
    for opening, closing in (("class ", "endclass"), ("function ", "endfunction")):
        starts = len(re.findall(rf"^\s*(?:virtual )?{opening}", text, re.M))
        assert starts == len(re.findall(rf"^\s*{closing}", text, re.M))


def test_backdoor_names_exist_in_the_generated_rtl():
    project = projects.load(SMALL)
    project.config.rtl = rtl_config()
    project.maps["uart_map"].registers[-1].fields[1].reset = 0  # 일부러 넣은 오류를 고친다
    del project.maps["timer_map"].registers[1]
    paths = re.findall(r'add_hdl_path_slice\("(\w+)"', uvm_ral(project))
    rtl = "".join(sv_regblock(project, name) for name in project.maps)
    assert len(paths) > 20
    assert [p for p in paths if not re.search(rf"^  logic .*\b{p};", rtl, re.M)] == []
