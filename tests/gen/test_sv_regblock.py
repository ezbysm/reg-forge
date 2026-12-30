"""생성한 RTL을 Icarus Verilog로 돌려 동작 규칙(TUI 사양 11.3)을 확인한다."""

import random
import re
import shutil
import subprocess

import pytest
from helpers import fields_ip, rtl_config

from regforge.core.cellfmt import ACCESS
from regforge.core.io_yaml import loads
from regforge.gen import GenError, sv_regblock

needs_simulator = pytest.mark.skipif(not shutil.which("iverilog"), reason="iverilog 없음")


def ports(rtl):
    """포트 이름 → (방향, 폭)."""
    found = {}
    for way, msb, name in re.findall(r"^\s*(input|output) logic (?:\[(\d+):0\] )?(\w+)", rtl, re.M):
        found[name] = (way, int(msb or 0) + 1)
    return found


def shapes(rtl):
    """포트 이름 → (방향, 선언에 적힌 범위)."""
    found = re.findall(r"^\s*(input|output) logic ((?:\[\d+:0\])*) ?(\w+)", rtl, re.M)
    return {name: (way, shape) for way, shape, name in found}


def simulate(tmp_path, project, body, **config):
    project.config.rtl = rtl_config(**config)
    rtl = sv_regblock(project, "m")
    signals = shapes(rtl)
    active = project.config.rtl["reset"]["active"]
    reset, clock = project.config.rtl["reset"]["port"], "pclk"
    on, off = ("1'b0", "1'b1") if active == "low" else ("1'b1", "1'b0")
    declare = "".join(
        f"  logic {w} {n}{' = 0' if d == 'input' else ''};\n" for n, (d, w) in signals.items()
    )
    others = [n for n in signals if n.startswith("clk")]
    toggles = "".join(f"  always #7 {n} = ~{n};\n" for n in others)
    bench = f"""\
`timescale 1ns/1ps
module tb;
{declare}  int errors = 0;
  m_regs dut (.*);
  always #5 {clock} = ~{clock};
{toggles}  task check(input string what, input logic [63:0] got, input logic [63:0] want);
    if (got !== want) begin
      errors++; $display("FAIL %0t %s got=%h want=%h", $time, what, got, want);
    end
  endtask
  task setup(input logic wr, input logic [31:0] a, input logic [31:0] d);
    @(negedge {clock}); psel = 1; penable = 0; pwrite = wr; paddr = a; pwdata = d;
    @(negedge {clock}); penable = 1;
  endtask
  task finish_access; @(negedge {clock}); psel = 0; penable = 0; endtask
  task write(input logic [31:0] a, input logic [31:0] d); setup(1, a, d); finish_access(); endtask
  task read(input logic [31:0] a, input logic [31:0] want);
    setup(0, a, 0); #1 check($sformatf("read %h", a), prdata, want); finish_access();
  endtask
  initial begin
    {reset} = {on}; repeat (3) @(negedge {clock}); {reset} = {off};
{body}
    if (errors == 0) $display("PASS");
    $finish;
  end
endmodule
"""
    (tmp_path / "dut.sv").write_text(rtl, encoding="utf-8")
    (tmp_path / "tb.sv").write_text(bench, encoding="utf-8")
    build = ["iverilog", "-g2012", "-Wall", "-Wno-timescale", "-o", "t", "dut.sv", "tb.sv"]
    made = subprocess.run(build, cwd=tmp_path, capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    ran = subprocess.run(["vvp", "t"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert "PASS" in ran.stdout, ran.stdout[-2000:]


# ---- 25개 접근 타입 ------------------------------------------------------
class Model:
    """레지스터 맵 포맷 4장의 표를 그대로 옮긴 필드 모델."""

    def __init__(self, sw, width, reset):
        self.access, self.ones, self.value = ACCESS[sw], (1 << width) - 1, reset
        self.written = False

    def read(self):
        return self.value if self.access["read"] else 0

    def step(self, write=None, read=False, load=None):
        a, old, w = self.access, self.value, write
        if read and a["read_effect"]:
            self.value = 0 if a["read_effect"] == "clear" else self.ones
        if write is not None and a["write"]:
            allowed = not (a["write_once"] and self.written)
            self.written = True
            if allowed:
                self.value = {
                    "normal": w, "clear": 0, "set": self.ones,
                    "one_clear": old & ~w, "one_set": old | w, "one_toggle": old ^ w,
                    "zero_clear": old & w, "zero_set": old | (~w & self.ones),
                    "zero_toggle": old ^ (~w & self.ones),
                }[a["write_function"]]  # fmt: skip
        if load is not None:
            self.value = load


@needs_simulator
@pytest.mark.parametrize("reset", [{"active": "low", "timing": "async"},
                                   {"active": "high", "timing": "sync"}])  # fmt: skip
def test_every_access_type_against_a_model(tmp_path, reset):
    """임의의 읽기·쓰기에 하드웨어 입력을 섞어 모델과 비교한다. 겹치면 하드웨어가 이긴다."""
    rng = random.Random(5)
    lines, models = [], {}
    for n, sw in enumerate(ACCESS):
        value = rng.randrange(256)
        models[n] = (sw, Model(sw, 8, value))
        lines.append(
            f"      R{n}:\n        offset: 0x{n * 4:03X}\n        fields:\n"
            f'          F: {{ bits: "11:4", sw: {sw}, reset: 0x{value:X}, '
            f'attrs: {{ IN: "port:", LOAD: "port activelow:", OUT: "port:" }} }}\n'
        )
    project = loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        "    size: 0x80\n    registers:\n" + "".join(lines)
    )
    body = [f"    r{n}_f_load_i = 1;" for n in models]
    for _ in range(600):
        n = rng.randrange(len(models))
        _, model = models[n]
        load = rng.randrange(256) if rng.random() < 0.3 else None
        data = rng.getrandbits(32)
        is_write = rng.random() < 0.6
        body.append(f"    setup({int(is_write)}, {n * 4}, 32'h{data:08x});")
        if load is not None:
            body.append(f"    r{n}_f_i = 8'h{load:02x}; r{n}_f_load_i = 0;")
        if not is_write:
            want = model.read() << 4
            body.append(f'    #1 check("read R{n}", prdata, 32\'h{want:08x});')
        body.append(f"    finish_access(); r{n}_f_load_i = 1;")
        model.step((data >> 4) & 255 if is_write else None, not is_write, load)
        body.append(f'    check("out R{n} {models[n][0]}", r{n}_f_o, 8\'h{model.value:02x});')
    config = {"port": "rst_n" if reset["active"] == "low" else "rst"} | reset
    simulate(tmp_path, project, "\n".join(body), reset=config)


# ---- 충돌, 나눠 적은 필드, 상수 ------------------------------------------
@needs_simulator
def test_hardware_wins_over_a_software_write(tmp_path):
    project = fields_ip(
        'A: { bits: "7:0", sw: RW, reset: 0x1, '
        'attrs: { IN: "port:", LOAD: "port:", OUT: "port:" } }'
    )
    simulate(tmp_path, project, """\
    check("reset", r_a_o, 1);
    write(0, 8'h55); check("write", r_a_o, 8'h55);
    setup(1, 0, 8'h66); r_a_i = 8'h77; r_a_load_i = 1; finish_access(); r_a_load_i = 0;
    check("hardware wins", r_a_o, 8'h77);
    read(0, 32'h77);""")  # fmt: skip


@needs_simulator
def test_wide_field_has_one_port_and_can_be_referenced(tmp_path):
    project = loads("""\
ip: chip
base: 0
instances:
  a: { map: m, offset: 0 }
maps:
  m:
    size: 0x20
    registers:
      K0:
        offset: 0
        fields: { "key[31:0]": { bits: "31:0", sw: RW, reset: 0x1, attrs: { OUT: "port:" } } }
      K1:
        offset: 4
        fields: { "key[39:32]": { bits: "7:0", sw: RW, reset: 0x2, attrs: { OUT: "port:" } } }
      S:
        offset: 8
        fields:
          HI: { bits: "7:0", sw: RO, attrs: { IN: "field: S.C2", OUT: "port: seen" } }
          C: { bits: "11:8", type: constant, sw: RO, reset: 0xA }
          N: { bits: "15:12", sw: RO, attrs: { IN: "number: 4'h5" } }
          P: { bits: "16", sw: RW, attrs: { RTZ: true, OUT: "port:" } }
          C2: { bits: "31:24", sw: RW, reset: 0x9 }
""")  # fmt: skip
    simulate(tmp_path, project, """\
    check("whole reset", key_o, 40'h02_00000001);
    write(0, 32'hdeadbeef); write(4, 32'h5a);
    check("whole", key_o, 40'h5a_deadbeef);
    read(8, 32'h0900_5a09);
    setup(1, 8, 32'h0301_0000); finish_access();
    check("pulse", s_p_o, 1);
    @(negedge pclk); check("returns to zero", s_p_o, 0);
    @(negedge pclk); check("reference", seen_o, 8'h03);
    read(32'h1c, 0);""")  # fmt: skip
    assert ports(sv_regblock(project, "m"))["key_o"] == ("output", 40)


ARRAY = [
    f'"t[{n}][{b}]": {{ bits: "{n * 3 + b}", sw: RW, reset: 0x{int((n, b) in ((0, 0), (0, 2)))}, '
    'attrs: { MUX: "%s", OUT: "port:" } }'
    for n in range(3)
    for b in range(3)
]


@needs_simulator
def test_array_output_is_registered_and_holds(tmp_path):
    project = fields_ip(*(x % "port: s[1:0]" for x in ARRAY))
    simulate(tmp_path, project, """\
    check("reset value of index 0", t_o, 3'b101);
    write(0, 9'b110_011_101);
    @(negedge pclk); check("index 0", t_o, 3'b101);
    s_i = 1; #1 check("waits for the clock", t_o, 3'b101);
    @(negedge pclk); check("index 1", t_o, 3'b011);
    s_i = 3; @(negedge pclk); check("holds when nothing is selected", t_o, 3'b011);
    s_i = 2; @(negedge pclk); check("index 2", t_o, 3'b110);""")  # fmt: skip


@needs_simulator
def test_two_selectors_pick_one_bit(tmp_path):
    project = fields_ip(*(x % "port: a[1:0], port: b[1:0]" for x in ARRAY))
    simulate(tmp_path, project, """\
    check("reset", t_o, 1);
    write(0, 9'b100_000_000);
    @(negedge pclk); check("0,0", t_o, 0);
    a_i = 2; b_i = 2; @(negedge pclk); check("2,2", t_o, 1);
    b_i = 3; @(negedge pclk); check("holds", t_o, 1);""")  # fmt: skip


@needs_simulator
def test_a_mux_without_index_0_starts_from_the_lowest_index(tmp_path):
    lines = [
        f'"t[{n}]": {{ bits: "{n * 3 + 2}:{n * 3}", sw: RW, reset: {n + 2}, '
        'attrs: { MUX: "port: s[2:0]", OUT: "port:" } }'
        for n in (4, 1, 3)
    ]
    simulate(tmp_path, fields_ip(*lines), """\
    check("reset value of index 1", t_o, 3);
    @(negedge pclk); check("0 holds the reset value", t_o, 3);
    s_i = 4; @(negedge pclk); check("index 4", t_o, 6);
    s_i = 0; @(negedge pclk); check("0 holds", t_o, 6);
    s_i = 2; @(negedge pclk); check("2 holds", t_o, 6);
    s_i = 7; @(negedge pclk); check("7 holds", t_o, 6);
    s_i = 1; @(negedge pclk); check("index 1", t_o, 3);""")  # fmt: skip


@needs_simulator
def test_the_first_selector_is_the_upper_part_of_the_lowest_index(tmp_path):
    lines = [
        f'"t[{a}][{b}]": {{ bits: "{n * 3 + 2}:{n * 3}", sw: RW, reset: {n + 1}, '
        'attrs: { MUX: "port: a[1:0], port: b[1:0]", OUT: "port:" } }'
        for n, (a, b) in enumerate([(1, 0), (0, 2), (2, 1)])
    ]
    simulate(tmp_path, fields_ip(*lines), """\
    check("reset value of 0,2", t_o, 2);
    @(negedge pclk); check("0,0 holds", t_o, 2);
    a_i = 1; @(negedge pclk); check("1,0", t_o, 1);
    b_i = 1; @(negedge pclk); check("1,1 holds", t_o, 1);""")  # fmt: skip


@needs_simulator
def test_override_changes_only_the_output(tmp_path):
    override = ', OVR_EN: "port: ov_en", OVR_VAL: "port: ov"'
    project = fields_ip(
        *(x.replace(' } }', f'{override} }} }}') % "port: s[1:0]" for x in ARRAY),
        'P: { bits: "19:16", sw: RW, reset: 0x3, attrs: { OUT: "port:", OVR_EN: "field: R.E", '
        'OVR_VAL: "field: R.V" } }',
        'E: { bits: "20", sw: RW }',
        'V: { bits: "27:24", sw: RW, reset: 0xC }',
    )  # fmt: skip
    simulate(tmp_path, project, """\
    ov_i = 3'b010; ov_en_i = 1; #1 check("no clock needed", t_o, 3'b010);
    read(0, 32'h0c03_0005);
    ov_en_i = 0; #1 check("released", t_o, 3'b101);
    check("plain", r_p_o, 3);
    write(0, 32'h0c13_0005); check("field override", r_p_o, 4'hc);
    read(0, 32'h0c13_0005);""")  # fmt: skip


@needs_simulator
def test_other_clock_domain_is_synchronised(tmp_path):
    project = fields_ip(
        'A: { bits: "3:0", sw: RW, attrs: { OUT: "port:", CLK: "port: clk_core" } }',
        'B: { bits: "7:4", sw: RO, attrs: { IN: "port:", CLK: "port: clk_core" } }',
    )
    simulate(tmp_path, project, """\
    write(0, 4'h9); #1;
    check("not yet", r_a_o, 0);
    repeat (3) @(posedge clk_core_i); #1 check("crossed", r_a_o, 4'h9);
    r_b_i = 4'h6; repeat (4) @(negedge pclk);
    read(0, 32'h69);""")  # fmt: skip


@needs_simulator
def test_short_references_mean_the_field_of_the_same_register(tmp_path):
    override = 'OVR_EN: "field: B", OVR_VAL: "field: V"'

    def register(name, offset):
        return f"""\
      {name}:
        offset: {offset}
        fields:
          A: {{ bits: "0", sw: RO, attrs: {{ IN: "field: B" }} }}
          B: {{ bits: "1", sw: RW }}
          P: {{ bits: "5:4", sw: RW, attrs: {{ OUT: "port:", {override} }} }}
          V: {{ bits: "9:8", sw: RW, reset: 0x2 }}
"""

    project = loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        "    size: 0x20\n    registers:\n" + register("R", 0) + register("S", 4)
    )
    simulate(tmp_path, project, """\
    write(0, 32'h212); @(negedge pclk);
    read(0, 32'h213); read(4, 32'h200);
    check("overridden", r_p_o, 2); check("the other one", s_p_o, 0);
    write(4, 32'h122); write(0, 32'h210); @(negedge pclk);
    read(0, 32'h210); read(4, 32'h123);
    check("back", r_p_o, 1); check("overridden 2", s_p_o, 1);""")  # fmt: skip


@needs_simulator
def test_a_synchronised_active_low_load_stays_off_after_reset(tmp_path):
    attrs = 'IN: "port: d", LOAD: "port%s: ld", OUT: "port:", CLK: "port: clk_core"'
    project = fields_ip(
        f'A: {{ bits: "3:0", sw: RW, reset: 0x5, attrs: {{ {attrs % " activelow"} }} }}',
        f'B: {{ bits: "7:4", sw: RW, reset: 0x6, attrs: {{ {attrs % ""} }} }}',
    )
    simulate(tmp_path, project, """\
    rst_n = 0; ld_i = 1; d_i = 4'h0; repeat (5) @(negedge pclk);
    rst_n = 1; repeat (5) @(negedge pclk);
    read(0, 32'h05);
    d_i = 4'h9; repeat (5) @(negedge pclk); ld_i = 0; repeat (5) @(negedge pclk);
    read(0, 32'h99);""")  # fmt: skip


# ---- 비트 구간을 적은 포트 -----------------------------------------------
SHARED = [
    'A: { bits: "3:0", sw: RW, reset: 0x5, attrs: { IN: "port: d[7:4]", LOAD: "port: go[1]", '
    'OUT: "port: q[3:0]" } }',
    'B: { bits: "7:4", sw: RW, reset: 0xA, attrs: { IN: "port: d[3:0]", '
    'LOAD: "port activelow: go[0]", OUT: "port: q[8:5]" } }',
    'C: { bits: "8", sw: RW, attrs: { OUT: "port: q[4]", OVR_EN: "port: oe[0]", '
    'OVR_VAL: "port: ov[0]" } }',
    'D: { bits: "17:16", sw: RO, attrs: { IN: "port: d[5:4]" } }',
]


@needs_simulator
@pytest.mark.parametrize("clock", ["", ', CLK: "port: clk_core"'])
def test_port_ranges_are_merged_into_one_port(tmp_path, clock):
    project = fields_ip(*(line.replace(" } }", f"{clock} }} }}") for line in SHARED))
    wait = "repeat (4) @(negedge pclk); repeat (4) @(posedge clk_core_i); #1;" if clock else "#1;"
    simulate(tmp_path, project, f"""\
    go_i = 2'b01; d_i = 8'h00; repeat (4) @(negedge pclk);
    write(0, 32'h1a5); {wait} check("written", q_o, 9'b1010_1_0101);
    d_i = 8'h3c; go_i = 2'b11; repeat (4) @(negedge pclk); go_i = 2'b01; {wait}
    check("A loads d[7:4]", q_o, 9'b1010_1_0011);
    go_i = 2'b00; repeat (4) @(negedge pclk); go_i = 2'b01; {wait}
    check("B loads d[3:0]", q_o, 9'b1100_1_0011);
    read(0, 32'h3_01c3);
    oe_i = 1; ov_i = 0; {wait} check("override", q_o, 9'b1100_0_0011);""")  # fmt: skip
    found = shapes(sv_regblock(project, "m"))
    assert found["q_o"] == ("output", "[8:0]") and found["d_i"] == ("input", "[7:0]")
    assert found["go_i"] == ("input", "[1:0]") and found["ov_i"] == ("input", "")


@needs_simulator
def test_arrays_can_take_a_part_of_a_port(tmp_path):
    project = fields_ip(
        '"t[0]": { bits: "2:0", sw: RW, attrs: { IN: "port: d[6:1]", LOAD: "port: go", '
        'OUT: "port: q[6:1]" } }',
        '"t[1]": { bits: "5:3", sw: RW, attrs: { IN: "port: d[6:1]", LOAD: "port: go", '
        'OUT: "port: q[6:1]" } }',
        'A: { bits: "8", sw: RW, attrs: { IN: "port: d[0]", LOAD: "port: go", '
        'OUT: "port: q[0]" } }',
    )
    simulate(tmp_path, project, """\
    write(0, 32'h115); check("written", q_o, 7'b010_101_1);
    d_i = 7'b110_001_0; go_i = 1; @(negedge pclk); go_i = 0;
    check("loaded", q_o, 7'b110_001_0); read(0, 32'h31);""")  # fmt: skip


@needs_simulator
@pytest.mark.parametrize("clock", ["", ', CLK: "port: clk_core"'])
def test_port_numbers_make_one_array_port(tmp_path, clock):
    """i_store[0], i_store[1], i_store[2]는 i_store[2:0][7:0] 하나다."""
    project = fields_ip(*(
        f'{name}: {{ bits: "{n * 8 + 7}:{n * 8}", sw: RW, reset: {n + 1:#x}, attrs: {{ '
        f'IN: "port: i_store[{n}]{tail}", LOAD: "port: go[{n}]", OUT: "port: q[{2 - n}]", '
        f'OVR_EN: "port: oe", OVR_VAL: "port: ov[{n}]"{clock} }} }}'
        for n, (name, tail) in enumerate((("LOW", ""), ("MID", "[7:0]"), ("TOP", "")))
    ))  # fmt: skip
    wait = "repeat (5) @(negedge pclk); repeat (4) @(posedge clk_core_i); #1;" if clock else "#1;"
    simulate(
        tmp_path,
        project,
        f"""\
    {wait} check("reset", q_o, 24'h010203);
    i_store_i[0] = 8'h11; i_store_i[1] = 8'h22; i_store_i[2] = 8'h33;
    go_i = 3'b101; repeat (5) @(negedge pclk); {wait} go_i = 0; repeat (5) @(negedge pclk);
    read(0, 32'h330211); check("loaded", q_o, 24'h110233);
    check("element", q_o[2], 8'h11);
    ov_i = 24'hc0b0a0; oe_i = 1; {wait} check("override", q_o, 24'ha0b0c0);""",
    )
    found = shapes(sv_regblock(project, "m"))
    assert found["i_store_i"] == ("input", "[2:0][7:0]")
    assert found["q_o"] == ("output", "[2:0][7:0]") and found["ov_i"] == ("input", "[2:0][7:0]")


@needs_simulator
def test_port_arrays_may_have_more_numbers_and_split_elements(tmp_path):
    project = fields_ip(
        *(
            f'F{n}: {{ bits: "{n * 3 + 2}:{n * 3}", sw: RW, reset: {n + 1}, '
            f'attrs: {{ OUT: "port: q[{n // 2}][{n % 2}]" }} }}'
            for n in range(4)
        ),
        'A: { bits: "19:16", sw: RO, attrs: { IN: "port: d[1][7:4]" } }',
        'B: { bits: "23:20", sw: RO, attrs: { IN: "port: d[1][3:0]" } }',
        'C: { bits: "31:24", sw: RO, attrs: { IN: "port: d[0]" } }',
        'D: { bits: "14", sw: RO, attrs: { IN: "port: s[1][0]" } }',
        'E: { bits: "15", sw: RO, attrs: { IN: "port: s[0][0]" } }',
    )
    simulate(tmp_path, project, """\
    check("numbers", q_o, 12'b100_011_010_001); check("one", q_o[1][0], 3);
    d_i[0] = 8'hab; d_i[1] = 8'hcd; s_i[1] = 1; s_i[0] = 0; @(negedge pclk); #1;
    read(0, 32'habdc_48d1);""")  # fmt: skip
    found = shapes(sv_regblock(project, "m"))
    assert found["q_o"] == ("output", "[1:0][1:0][2:0]") and found["d_i"] == ("input", "[1:0][7:0]")


@needs_simulator
def test_whole_groups_can_be_elements_of_a_port(tmp_path):
    def group(name, at, element):
        attrs = f'IN: "port: d[{element}]", LOAD: "port: go", OUT: "port: q[{element}]"'
        return [f'"{name}[{n}]": {{ bits: "{at + n * 3 + 2}:{at + n * 3}", sw: RW, '
                f"attrs: {{ {attrs} }} }}" for n in range(2)]  # fmt: skip

    project = fields_ip(*group("a", 0, 1), *group("b", 6, 0))
    simulate(tmp_path, project, """\
    write(0, 32'b110_101_010_001); check("written", q_o, 12'b010_001_110_101);
    d_i[1] = 6'b111_000; d_i[0] = 6'b001_100; go_i = 1; @(negedge pclk); go_i = 0;
    read(0, 32'b001_100_111_000);""")  # fmt: skip
    assert shapes(sv_regblock(project, "m"))["d_i"] == ("input", "[1:0][5:0]")


def pieces(low, high):
    """test[31:0]은 레지스터 A에, test[47:32]는 B에 있다."""
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        "    size: 0x20\n    registers:\n"
        '      A: { offset: 0, fields: { "test[31:0]": { bits: "31:0", sw: RW, '
        f"reset: 0x1, attrs: {{ {low} }} }} }} }}\n"
        '      B: { offset: 4, fields: { "test[47:32]": { bits: "15:0", sw: RW, '
        f"reset: 0x2, attrs: {{ {high} }} }} }} }}\n"
    )


@needs_simulator
def test_pieces_take_their_own_part_of_the_input(tmp_path):
    project = pieces('IN: "port: in[31:0]", LOAD: "port: ld[0]", OUT: "port:"',
                     'IN: "port: in[47:32]", LOAD: "port: ld[1]", OUT: "port:"')  # fmt: skip
    simulate(tmp_path, project, """\
    in_i = 48'habcd_12345678; ld_i = 2'b01; @(negedge pclk); ld_i = 0;
    check("low", test_o, 48'h0002_12345678);
    ld_i = 2'b10; @(negedge pclk); ld_i = 0; check("high", test_o, 48'habcd_12345678);
    read(0, 32'h12345678); read(4, 32'habcd);""")  # fmt: skip
    assert shapes(sv_regblock(project, "m"))["in_i"] == ("input", "[47:0]")


@needs_simulator
@pytest.mark.parametrize("clock", ["", ', CLK: "port: clk_core"'])
def test_pieces_may_be_swapped_and_overridden(tmp_path, clock):
    both = f', LOAD: "port: ld", OVR_EN: "port: oe", OVR_VAL: "port: ov"{clock}'
    project = pieces(f'IN: "port: in[47:16]", OUT: "port: out[47:16]"{both}',
                     f'IN: "port: in[15:0]", OUT: "port: out[15:0]"{both}')  # fmt: skip
    wait = "repeat (5) @(negedge pclk); repeat (4) @(posedge clk_core_i); #1;" if clock else ""
    simulate(tmp_path, project, f"""\
    in_i = 48'h12345678_abcd; ld_i = 1; @(negedge pclk); {wait} ld_i = 0; @(negedge pclk); {wait}
    read(0, 32'h12345678); read(4, 32'habcd); check("out", out_o, 48'h12345678_abcd);
    ov_i = 48'h1111_22222222; oe_i = 1; #1
    check("override", out_o, 48'h22222222_1111);""")  # fmt: skip


def test_pieces_on_separate_ports_have_their_own_width():
    project = pieces('IN: "port: a", LOAD: "port: ld", OUT: "port: x"',
                     'IN: "port: b", LOAD: "port: ld", OUT: "port: y"')  # fmt: skip
    project.config.rtl = rtl_config()
    found = shapes(sv_regblock(project, "m"))
    assert found["a_i"] == ("input", "[31:0]") and found["x_o"] == ("output", "[31:0]")
    assert found["b_i"] == ("input", "[15:0]") and found["y_o"] == ("output", "[15:0]")


def test_a_one_bit_group_connects_to_a_plain_port():
    project = fields_ip('"k[0]": { bits: "0", sw: RO, attrs: { IN: "port:" } }')
    project.config.rtl = rtl_config()
    rtl = sv_regblock(project, "m")
    assert shapes(rtl)["k_i"] == ("input", "") and "k_i[" not in rtl


@needs_simulator
def test_an_override_reaches_a_field_of_another_register_by_name(tmp_path):
    project = loads("""\
ip: chip
base: 0
instances:
  a: { map: m, offset: 0 }
maps:
  m:
    size: 0x20
    registers:
      R:
        offset: 0
        fields:
          P:
            bits: "1:0"
            sw: RW
            reset: 0x1
            attrs: { OUT: "port:", OVR_EN: "field: DBG_EN", OVR_VAL: "field: DBG_VAL" }
      S:
        offset: 4
        fields:
          DBG_EN: { bits: "0", sw: RW, reset: 0x0 }
          DBG_VAL: { bits: "5:4", sw: RW, reset: 0x2 }
""")
    simulate(tmp_path, project, """\
    check("own value", r_p_o, 1);
    write(4, 32'h21); @(negedge pclk);
    check("overridden", r_p_o, 2); read(0, 32'h1);
    write(4, 32'h31); @(negedge pclk); check("follows", r_p_o, 3);
    write(4, 32'h30); @(negedge pclk); check("back", r_p_o, 1);""")  # fmt: skip


# ---- 여러 비트짜리 배열 --------------------------------------------------
def gear(attrs, resets=(0x5, 0x2)):
    """3비트 필드 tx_gear[0]은 레지스터 A에, tx_gear[1]은 B에 있다."""
    regs = "".join(
        f"      {name}:\n        offset: {n * 4}\n        fields:\n"
        f'          "tx_gear[{n}]": {{ bits: "{n + 2}:{n}", sw: RW, reset: {resets[n]}, '
        f"attrs: {{ {attrs} }} }}\n"
        for n, name in enumerate("AB")
    )
    regs += "      C:\n        offset: 8\n        fields:\n"
    regs += '          SEEN: { bits: "5:0", sw: RO, attrs: { IN: "field: tx_gear" } }\n'
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        f"    size: 0x20\n    registers:\n{regs}"
    )


def declared(project, **config):
    project.config.rtl = rtl_config(**config)
    return re.findall(r"^  ((?:input|output) logic .*tx_gear\w*|.* ov\w*),?$",
                      sv_regblock(project, "m"), re.M)  # fmt: skip


def test_an_array_has_one_two_dimensional_port():
    assert declared(gear('OUT: "port:"')) == ["output logic [1:0][2:0] tx_gear_o"]
    assert declared(gear('IN: "port:", LOAD: "port:"')) == [
        "input logic [1:0][2:0] tx_gear_i", "input logic tx_gear_load_i",
    ]  # fmt: skip
    assert declared(
        fields_ip('"tx_gear[0]": { bits: "2:0", sw: RW, attrs: { OUT: "port:" } }')
    ) == ["output logic [0:0][2:0] tx_gear_o"]
    one_bit = [f'"tx_gear[{n}]": {{ bits: "{n}", sw: RW, attrs: {{ OUT: "port:" }} }}'
               for n in range(2)]  # fmt: skip
    assert declared(fields_ip(*one_bit)) == ["output logic [1:0] tx_gear_o"]


@needs_simulator
def test_each_element_of_an_array_port_is_one_field(tmp_path):
    project = gear('IN: "port:", LOAD: "port:", OUT: "port:"')
    simulate(tmp_path, project, """\
    check("reset 0", tx_gear_o[0], 3'h5); check("reset 1", tx_gear_o[1], 3'h2);
    write(0, 32'h3); check("write 0", tx_gear_o, 6'b010_011);
    write(4, 32'hc); check("write 1", tx_gear_o, 6'b110_011);
    @(negedge pclk); read(8, 32'b110_011);
    tx_gear_i = 6'b100_001; tx_gear_load_i = 1; @(negedge pclk); tx_gear_load_i = 0;
    check("load", tx_gear_o, 6'b100_001);
    read(0, 32'h1); read(4, 32'h8);""")  # fmt: skip


@needs_simulator
def test_array_ports_cross_clocks_and_can_be_overridden(tmp_path):
    project = gear('IN: "port:", LOAD: "port:", OUT: "port:", CLK: "port: clk_core", '
                   'OVR_EN: "port: ov_en", OVR_VAL: "port: ov"')  # fmt: skip
    assert "input logic [1:0][2:0] ov_i" in declared(project)
    simulate(tmp_path, project, """\
    tx_gear_i = 6'b011_100; tx_gear_load_i = 1; repeat (6) @(negedge pclk);
    read(0, 32'h4); read(4, 32'h6);
    repeat (3) @(posedge clk_core_i); #1 check("crossed", tx_gear_o, 6'b011_100);
    ov_i = 6'b111_000; ov_en_i = 1; repeat (3) @(posedge clk_core_i);
    #1 check("override", tx_gear_o, 6'b111_000);""")  # fmt: skip


def cube(attrs, tail=""):
    """2비트 필드 t[a][b][c] 여덟 개. t[0]은 레지스터 A에, t[1]은 B에 있다. 리셋 값은 c + 1."""
    regs = "".join(
        f"      {name}:\n        offset: {a * 4}\n        fields:\n"
        + "".join(
            f'          "t[{a}][{b}][{c}]{tail}": {{ bits: "{b * 4 + c * 2 + 1}:{b * 4 + c * 2}", '
            f"sw: RW, reset: {c + 1}, attrs: {{ {attrs} }} }}\n"
            for b in range(2)
            for c in range(2)
        )
        for a, name in enumerate("AB")
    )
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        f"    size: 0x20\n    registers:\n{regs}"
    )


@pytest.mark.parametrize("tail", ["", "[1:0]"])
@pytest.mark.parametrize(
    ("mux", "shape"),
    [("", "[1:0][1:0][1:0][1:0]"), ("s[0:0]", "[1:0][1:0][1:0]"),
     ("s[0:0], port: u[0:0]", "[1:0][1:0]"), ("s[0:0], port: u[0:0], port: v[0:0]", "[1:0]")],
)  # fmt: skip
def test_unselected_numbers_become_port_dimensions(tail, mux, shape):
    override = 'OUT: "port:", OVR_EN: "port: oe", OVR_VAL: "port: ov"'
    project = cube(override + (f', MUX: "port: {mux}"' if mux else ""), tail)
    project.config.rtl = rtl_config()
    found = shapes(sv_regblock(project, "m"))
    assert (found["t_o"], found["ov_i"]) == (("output", shape), ("input", shape))


@needs_simulator
def test_a_cube_without_a_mux_connects_every_element(tmp_path):
    simulate(tmp_path, cube('IN: "port:", LOAD: "port:", OUT: "port:"'), """\
    check("reset", t_o, 16'h9999); check("reset 1,0,1", t_o[1][0][1], 2);
    write(4, 8'b11_00_01_10);
    check("1,1,1", t_o[1][1][1], 3); check("1,1,0", t_o[1][1][0], 0);
    check("1,0,1", t_o[1][0][1], 1); check("1,0,0", t_o[1][0][0], 2);
    check("0 kept", t_o[0], 8'h99);
    t_i = 0; t_i[0][1][0] = 3; t_i[1][0][1] = 2; t_load_i = 1; @(negedge pclk); t_load_i = 0;
    read(0, 8'b00_11_00_00); read(4, 8'b00_00_10_00);""")  # fmt: skip


@needs_simulator
def test_a_mux_over_the_last_number_leaves_the_front(tmp_path):
    simulate(tmp_path, cube('OUT: "port:", MUX: "port: s[1:0]"'), """\
    check("reset", t_o, 8'b01_01_01_01);
    write(4, 8'b11_00_01_10); s_i = 1; #1 check("waits", t_o, 8'b01_01_01_01);
    @(negedge pclk); check("1,1", t_o[1][1], 3); check("1,0", t_o[1][0], 1);
    check("0", t_o[0], 4'b10_10);
    s_i = 2; @(negedge pclk); check("holds", t_o, 8'b11_01_10_10);
    s_i = 0; @(negedge pclk); check("back", t_o, 8'b00_10_01_01);""")  # fmt: skip


def two_muxes():
    """3비트 test[레인][번호]. 레인 0은 tx[1]로 네 개, 레인 1은 tx[0]으로 세 개 중에서 고른다."""
    regs = "".join(
        f"      L{lane}:\n        offset: {lane * 4}\n        fields:\n"
        + "".join(
            f'          "test[{lane}][{n}]": {{ bits: "{n * 3 + 2}:{n * 3}", sw: RW, '
            f'reset: {lane * 4 + n}, attrs: {{ OUT: "port:", OVR_EN: "port: oe", '
            f'OVR_VAL: "port: ov", MUX: "port: tx[{1 - lane}][1:0]" }} }}\n'
            for n in range(4 - lane)
        )
        for lane in range(2)
    )
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        f"    size: 0x20\n    registers:\n{regs}"
    )


@needs_simulator
def test_each_leading_number_is_selected_separately(tmp_path):
    project = two_muxes()
    simulate(tmp_path, project, """\
    check("reset 0", test_o[0], 0); check("reset 1", test_o[1], 4);
    tx_i[1] = 3; tx_i[0] = 2; @(negedge pclk);
    check("0,3", test_o[0], 3); check("1,2", test_o[1], 6);
    tx_i[1] = 1; tx_i[0] = 3; @(negedge pclk);
    check("0,1", test_o[0], 1); check("1 holds", test_o[1], 6);
    ov_i[0] = 7; ov_i[1] = 2; oe_i = 1; #1 check("override", test_o, 6'b010_111);""")  # fmt: skip
    found = shapes(sv_regblock(project, "m"))
    assert found["tx_i"] == ("input", "[1:0][1:0]")
    assert found["test_o"] == ("output", "[1:0][2:0]")


GEAR = "".join(
    f"      L{lane}:\n        offset: {lane * 4}\n        fields:\n"
    + "".join(
        f'          "eq{lane}[{n}]": {{ bits: "{n * 4 + 3}:{n * 4}", sw: RW, '
        f"reset: {lane * 5 + n}, "
        f'attrs: {{ OUT: "port:", MUX: "port: gear[{lane}][2:0]" }} }}\n'
        for n in range(5)
    )
    for lane in range(2)
)


def lanes():
    """레인마다 4비트 값 다섯 개. 레인 n은 선택 신호 gear[n][2:0]으로 고른다."""
    return loads(
        "ip: chip\nbase: 0\ninstances:\n  a: { map: m, offset: 0 }\nmaps:\n  m:\n"
        f"    size: 0x20\n    registers:\n{GEAR}"
    )


@needs_simulator
def test_selector_elements_share_one_input_port(tmp_path):
    simulate(tmp_path, lanes(), """\
    check("reset 0", eq0_o, 0); check("reset 1", eq1_o, 5);
    gear_i[0] = 3; gear_i[1] = 1; @(negedge pclk);
    check("lane 0", eq0_o, 3); check("lane 1", eq1_o, 6);
    gear_i[1] = 4; @(negedge pclk); check("lane 0 kept", eq0_o, 3); check("1,4", eq1_o, 9);
    gear_i = 6'b010_111; @(negedge pclk); check("holds", eq0_o, 3); check("1,2", eq1_o, 7);
    write(4, 32'h00c00); @(negedge pclk); check("written", eq1_o, 4'hc);""")  # fmt: skip
    found = shapes(sv_regblock(lanes_with_config(), "m"))
    assert {n: s for n, s in found.items() if "gear" in n} == {"gear_i": ("input", "[1:0][2:0]")}


def lanes_with_config():
    project = lanes()
    project.config.rtl = rtl_config()
    return project


@needs_simulator
def test_two_elements_can_select_two_numbers(tmp_path):
    names = [(a, b) for a in range(2) for b in range(3)]
    project = fields_ip(*(
        f'"t[{a}][{b}]": {{ bits: "{n * 4 + 3}:{n * 4}", sw: RW, reset: {n + 1}, '
        'attrs: { OUT: "port:", MUX: "port: s[1][1:0], port: s[0][1:0]" } }'
        for n, (a, b) in enumerate(names)
    ))  # fmt: skip
    simulate(tmp_path, project, """\
    s_i[1] = 1; s_i[0] = 2; @(negedge pclk); check("1,2", t_o, 6);
    s_i[1] = 0; @(negedge pclk); check("0,2", t_o, 3);
    s_i[0] = 1; @(negedge pclk); check("0,1", t_o, 2);""")  # fmt: skip


@needs_simulator
def test_a_constant_input_is_split_over_the_array(tmp_path):
    simulate(
        tmp_path,
        gear('IN: "number: 6\'b101011"'),
        """\
    @(negedge pclk); read(0, 32'h3); read(4, 32'ha);""",
    )


# ---- 이름과 오류 ---------------------------------------------------------
def test_port_names_follow_the_config():
    project = fields_ip(
        'A: { bits: "0", sw: RW, attrs: { IN: "port: Data", LOAD: "port:", OUT: "port:" } }'
    )
    project.config.rtl = rtl_config(
        input_affix={"prefix": "i_", "suffix": ""}, output_affix={"prefix": "o_", "suffix": ""},
        port_name="{name_lower}",
    )  # fmt: skip
    names = set(ports(sv_regblock(project, "m")))
    assert {"i_Data", "i_a_load", "o_a"} <= names


def test_only_written_ports_exist():
    project = fields_ip('A: { bits: "0", sw: RW }')
    project.config.rtl = rtl_config()
    assert set(ports(sv_regblock(project, "m"))) == {
        "pclk", "rst_n", "psel", "penable", "pwrite", "paddr", "pwdata", "prdata", "pready",
        "pslverr",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("lines", "config", "reason"),
    [
        (['A: { bits: "0", sw: RW }'], None, "rtl"),
        (['A: { bits: "0", sw: RW }'], {"bus": {"protocol": "axi"}}, "axi"),
        (['A: { bits: "0", sw: RO, attrs: { IN: "number: 2" } }'], {}, "폭"),
        (['A: { bits: "1:0", sw: RO, attrs: { IN: "field: R.B" } }', 'B: { bits: "4", sw: RW }'],
         {}, "폭"),
        (['A: { bits: "0", sw: RW, attrs: { OUT: "port: x" } }',
          'B: { bits: "1", sw: RW, attrs: { OUT: "port: x" } }'], {}, "x_o"),
        (['A: { bits: "0", sw: RW, attrs: { CLK: "port: c", OUT: "port:" } }'], {"sync": None},
         "sync"),
        ([x % "port: s[0:0]" for x in ARRAY], {}, "s"),
        (['"k[0][1:0]": { bits: "1:0", sw: RO, attrs: { IN: "port:" } }',
          '"k[1:0]": { bits: "3:2", sw: RO, attrs: { IN: "port:" } }'], {}, "대괄호 수"),
        (['A: { bits: "0", sw: RW, attrs: { OUT: "port: x[1]" } }'], {}, "비트 구간"),
        ([f'"k[{n}]": {{ bits: "{n}", sw: RW, attrs: {{ OUT: "port:", MUX: "port: s[1][0:0]" }} }}'
          for n in range(2)], {}, "선택 신호"),
    ],
)  # fmt: skip
def test_impossible_requests_are_errors(lines, config, reason):
    project = fields_ip(*lines)
    project.config.rtl = {} if config is None else rtl_config(**config)
    with pytest.raises(GenError, match=reason):
        sv_regblock(project, "m")
