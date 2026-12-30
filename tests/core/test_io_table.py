"""가져오기와 내보내기. TUI 사양 11.1, 11.2."""

import csv
import re
from pathlib import Path

import openpyxl
import pytest
from helpers import SMALL, fields_ip

from regforge.core import cellfmt, io_table
from regforge.core import project as projects
from regforge.core.io_table import TableError
from regforge.core.io_yaml import dumps, loads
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
    """셀을 파싱한 값. 비교에서 빼기로 한 칸(11.1)은 비운다."""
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


def opened(tmp_path, rows):
    """시트를 가져와 저장했다가 다시 연 프로젝트와 그 오류, 알림."""
    result = io_table.import_sheet(write_csv(tmp_path / "a.csv", rows), "chip", 0)
    text = dumps(result.project)
    project = loads(text)
    assert dumps(project) == text

    def found(p):
        return [(i.path, i.message) for i in validate(p).all if i.level == "error"]

    assert found(project) == found(result.project)
    return project, found(project), result.warnings


@pytest.mark.parametrize(
    ("at", "changes", "path", "message", "shown"),
    [
        (3, {"mux": "port: a"}, "uart/CTRL.EN", "형식 오류 MUX", "MUX: "),
        (3, {"pos": "[x]"}, "uart/CTRL.EN", "형식 오류 BITS", 'bits: "[x]"'),
        (3, {"pos": " "}, "uart/CTRL.EN", "BITS 없음", "EN: { sw: RW"),
        (3, {"sw": "R/W"}, "uart/CTRL.EN", "접근 타입 오류", "sw: R/W"),
        (3, {"reset": "1"}, "uart/CTRL.EN", "형식 오류 RESET", 'reset: "1"'),
        (3, {"vol": "maybe"}, "uart/CTRL.EN", "형식 오류 VOL", "VOL: maybe"),
        (3, {"rtz": "maybe"}, "uart/CTRL.EN", "형식 오류 RTZ", "RTZ: maybe"),
        (2, {"off": "12"}, "uart/CTRL", "형식 오류 OFF", 'offset: "12"'),
        (2, {"off": " "}, "uart/CTRL", "OFF 없음", "CTRL:"),
        (2, {"reset": "0x40"}, "uart/CTRL", "레지스터 리셋 0x40", "reset: 0x40"),
        (1, {"off": "zz"}, "chip/uart", "형식 오류 OFF", "offset: zz"),
    ],
)
def test_unreadable_cells_are_kept_as_written(tmp_path, at, changes, path, message, shown):
    project, errors, _ = opened(tmp_path, edited(at, **changes))
    assert path in [p for p, _ in errors]
    assert any(p == path and message in m for p, m in errors), errors
    assert shown in dumps(project)


def test_all_problems_are_kept_together(tmp_path):
    rows = edited(3, sw="R/W")
    rows[4] = line("status", "EN", pos="x", sw="RO")
    rows.append(line("wat", "X", pos="0", sw="RO"))
    _, errors, _ = opened(tmp_path, rows)
    messages = [m for _, m in errors]
    assert messages.count("이름 중복 EN") == 2
    assert {"접근 타입 오류", "형식 오류 BITS", "허용 값 아님"} <= set(messages)


@pytest.mark.parametrize(
    ("rows", "note", "maps"),
    [
        ([HEADER, line("register", "R", off="0x0")], "앞에 addressmap이 없음", {"map": ["R"]}),
        ([HEADER, SHEET[1], line("status", "F", pos="0", sw="RO")], "앞에 register가 없음",
         {"uart": [""]}),
        ([HEADER, SHEET[1], line("regster", "R", off="0x0")], "register(으)로", {"uart": ["R"]}),
        ([HEADER, SHEET[1], line("", "R", off="0x0")], "비어 있음 · register", {"uart": ["R"]}),
        ([HEADER, SHEET[1], SHEET[1]], "맵 이름 중복 uart", {"uart": [], "uart_2": []}),
        ([HEADER, line("addressmap", "", off="0x0")], "맵 이름을 map", {"map": []}),
    ],
)  # fmt: skip
def test_misplaced_rows_are_opened_with_a_note(tmp_path, rows, note, maps):
    project, _, notes = opened(tmp_path, rows)
    assert any(note in n for n in notes), notes
    assert {n: [r.name for r in m.registers] for n, m in project.maps.items()} == maps


def test_wrong_values_survive_export_and_import(tmp_path):
    rows = edited(3, pos="[x]", sw="R/W", reset="0xG", rtz="maybe")
    rows[2] = line("register", "CTRL", off="12")
    project, errors, _ = opened(tmp_path, rows)
    io_table.export_sheet(project, tmp_path / "b.csv")
    _, again, _ = opened(tmp_path, io_table.read_rows(tmp_path / "b.csv"))
    assert again == errors and len(errors) >= 5


@pytest.mark.parametrize("change", ["key", "missing"])
def test_what_a_sheet_cannot_hold_is_not_exported(tmp_path, change):
    project = projects.load(SMALL)
    if change == "key":
        project.maps["uart_map"].registers[0].extra.append(("rst", "1"))
    else:
        project.top.instances[0].bad["OFF"] = ""
    with pytest.raises(TableError, match="시트에 적을 수 없는"):
        io_table.export_sheet(project, tmp_path / "o.csv")


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([["Type", "Offset"]], "Identifier"),
        ([["Identifier", "Offset"]], "Type"),
        ([], "비어"),
        ([HEADER, line("addressmap", "chip", off="0x0")], "IP와 맵 이름 중복"),
        ([[*HEADER, "type"]], "라벨 중복"),
    ],
)
def test_what_is_not_a_sheet_is_rejected(tmp_path, rows, message):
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


def test_an_instance_without_a_map_cannot_be_exported(tmp_path):
    project = projects.load(SMALL)
    project.top.instances[0].map = "gone"
    with pytest.raises(TableError, match="없는 맵을 가리키는 인스턴스: uart0"):
        io_table.export_sheet(project, tmp_path / "o.csv")
    assert not (tmp_path / "o.csv").exists()


@pytest.mark.parametrize(
    ("key", "label"), [(k, v) for v, k in io_table._KEY_OF.items() if k != v.upper()]
)
def test_short_column_keys_are_not_accepted_as_labels(tmp_path, key, label):
    rows = [["Identifier", "Type", key], ["m", "addressmap", ""]]
    with pytest.raises(TableError, match=f"1행 {key}: .*{label}"):
        io_table.import_sheet(write_csv(tmp_path / "a.csv", rows), "chip", 0)


# ---- 내보내기 옵션 -------------------------------------------------------
BRACKETS = [
    '"test[0][2][4:0]": { bits: "4:0", sw: RW, attrs: { IN: "port: i_store[0][4:0]", '
    'LOAD: "port activelow: go[3]", OUT: "port: out[ 4 : 0 ]", OVR_EN: "port: oe[1]", '
    'OVR_VAL: "port: ov[4:0]" } }',
    '"t[0]": { bits: "5", sw: RW, attrs: { MUX: "port: s[0:0]", OUT: "port: q" } }',
    '"t[1]": { bits: "6", sw: RW, attrs: { MUX: "port: s[0:0]", OUT: "port: q" } }',
    'A: { bits: "7", sw: RO, description: "test[0] 참고", attrs: { IN: "field: R.t" } }',
    'reserved: [{ bits: "9:8", sw: RO }, { bits: "11:10", sw: RO }]',
]


def exported(tmp_path, project, **options):
    io_table.export_sheet(project, tmp_path / "o.csv", **options)
    header, *rows = io_table.read_rows(tmp_path / "o.csv")
    return header, [dict(zip(header, r, strict=True)) for r in rows]


@pytest.mark.parametrize(
    "columns",
    [["OUT", "NAME", "SW"], ["output port", "Identifier", "sw"], ["OUT", "NAME", "OUT", "SW"]],
)
def test_only_the_chosen_columns_are_exported_in_that_order(tmp_path, columns):
    project = fields_ip(*BRACKETS)
    header, rows = exported(tmp_path, project, columns=columns)
    assert header == ["Output Port", "Identifier", "Access"]
    _, whole = exported(tmp_path, project)
    assert rows == [{k: r[k] for k in header} for r in whole]


@pytest.mark.parametrize("columns", [["NAME", "ADDR"], ["NAME", ""], []])
def test_columns_that_a_sheet_does_not_have_are_refused(tmp_path, columns):
    with pytest.raises(io_table.TableError, match="열"):
        exported(tmp_path, fields_ip(*BRACKETS), columns=columns)
    assert not (tmp_path / "o.csv").exists()


def test_brackets_become_underscores_in_four_columns(tmp_path):
    _, rows = exported(tmp_path, fields_ip(*BRACKETS), flat=True)
    by_name = {r["Identifier"]: r for r in rows}
    first = by_name["test_0_2_4_0"]
    assert first["Input Value"] == "port: i_store_0_4_0"
    assert first["Load Enable"] == "port activelow: go_3"
    assert first["Output Port"] == "port: out_4_0"
    # 나머지 열은 그대로다
    assert first["Position"] == "[4:0]" and first["Override Enable"] == "port: oe[1]"
    assert first["Override Value"] == "port: ov[4:0]"
    assert by_name["t_1"]["Mux Selection"] == "port: s[0:0]"
    assert by_name["A"]["Description"] == "test[0] 참고"
    assert [r["Identifier"] for r in rows].count("reserved") == 2


def test_names_that_become_equal_are_refused(tmp_path):
    lines = ['"t[0]": { bits: "0", sw: RW }', 't_0: { bits: "1", sw: RW }']
    with pytest.raises(io_table.TableError, match=r"t\[0\].*t_0"):
        exported(tmp_path, fields_ip(*lines), flat=True)
    assert len(exported(tmp_path, fields_ip(*lines))[1]) == 4


TWICE = """\
ip: chip
base: 0x1000
instances:
  ch: { map: m, offset: 0x100, dim: 3, attrs: { OWNER: kim } }
  solo: { map: m, offset: 0x0 }
maps:
  spare: { size: 0x4, registers: {} }
  m:
    size: 0x100
    title: 채널
    registers:
      R:
        offset: 0x4
        fields:
          "t[0]": { bits: "0", sw: RW, attrs: { OUT: "port:" } }
"""


def test_maps_are_exported_once_without_an_address(tmp_path):
    header, rows = exported(tmp_path, loads(TWICE), maps=True)
    assert [(r["Identifier"], r["Type"], r["Offset"]) for r in rows] == [
        ("spare", "addressmap", ""), ("m", "addressmap", ""),
        ("R", "register", "0x4"), ("t[0]", "configuration", ""),
    ]  # fmt: skip
    assert rows[1]["Title"] == "채널"
    assert "OWNER" not in header  # 인스턴스의 속성은 맵의 것이 아니다
    _, rows = exported(tmp_path, loads(TWICE), maps=True, columns=["NAME"], flat=True)
    assert [r["Identifier"] for r in rows] == ["spare", "m", "R", "t_0"]


def test_exported_maps_come_back_as_the_same_maps(tmp_path):
    project = projects.load(SMALL)
    io_table.export_sheet(project, tmp_path / "o.csv", maps=True)
    back = io_table.import_sheet(tmp_path / "o.csv", "again", 0).project
    assert list(back.maps) == list(project.maps) and not back.top.instances
    for name, regmap in project.maps.items():
        assert [(r.name, r.offset, [(f.name, f.msb, f.lsb, f.sw, f.reset) for f in r.fields])
                for r in sorted(regmap.registers, key=lambda r: r.offset)] == [
                (r.name, r.offset, [(f.name, f.msb, f.lsb, f.sw, f.reset) for f in r.fields])
                for r in back.maps[name].registers]  # fmt: skip


def test_maps_can_be_exported_when_an_instance_is_wrong(tmp_path):
    project = projects.load(SMALL)
    project.top.instances[0].map = "gone"
    _, rows = exported(tmp_path, project, maps=True)
    assert [r["Identifier"] for r in rows if r["Type"] == "addressmap"] == list(project.maps)
