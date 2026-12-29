"""가져오기와 내보내기. TUI 사양 11.1, 11.2."""

import csv
import re
from pathlib import Path

import openpyxl
import pytest
from helpers import SMALL

from regforge.core import cellfmt, io_table
from regforge.core import project as projects
from regforge.core.io_table import TableError
from regforge.core.io_yaml import dumps
from regforge.core.validate import validate

HEADER = [
    "Type", "identifier", "Offset", "Position", "Access", "Reset Value", "Hardware Volatile",
    "Return To Zero", "Input Value", "Output Port", "Load Enable", "Clock Domain", "Title",
    "Description", "Mux Selection", "Override Enable", "Override Value", "Safety Level",
]  # fmt: skip


def line(type_, name, **cells):
    labels = {
        "off": "Offset", "pos": "Position", "sw": "Access", "reset": "Reset Value",
        "vol": "Hardware Volatile", "rtz": "Return To Zero", "in_": "Input Value",
        "out": "Output Port", "load": "Load Enable", "clk": "Clock Domain", "title": "Title",
        "desc": "Description", "mux": "Mux Selection", "en": "Override Enable",
        "val": "Override Value", "safety": "Safety Level",
    }  # fmt: skip
    row = dict.fromkeys(HEADER, "")
    row |= {"Type": type_, "identifier": name}
    row |= {labels[k]: v for k, v in cells.items()}
    return [row[h] for h in HEADER]


SHEET = [
    HEADER,
    line("AddressMap", "uart", off="0x1000", title="UART", desc="직렬 통신"),
    line("register", "CTRL", off="0x0", reset="0x41", desc="여러 줄\n설명", safety="B"),
    line("configuration", "EN", pos="[0]", sw="rw", reset="0b1", out="port:", safety="A"),
    line("status", "BUSY", pos="1:1", sw="RO", in_="port: busy", vol="calculate"),
    line("configuration", "reserved", pos="[3:2]", sw="RO"),
    line("configuration", "reserved", pos="[5:4]", sw="RO"),
    line("configuration", "GO", pos="[7:6]", sw="RW", reset="0x1", rtz="TRUE"),
    line("register", "KEY0", off="0x4"),
    line("configuration", "key[31:0]", pos="[31:0]", sw="WO", clk="port: clk_core"),
    line("register", "KEY1", off="0x8"),
    line("configuration", "key[63:32]", pos="[31:0]", sw="WO", clk="port: clk_core"),
    line("addressmap", "gpio", off="0x2000"),
    line("register", "SEL", off="0x10"),
    line("configuration", "g[0][3:0]", pos="[3:0]", sw="RW", mux="port: s[0:0]", out="port:",
         en="port: e", val="port: v[3:0]"),
    line("configuration", "g[1][3:0]", pos="[7:4]", sw="RW", mux="port: s[0:0]", out="port:",
         en="port: e", val="port: v[3:0]"),
]  # fmt: skip


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


def write_xlsx(path, rows):
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append([c if c != "" else None for c in row])
    book.save(path)
    return path


def edited(at, **changes):
    rows = [list(r) for r in SHEET]
    replacement = line(rows[at][0], rows[at][1], **changes)
    rows[at] = [new or old for new, old in zip(replacement, rows[at], strict=True)]
    return rows


def test_sheet_becomes_maps_and_instances(tmp_path):
    result = io_table.import_sheet(write_csv(tmp_path / "a.csv", SHEET), "chip", 0x4000_0000)
    project = result.project
    assert (project.name, project.top.base) == ("chip", 0x4000_0000)
    assert [(i.name, i.map, i.offset) for i in project.top.instances] == [
        ("uart", "uart", 0x1000), ("gpio", "gpio", 0x2000),
    ]  # fmt: skip
    uart = project.maps["uart"]
    assert (uart.size, uart.title, uart.description) == (0x10, "UART", "직렬 통신")
    assert project.maps["gpio"].size == 0x20
    ctrl = uart.registers[0]
    assert ctrl.description == "여러 줄\n설명" and ctrl.attrs == {"Safety Level": "B"}
    fields = {f.name: f for f in ctrl.fields if f.name != "reserved"}
    assert (fields["EN"].sw, fields["EN"].reset) == ("RW", 1)
    assert fields["EN"].attrs == {"OUT": "port:", "Safety Level": "A"}
    assert fields["BUSY"].attrs == {"IN": "port: busy", "VOL": "calculate"}
    assert fields["BUSY"].reset is None and fields["GO"].attrs == {"RTZ": True}
    assert sum(f.name == "reserved" for f in ctrl.fields) == 2
    assert result.warnings == [] and validate(project).errors == 0


def test_xlsx_and_csv_give_the_same_result(tmp_path):
    a = io_table.import_sheet(write_csv(tmp_path / "a.csv", SHEET), "chip", 0).project
    b = io_table.import_sheet(write_xlsx(tmp_path / "a.xlsx", SHEET), "chip", 0).project
    assert dumps(a) == dumps(b)


def meaning(rows):
    """셀을 파싱한 값. 비교에서 빼기로 한 칸(11.1, M6 검수 기준)은 비운다."""
    labels = [io_table.canonical_label(h) for h in rows[0]]
    found = []
    for row in rows[1:]:
        cells = dict(zip(labels, row, strict=True))
        type_ = cells["Type"].lower()
        if type_ in ("addressmap", "register"):
            cells["Reset Value"] = cells["Access"] = ""
        found.append({
            k: cellfmt.parse_cell(k, v, type_) for k, v in cells.items() if str(v).strip()
        })  # fmt: skip
    return found


@pytest.mark.parametrize("suffix", [".csv", ".xlsx"])
def test_exporting_an_imported_sheet_gives_the_same_values(tmp_path, suffix):
    write = write_csv if suffix == ".csv" else write_xlsx
    project = io_table.import_sheet(write(tmp_path / f"in{suffix}", SHEET), "chip", 0).project
    out = tmp_path / f"out{suffix}"
    io_table.export_sheet(project, out)
    rows = io_table.read_rows(out)
    assert rows[0][:3] == ["Identifier", "Type", "Offset"] and rows[0][-1] == "Safety Level"
    assert meaning(rows) == meaning(SHEET)
    again = io_table.import_sheet(out, "chip", 0).project
    assert dumps(again) == dumps(project)


def test_arrays_are_exported_as_separate_address_maps(tmp_path):
    out = tmp_path / "o.csv"
    io_table.export_sheet(projects.load(SMALL), out)
    rows = [dict(zip(r0 := io_table.read_rows(out)[0], r, strict=True))
            for r in io_table.read_rows(out)[1:]]  # fmt: skip
    maps = {r["Identifier"]: r["Offset"] for r in rows if r["Type"] == "addressmap"}
    assert maps["timer_2"] == "0x34000" and maps["dma_ch_7"] == "0x20200" and len(maps) == 15
    assert all(r["Reset Value"] == "" for r in rows if r["Type"] == "register") and r0


def test_dedupe_merges_equal_maps(tmp_path):
    out = tmp_path / "o.csv"
    io_table.export_sheet(projects.load(SMALL), out)
    project = io_table.import_sheet(out, "chip", 0, dedupe=True).project
    assert sorted(project.maps) == ["dma", "dma_ch_0", "i2c0", "timer_0", "uart0"]
    assert project.usage() == {"uart0": 2, "i2c0": 1, "dma": 1, "dma_ch_0": 8, "timer_0": 3}
    assert [i.name for i in project.top.instances][:2] == ["uart0", "uart1"]


def test_text_that_looks_like_a_formula_stays_text(tmp_path):
    project = projects.load(SMALL)
    project.maps["uart_map"].registers[0].description = "=1+1"
    out = tmp_path / "o.xlsx"
    io_table.export_sheet(project, out)
    sheet = openpyxl.load_workbook(out).active
    cells = [c for row in sheet for c in row if c.value == "=1+1"]
    assert cells and all(c.data_type == "s" for c in cells)


@pytest.mark.parametrize(
    ("at", "changes", "message"),
    [
        (3, {"mux": "port: a"}, "4행 Mux Selection: 형식 오류"),
        (3, {"pos": "[0:1]"}, "4행 Position: 형식 오류"),
        (3, {"sw": "R/W"}, "4행 Access: 형식 오류"),
        (2, {"off": "12"}, "3행 Offset: 형식 오류"),
        (2, {"reset": "0x40"}, "3행 Reset Value: 필드에서 계산한 값 0x41과 다름"),
    ],
)
def test_unreadable_cells_are_reported_with_their_place(tmp_path, at, changes, message):
    with pytest.raises(TableError) as info:
        io_table.import_sheet(write_csv(tmp_path / "a.csv", edited(at, **changes)), "chip", 0)
    assert info.value.problems == [message]


def test_all_problems_are_reported_together(tmp_path):
    rows = edited(3, sw="R/W")
    rows[4] = line("status", "EN", pos="x", sw="RO")
    rows.append(line("wat", "X"))
    with pytest.raises(TableError) as info:
        io_table.import_sheet(write_csv(tmp_path / "a.csv", rows), "chip", 0)
    assert len(info.value.problems) == 4
    assert any("5행 Identifier: 이름 중복 EN" in p for p in info.value.problems)


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([["Type", "Offset"]], "Identifier"),
        ([["Identifier", "Offset"]], "Type"),
        ([], "비어"),
        ([HEADER, line("register", "R", off="0x0")], "2행 Type: 앞에 addressmap이 없음"),
        ([HEADER, line("addressmap", "chip", off="0x0")], "IP와 맵 이름 중복"),
        ([HEADER, SHEET[1], line("status", "F", pos="0", sw="RO")], "앞에 register가 없음"),
        ([[*HEADER, "type"]], "라벨 중복"),
    ],
)
def test_broken_structure_is_rejected(tmp_path, rows, message):
    with pytest.raises(TableError) as info:
        io_table.import_sheet(write_csv(tmp_path / "a.csv", rows), "chip", 0)
    assert any(message in p for p in info.value.problems)


def test_access_on_registers_is_dropped_with_a_warning(tmp_path):
    result = io_table.import_sheet(write_csv(tmp_path / "a.csv", edited(2, sw="RW")), "chip", 0)
    assert len(result.warnings) == 1 and "3행 Access" in result.warnings[0]


def test_address_map_without_offset_is_only_a_map(tmp_path):
    rows = [HEADER, line("addressmap", "spare"), line("register", "R", off="0x0")]
    project = io_table.import_sheet(write_csv(tmp_path / "a.csv", rows), "chip", 0).project
    assert list(project.maps) == ["spare"] and project.top.instances == []


# ---- 기존 형식(매핑 파일) ------------------------------------------------
LEGACY = [
    ["Block", "Offset", "Register", "Field", "Bits", "Access", "Reset", "Volatile", "Owner",
     "Description"],
    ["uart_map", "0x0000", "CTRL", "", "", "", "", "", "kim", "제어"],
    ["uart_map", "", "CTRL", "EN", "[0:0]", "RW", "1", "", "", "활성"],
    ["uart_map", "", "CTRL", "MODE", "[5:4]", "RW", "2", "", "lee", ""],
    ["uart_map", "0x0004", "STAT", "", "", "", "", "", "", ""],
    ["uart_map", "", "STAT", "BUSY", "[0:0]", "RO", "", "true", "", ""],
    ["i2c_map", "0x0010", "TIM", "", "", "", "", "", "", ""],
    ["i2c_map", "", "TIM", "HI", "[9:0]", "RW", "60", "", "", ""],
]  # fmt: skip
MAPPING = """\
header_row: 1
row_kind:
  register_when: { column: Field, empty: true }
columns:
  Block: map
  Offset: { to: OFF, format: "0x{:04X}" }
  Register: NAME@R
  Field: NAME@F
  Bits: { to: BITS, format: "[{msb}:{lsb}]" }
  Access: SW
  Reset: { to: RESET, format: "{}" }
  Volatile: VOL
  Owner: keep
  Description: DESC
ip: peri
base: 0x4000_0000
instances:
  uart0: { map: uart_map, offset: 0x0001_0000 }
  uart1: { map: uart_map, offset: 0x0001_1000 }
"""


@pytest.mark.parametrize("suffix", [".csv", ".xlsx"])
def test_legacy_table_round_trips_exactly(tmp_path, suffix):
    write = write_csv if suffix == ".csv" else write_xlsx
    source = write(tmp_path / f"old{suffix}", LEGACY)
    mapping = tmp_path / "map.yaml"
    mapping.write_text(MAPPING, encoding="utf-8")
    project = io_table.import_mapped(source, mapping).project
    assert (project.name, project.top.base) == ("peri", 0x4000_0000)
    assert project.usage() == {"uart_map": 2, "i2c_map": 0}
    mode = project.maps["uart_map"].registers[0].fields[1]
    assert (mode.msb, mode.lsb, mode.reset, mode.attrs) == (5, 4, 2, {"Owner": "lee"})
    out = tmp_path / "again.csv"
    io_table.export_legacy(project, mapping, out)
    assert io_table.read_rows(out) == LEGACY


def test_unlisted_columns_need_the_wildcard(tmp_path):
    source = write_csv(tmp_path / "old.csv", LEGACY)
    mapping = tmp_path / "map.yaml"
    text = MAPPING.replace("  Owner: keep\n", "")
    mapping.write_text(text, encoding="utf-8")
    result = io_table.import_mapped(source, mapping)
    assert any("Owner" in w for w in result.warnings)
    mapping.write_text(text.replace("columns:\n", 'columns:\n  "*": keep\n'), encoding="utf-8")
    result = io_table.import_mapped(source, mapping)
    assert result.warnings == []
    assert result.project.maps["uart_map"].registers[0].attrs == {"Owner": "kim"}


def test_flat_csv(tmp_path):
    rows = io_table.flat_rows(projects.load(SMALL))
    assert rows[0] == [
        "path",
        "address",
        "register",
        "field",
        "Position",
        "Type",
        "Access",
        "Reset Value",
        "Description",
    ]
    assert rows[1] == ["uart0", "0x40010000", "CTRL", "EN", "0", "configuration", "RW", "0x1",
                       "블록 활성"]  # fmt: skip
    assert any(r[:4] == ["dma_ch[3]", "0x40020100", "CFG", "EN"] for r in rows)


def test_a_broken_quote_is_reported_as_a_table_problem(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text('Identifier,Type\n"x,register\n' + "y,register\n" * 20_000, encoding="utf-8")
    with pytest.raises(TableError, match="CSV 형식 오류"):
        io_table.import_sheet(path, "chip", 0)


def labels_in_the_reference():
    """사양서 2장의 컬럼 사전에 적힌 라벨."""
    file = Path(__file__).parents[2] / "spreadsheet-column-reference.md"
    text = file.read_text(encoding="utf-8")
    chapter = text[text.index("## 2. 컬럼 사전") : text.index("### 2.9")]
    return re.findall(r"^\| `([^`]+)` \|", chapter, re.M)


def test_exported_labels_are_exactly_those_of_the_reference(tmp_path):
    out = tmp_path / "o.csv"
    io_table.export_sheet(projects.load(SMALL), out)
    assert len(labels_in_the_reference()) == 17
    assert io_table.read_rows(out)[0] == labels_in_the_reference()


@pytest.mark.parametrize(
    ("key", "label"), [(k, v) for v, k in io_table._KEY_OF.items() if k != v.upper()]
)
def test_short_column_keys_are_not_accepted_as_labels(tmp_path, key, label):
    rows = [["Identifier", "Type", key], ["m", "addressmap", ""]]
    with pytest.raises(TableError, match=f"1행 {key}: .*{label}"):
        io_table.import_sheet(write_csv(tmp_path / "a.csv", rows), "chip", 0)
