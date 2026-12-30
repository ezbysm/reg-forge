"""편집 연산(TUI 사양 7장)과 실행 취소."""

import pytest
from helpers import row, rows, small_session

from regforge.core import ops, textops
from regforge.core.io_yaml import dumps
from regforge.core.ops import Selection


def field(session, map_name, reg, name):
    regmap = session.project.maps[map_name]
    register = next(r for r in regmap.registers if r.name == reg)
    return next(f for f in register.fields if f.name == name)


def reg(session, map_name, name):
    return next(r for r in session.project.maps[map_name].registers if r.name == name)


@pytest.fixture
def s():
    return small_session("uart0", "uart0#CTRL", "uart0#INT_STAT", "uart0#INT_EN", "uart1",
                         "uart1#CTRL", "timer")  # fmt: skip


def sel(session, paths, cols):
    return Selection(rows(session, *paths), cols.split())


# ---- 7.3 set -------------------------------------------------------------
def test_set_counts_applied_and_skipped(s):
    target = sel(s, ["uart0#CTRL", "uart0#CTRL.EN", "uart0#CTRL.TX_EN", "uart0#CTRL.RX_EN"], "SW")
    result = s.apply(ops.op_set, target, "ro")
    assert (result.ok, result.skipped) == (3, 1)
    assert result.message == "적용 3 · 건너뜀 1 · 공유 정의 수정: uart_map → 2곳"
    assert field(s, "uart_map", "CTRL", "EN").sw == "RO"


def test_same_definition_in_two_instances_is_changed_once(s):
    target = sel(s, ["uart0#CTRL.EN", "uart1#CTRL.EN"], "SW")
    result = s.apply(ops.op_set, target, "RO")
    assert (result.ok, result.skipped) == (1, 0)
    assert "uart_map → 2곳" in result.message


def test_rejected_value_changes_nothing_and_explains(s):
    before = dumps(s.project)
    result = s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "SW"), "R/W")
    assert (result.ok, result.level) == (0, "error")
    assert "허용 값: RO RW" in result.message
    assert dumps(s.project) == before
    assert s.undo().level == "error"  # 기록되지 않았다


@pytest.mark.parametrize(
    ("path", "col", "text", "read", "expected"),
    [
        ("uart0#CTRL.EN", "BITS", "4", lambda f: (f.msb, f.lsb), (4, 4)),
        ("uart0#CTRL.EN", "BITS", "[9:8]", lambda f: (f.msb, f.lsb), (9, 8)),
        ("uart0#CTRL.EN", "BITS", "8:9", lambda f: (f.msb, f.lsb), (9, 8)),
        ("uart0#CTRL.EN", "RESET", "0b11", lambda f: f.reset, 3),
        ("uart0#CTRL.EN", "RESET", "16", lambda f: f.reset, 16),
        ("uart0#CTRL.EN", "RESET", "", lambda f: f.reset, None),
        ("uart0#CTRL.EN", "TYPE", "Status", lambda f: f.type, "status"),
        ("uart0#CTRL.EN", "TYPE", "", lambda f: f.type, "configuration"),
        ("uart0#CTRL.EN", "OUT", "port: en_o", lambda f: f.attrs["OUT"], "port: en_o"),
        ("uart0#CTRL.EN", "VOL", "1", lambda f: f.attrs["VOL"], True),
        ("uart0#CTRL.EN", "VOL", "Calculate", lambda f: f.attrs["VOL"], "calculate"),
        ("uart0#CTRL.EN", "RTZ", "true", lambda f: f.attrs["RTZ"], True),
        ("uart0#CTRL.EN", "DESC", "한글 설명", lambda f: f.description, "한글 설명"),
        ("uart0#CTRL.EN", "NAME", "key[31:0]", lambda f: f.name, "key[31:0]"),
    ],
)
def test_field_values(s, path, col, text, read, expected):
    target = row(s, path)
    assert s.apply(ops.op_set, Selection([target], [col]), text).ok == 1
    assert read(target.field) == expected


@pytest.mark.parametrize(
    ("path", "col", "text", "reason"),
    [
        ("uart0#CTRL.EN", "NAME", "TX_EN", "이름 중복 TX_EN"),
        ("uart0#CTRL.EN", "NAME", "1x", "이름 형식 오류"),
        ("uart0#CTRL.EN", "NAME", "", "이름 형식 오류"),
        ("uart0#CTRL", "NAME", "STATUS", "이름 중복 STATUS"),
        ("uart0#CTRL", "NAME", "A[0]", "이름 형식 오류"),
        ("uart0", "NAME", "uart1", "이름 중복 uart1"),
        ("uart0", "MAP", "nope", "없는 맵"),
        ("uart0", "MAP", "soc_top", "없는 맵"),
        ("uart0#CTRL.EN", "IN", "wire", "형식 오류 · 예: port: 이름"),
        (
            "uart0#CTRL.EN",
            "MUX",
            "port: a[1:0], b[1:0]",
            "형식 오류 · 예: port: a[1:0], port: b[2:0]",
        ),
        ("uart0#CTRL.EN", "BITS", "x", "형식 오류 · 예: 7:4"),
        ("uart0#CTRL.EN", "RESET", "zz", "숫자가 아님"),
        ("uart0#CTRL", "OFF", "-4", "음수"),
        ("uart0", "SIZE", "0", "0보다"),
        ("timer", "DIM", "0", "1 이상"),
        ("timer[1]", "OFF", "0", "배열 요소는 STRIDE로 결정"),
    ],
)
def test_rejected_values(s, path, col, text, reason):
    before = dumps(s.project)
    result = s.apply(ops.op_set, sel(s, [path], col), text)
    assert result.ok == 0 and reason in result.message
    assert dumps(s.project) == before


def test_reserved_may_repeat(s):
    target = sel(s, ["uart0#CTRL.EN", "uart0#CTRL.TX_EN"], "NAME")
    assert s.apply(ops.op_set, target, "reserved").ok == 2


def test_columns_that_do_not_apply_are_skipped(s):
    result = s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN", "soc_top"], "ADDR OFF SIZE"), "0x10")
    assert (result.ok, result.skipped) == (1, 5)  # 최상위의 OFF만 적용


def test_top_row_accepts_only_base_and_description(s):
    result = s.apply(ops.op_set, sel(s, ["soc_top"], "OFF"), "0x4002_0000")
    assert result.message == "base 0x4002_0000 · 주소 전체 이동"
    assert s.project.top.base == 0x4002_0000
    assert s.apply(ops.op_set, sel(s, ["soc_top"], "DESC"), "설명").ok == 1
    assert s.apply(ops.op_set, sel(s, ["soc_top"], "NAME"), "x").ok == 0


def test_instance_title_and_description_belong_to_the_map(s):
    result = s.apply(ops.op_set, sel(s, ["uart0", "uart1"], "DESC"), "UART")
    assert (result.ok, result.message) == (1, "적용 1 · 건너뜀 0 · 공유 정의 수정: uart_map → 2곳")
    assert s.project.maps["uart_map"].description == "UART"


def test_size_change_is_a_shared_change(s):
    result = s.apply(ops.op_set, sel(s, ["uart0"], "SIZE"), "8K")
    assert s.project.maps["uart_map"].size == 0x2000
    assert "공유 정의 수정: uart_map → 2곳" in result.message


def test_fields_stay_sorted_after_moving_bits(s):
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "BITS"), "9")
    names = [f.name for f in reg(s, "uart_map", "CTRL").fields]
    assert names == ["TX_EN", "RX_EN", "PARITY", "EN"]


# ---- 7.4 삭제 ------------------------------------------------------------
def test_deleting_a_folded_register_mentions_its_fields(s):
    result = s.apply(ops.op_delete, rows(s, "uart0#STATUS", "uart0#FIFO_LVL"))
    assert result.message == (
        "삭제: 레지스터 2 (접힌 필드 4개 포함) · 공유 정의 수정: uart_map → 2곳"
    )
    assert [r.name for r in s.project.maps["uart_map"].registers] == [
        "CTRL", "BAUD_DIV", "INT_STAT", "INT_EN",
    ]  # fmt: skip


def test_fields_of_a_deleted_register_are_not_counted_twice(s):
    result = s.apply(ops.op_delete, rows(s, "uart0#CTRL", "uart0#CTRL.EN", "uart0#INT_EN.OVR"))
    assert result.message.startswith("삭제: 레지스터 1 · 필드 1")
    assert len(reg(s, "uart_map", "INT_EN").fields) == 2


def test_instances_can_be_deleted_but_not_elements_or_the_top(s):
    result = s.apply(ops.op_delete, rows(s, "soc_top", "uart1", "timer[1]"))
    assert result.message == "삭제: 인스턴스 1 · 건너뜀 2"
    assert [i.name for i in s.project.top.instances] == ["uart0", "i2c0", "dma", "dma_ch", "timer"]


# ---- 7.5 이동 ------------------------------------------------------------
def test_shift_units(s):
    s.apply(ops.op_shift, rows(s, "uart0#FIFO_LVL"), 4)
    assert reg(s, "uart_map", "FIFO_LVL").offset == 0x34
    s.apply(ops.op_shift, rows(s, "uart0#CTRL.PARITY"), 2)
    assert field(s, "uart_map", "CTRL", "PARITY").lsb == 8
    s.apply(ops.op_shift, rows(s, "i2c0"), 1)
    assert s.project.top.instances[2].offset == 0x1_7000


def test_shift_stops_at_zero_and_skips_bits_out_of_range(s):
    s.apply(ops.op_shift, rows(s, "uart0#STATUS"), -5)
    assert reg(s, "uart_map", "STATUS").offset == 0
    result = s.apply(ops.op_shift, rows(s, "uart0#CTRL.EN", "uart0#CTRL.PARITY"), -1)
    assert (result.ok, result.skipped) == (1, 1)


def test_shift_by_an_amount(s):
    s.apply(ops.op_shift_by, rows(s, "uart0#STATUS", "uart0"), 0x40)
    assert reg(s, "uart_map", "STATUS").offset == 0x4  # 인스턴스가 움직이면 안쪽은 그대로
    assert s.project.top.instances[0].offset == 0x1_0040
    s.apply(ops.op_shift_by, rows(s, "uart0#STATUS"), 0x40)
    assert reg(s, "uart_map", "STATUS").offset == 0x44


def test_shifting_a_register_does_not_shift_its_fields(s):
    s.apply(ops.op_shift, rows(s, "uart0#CTRL", "uart0#CTRL.EN"), 1)
    assert reg(s, "uart_map", "CTRL").offset == 4
    assert field(s, "uart_map", "CTRL", "EN").lsb == 0


# ---- 7.6 추가 ------------------------------------------------------------
def test_add_register_after_the_cursor(s):
    result = s.apply(ops.op_add, row(s, "uart0#STATUS"))
    assert result.message == (
        "레지스터 추가 0x00C · i 로 이름 편집 · 공유 정의 수정: uart_map → 2곳"
    )
    new = s.current.reg
    assert (new.name, new.offset, s.current.kind) == ("NEW_REG", 0xC, "reg")
    assert [(f.name, f.msb, f.lsb, f.sw, f.reset) for f in new.fields] == [("DATA", 31, 0, "RW", 0)]
    s.apply(ops.op_add, row(s, "uart0#STATUS"))
    assert (s.current.reg.name, s.current.reg.offset) == ("NEW_REG_2", 0x10)


def test_add_in_an_instance_and_in_a_field_row(s):
    s.apply(ops.op_add, row(s, "i2c0"))
    assert s.current.reg.offset == 0 and s.current.inst.name == "i2c0"
    s.apply(ops.op_add, row(s, "uart0#CTRL.EN"))
    assert (s.current.field.name, s.current.field.lsb) == ("NEW_F", 3)


@pytest.mark.parametrize("operation", ["add", "paste"])
def test_top_row_rejects_registers(s, operation):
    clip = ops.yank(rows(s, "uart0#CTRL"))
    before = dumps(s.project)
    top = row(s, "soc_top")
    if operation == "add":
        result = s.apply(ops.op_add, top)
        assert result.message == "최상위에는 레지스터를 둘 수 없음 · :inst 로 인스턴스 추가"
    else:
        result = s.apply(ops.op_paste, top, clip)
    assert result.level == "error" and dumps(s.project) == before


def test_add_fails_when_the_map_is_full(s):
    s.project.maps["dma_map"].size = 4
    assert s.apply(ops.op_add, row(s, "dma")).level == "error"


# ---- 7.7 복사 ------------------------------------------------------------
def test_paste_registers_into_free_offsets_with_new_names(s):
    clip = ops.yank(rows(s, "uart0#CTRL", "uart0#CTRL.EN", "uart0#INT_STAT"))
    result = s.apply(ops.op_paste, row(s, "uart0#INT_STAT"), clip)
    assert result.message.startswith("레지스터 2개 붙여넣기")
    added = {r.name: r.offset for r in s.project.maps["uart_map"].registers}
    assert (added["CTRL_2"], added["INT_STAT_2"]) == (0x20, 0x28)
    reg(s, "uart_map", "CTRL_2").fields[0].reset = 7
    assert reg(s, "uart_map", "CTRL").fields[0].reset == 1  # 깊은 복사


def test_paste_reports_lack_of_space(s):
    clip = ops.yank(rows(s, "uart0#CTRL", "uart0#STATUS"))
    s.project.maps["dma_map"].size = 8
    result = s.apply(ops.op_paste, row(s, "dma"), clip)
    assert result.message == "레지스터 1개 붙여넣기 · 공간 부족 1"


def test_paste_fields_finds_free_bits(s):
    clip = ops.yank(rows(s, "uart0#CTRL.PARITY", "uart0#CTRL.EN"))
    result = s.apply(ops.op_paste, row(s, "uart0#CTRL.RX_EN"), clip)
    assert result.ok == 2
    names = {f.name: (f.msb, f.lsb) for f in reg(s, "uart_map", "CTRL").fields}
    assert (names["EN_2"], names["PARITY_2"]) == ((3, 3), (5, 4))


def test_pasted_wide_field_becomes_a_separate_group(s):
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "NAME"), "key[0]")
    clip = ops.yank(rows(s, "uart0#CTRL"))
    s.apply(ops.op_paste, row(s, "uart0#CTRL"), clip)
    assert reg(s, "uart_map", "CTRL_2").fields[0].name == "key_2[0]"


# ---- 7.8, 7.9, 7.11 ------------------------------------------------------
def test_seq_assigns_offsets_in_row_order(s):
    s.apply(ops.op_seq, rows(s, "uart0#STATUS", "uart0#INT_STAT", "uart0#INT_EN"), 0x100, 8)
    names = ("STATUS", "INT_STAT", "INT_EN")
    assert [reg(s, "uart_map", n).offset for n in names] == [0x100, 0x108, 0x110]


def test_repeat_applies_the_last_change_to_another_selection(s):
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "SW"), "RO")
    s.apply(ops.op_delete, rows(s, "uart0#INT_EN.OVR"))  # 반복 대상이 아니다
    s.repeat(sel(s, ["uart0#CTRL.TX_EN"], "NAME"))
    assert field(s, "uart_map", "CTRL", "TX_EN").sw == "RO"


def test_repeat_without_a_change(s):
    assert s.repeat(sel(s, ["uart0"], "NAME")).message == "반복할 변경이 없음"


def test_add_instance(s):
    result = s.apply(ops.op_inst, "uart_map", "uart4")
    assert result.message == "uart4 : uart_map → 0x4000_0000 추가"
    result = s.apply(ops.op_inst, "uart_map", "uart5", 0x1_5000, 2, 0x1000)
    added = s.project.top.instances[-1]
    assert (added.offset, added.dim, added.stride) == (0x1_5000, 2, 0x1000)
    assert s.current.inst is added


def test_auto_address_is_aligned_and_free(s):
    s.project.top.instances[0].offset = 0
    s.project.top.instances[1].offset = 0x1800
    s.apply(ops.op_inst, "uart_map", "u", None)
    assert s.project.top.instances[-1].offset == 0x3000


@pytest.mark.parametrize(
    ("args", "reason"),
    [(("nope", "x"), "없는 맵 nope"), (("soc_top", "x"), "없는 맵"),
     (("uart_map", "uart0"), "이름 중복 uart0"), (("uart_map", "a-b"), "이름 형식 오류")],
)  # fmt: skip
def test_bad_instances_are_rejected(s, args, reason):
    result = s.apply(ops.op_inst, *args)
    assert result.level == "error" and reason in result.message


def test_new_map(s):
    assert s.apply(ops.op_newmap, "spi_map", 0x100).ok == 1
    assert s.project.maps["spi_map"].size == 0x100
    for name in ("spi_map", "soc_top", "1x"):
        assert s.apply(ops.op_newmap, name, 0x100).level == "error"


# ---- 7.12~7.14 -----------------------------------------------------------
STAT = ["uart0#INT_STAT.TX_DONE", "uart0#INT_STAT.RX_AVAIL", "uart0#INT_STAT.OVR"]


def test_clear_cells(s):
    s.apply(ops.op_set, sel(s, STAT, "DESC"), "설명")
    result = s.apply(ops.op_clear, sel(s, STAT, "DESC"))
    assert result.message.startswith("비움 3칸 · 건너뜀 0")
    assert field(s, "uart_map", "INT_STAT", "OVR").description == ""
    s.undo()
    assert field(s, "uart_map", "INT_STAT", "OVR").description == "설명"


def test_clearing_required_cells_fails(s):
    result = s.apply(ops.op_clear, sel(s, STAT, "NAME BITS SW"))
    assert result.message == "비울 수 있는 칸이 없음 (이름·비트·SW·OFF는 비울 수 없음)"


def test_affix(s):
    result = s.apply(ops.op_affix, sel(s, STAT, "NAME"), "X_", True)
    assert result.message.startswith("앞에 붙임 3칸 · 건너뜀 0")
    names = [f.name for f in reg(s, "uart_map", "INT_STAT").fields]
    assert names == ["X_TX_DONE", "X_RX_AVAIL", "X_OVR"]
    s.apply(ops.op_affix, sel(s, STAT_X, "NAME"), "_Y", False)
    assert reg(s, "uart_map", "INT_STAT").fields[2].name == "X_OVR_Y"
    assert s.apply(ops.op_affix, sel(s, ["uart0#CTRL.EN"], "NAME"), "", True).ok == 0


STAT_X = ["uart0#INT_STAT.X_TX_DONE", "uart0#INT_STAT.X_RX_AVAIL", "uart0#INT_STAT.X_OVR"]


def test_block_copy_and_paste(s):
    clip = ops.yank_block(s.project, sel(s, STAT, "SW RESET"))
    assert ops.describe(clip) == "블록 복사 3행 × 2열 · 붙일 칸 맨 위 왼쪽에서 p"
    start = s.rows.index(row(s, "uart0#INT_EN.TX_DONE"))
    s.apply(ops.op_set, sel(s, ["uart0#INT_EN.TX_DONE"], "RESET"), "1")
    result = s.apply(ops.op_paste_block, s.rows[start:], ["SW", "RESET", "DESC"], clip)
    assert result.message.startswith("블록 붙여넣기 6칸 · 건너뜀 0")
    assert [(f.sw, f.reset) for f in reg(s, "uart_map", "INT_EN").fields] == [("W1C", None)] * 3


def test_block_paste_skips_cells_that_were_not_editable(s):
    clip = ops.yank_block(s.project, sel(s, ["uart0#CTRL", "uart0#CTRL.EN"], "OFF SW"))
    at = s.rows.index(row(s, "uart0#INT_EN"))
    result = s.apply(ops.op_paste_block, s.rows[at:], ["OFF", "SW"], clip)
    assert (result.ok, result.skipped) == (2, 2)


# ---- 7.15 문자 단위 ------------------------------------------------------
def test_character_block_delete_keeps_short_values(s):
    result = s.apply(textops.op_delete, rows(s, *STAT), "NAME", 2, 6)
    assert [f.name for f in reg(s, "uart_map", "INT_STAT").fields] == ["TX", "RXL", "OV"]
    assert result.message.startswith("글자 지움 3칸 · 건너뜀 0")


def test_character_block_change_insert_and_yank(s):
    clip = textops.yank(s.project, rows(s, *STAT), "NAME", 0, 1)
    assert clip.data == ["TX", "RX", "OV"]
    s.apply(textops.op_change, rows(s, *STAT), "NAME", 3, 4, "Z")
    assert [f.name for f in reg(s, "uart_map", "INT_STAT").fields] == ["TX_ZNE", "RX_ZAIL", "OVR"]
    s.undo()
    s.apply(textops.op_insert, rows(s, *STAT), "NAME", 5, "_")
    names = [f.name for f in reg(s, "uart_map", "INT_STAT").fields]
    assert names == ["TX_DO_NE", "RX_AV_AIL", "OVR_"]
    s.undo()
    at = s.rows.index(row(s, STAT[0]))
    s.apply(textops.op_paste, s.rows[at:], "NAME", 1, clip)
    names = [f.name for f in reg(s, "uart_map", "INT_STAT").fields]
    assert names == ["TXTX_DONE", "RXRX_AVAIL", "OVOVR"]


def test_character_edits_on_one_cell(s):
    target = [row(s, "uart0#BAUD_DIV")]
    s.apply(textops.op_delete, target, "NAME", 3, 3)
    assert target[0].reg.name == "BAU_DIV"
    s.apply(textops.op_change, target, "NAME", 3, 3, "Q")
    assert target[0].reg.name == "BAUQDIV"


# ---- 7.10 실행 취소 ------------------------------------------------------
def every_operation(s):
    """이름 → 연산 실행. 모두 데이터를 바꾼다."""
    ctrl, en = "uart0#CTRL", "uart0#CTRL.EN"
    clip = ops.yank(rows(s, ctrl))
    fields = ops.yank(rows(s, en))
    block = ops.yank_block(s.project, sel(s, STAT, "SW"))
    chars = textops.yank(s.project, rows(s, *STAT), "NAME", 0, 1)
    below = s.rows[s.rows.index(row(s, "uart0#INT_EN.TX_DONE")) :]
    return {
        "set": lambda: s.apply(ops.op_set, sel(s, [en], "SW"), "RO"),
        "set-bits": lambda: s.apply(ops.op_set, sel(s, [en], "BITS"), "30"),
        "set-map": lambda: s.apply(ops.op_set, sel(s, ["uart0"], "MAP"), "i2c_map"),
        "set-inst-name": lambda: s.apply(ops.op_set, sel(s, ["uart0"], "NAME"), "u"),
        "set-size": lambda: s.apply(ops.op_set, sel(s, ["uart0"], "SIZE"), "8K"),
        "set-base": lambda: s.apply(ops.op_set, sel(s, ["soc_top"], "OFF"), "0"),
        "delete": lambda: s.apply(ops.op_delete, rows(s, ctrl, STAT[0], "uart1")),
        "shift": lambda: s.apply(ops.op_shift, rows(s, ctrl, STAT[0]), 9),
        "add": lambda: s.apply(ops.op_add, row(s, ctrl)),
        "add-field": lambda: s.apply(ops.op_add, row(s, en)),
        "paste": lambda: s.apply(ops.op_paste, row(s, ctrl), clip),
        "paste-field": lambda: s.apply(ops.op_paste, row(s, ctrl), fields),
        "seq": lambda: s.apply(ops.op_seq, rows(s, ctrl), 0x40, 4),
        "inst": lambda: s.apply(ops.op_inst, "uart_map", "x"),
        "newmap": lambda: s.apply(ops.op_newmap, "x_map", 64),
        "clear": lambda: s.apply(ops.op_clear, sel(s, [en], "RESET DESC")),
        "affix": lambda: s.apply(ops.op_affix, sel(s, [en], "NAME"), "X", True),
        "paste-block": lambda: s.apply(ops.op_paste_block, below, ["SW"], block),
        "chars-delete": lambda: s.apply(textops.op_delete, rows(s, *STAT), "NAME", 2, 3),
        "chars-paste": lambda: s.apply(textops.op_paste, below, "NAME", 0, chars),
    }


def _session():
    return small_session("uart0", "uart0#CTRL", "uart0#INT_STAT", "uart0#INT_EN")


@pytest.mark.parametrize("name", every_operation(_session()))
def test_undo_and_redo_restore_the_exact_file(name):
    s = _session()
    before = dumps(s.project)
    result = every_operation(s)[name]()
    after = dumps(s.project)
    assert result.ok and after != before
    assert s.undo().message.startswith("실행 취소: ")
    assert dumps(s.project) == before
    assert s.redo().message.startswith("다시 실행: ")
    assert dumps(s.project) == after


def test_undo_message_names_the_change(s):
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "SW"), "RO")
    assert s.undo().message == "실행 취소: SW=RO"
    assert s.redo().message == "다시 실행: SW=RO"


def test_new_change_discards_redo_and_history_is_limited(s):
    for n in range(205):
        s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "RESET"), str(n + 2))
    count = 0
    while s.undo().level != "error":
        count += 1
    assert count == 200
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "SW"), "RO")
    assert s.redo().level == "error"


def test_failed_operation_leaves_no_trace(s):
    before = dumps(s.project)

    def broken(project):
        with project.history.record("깨진 연산") as tx:
            tx.touch(project.top)
            project.top.base = 1
            raise RuntimeError("실패")

    with pytest.raises(RuntimeError):
        s.apply(broken)
    assert dumps(s.project) == before
    assert s.undo().level == "error"


def test_issues_and_rows_follow_every_change(s):
    assert s.issues.errors == 4
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "RESET"), "0xFF")
    assert s.issues.errors == 5
    s.undo()
    assert s.issues.errors == 4


def test_cursor_stays_on_the_same_object(s):
    s.move_to(row(s, "uart0#STATUS"))
    s.apply(ops.op_set, sel(s, ["uart0#STATUS"], "OFF"), "0x200")
    assert s.current.reg.name == "STATUS"
    s.move_to(row(s, "uart0#CTRL.EN"))
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "NAME"), "ENABLE")
    assert s.current.field.name == "ENABLE"


def test_renamed_instance_stays_open(s):
    s.apply(ops.op_set, sel(s, ["uart0"], "NAME"), "console")
    assert row(s, "console#CTRL.EN")
    s.undo()
    assert row(s, "uart0#CTRL.EN")


def test_change_count_returns_to_zero_after_undo_or_save(s):
    assert s.changes == 0
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "SW"), "RO")
    s.apply(ops.op_set, sel(s, ["uart0#CTRL.EN"], "SW"), "WO")
    assert s.changes == 2
    s.undo()
    assert s.changes == 1
    s.mark_saved()
    assert s.changes == 0
    s.undo()
    assert s.changes == 1
