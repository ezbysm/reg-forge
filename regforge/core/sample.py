"""큰 샘플 생성기. TUI 사양 부록 B. 난수 시드가 고정이라 결과가 항상 같다."""

import random

from .model import Field, Instance, Project, ProjectConfig, Register, RegMap, Top, new_uid

SEED = 11
DEFAULT_REGS = 5880
_FIXED = 1880  # ddrc_map을 뺀 펼친 레지스터 수
_WIDTHS = (1, 1, 2, 4, 8, 16)
_ACCESS = ("RW", "RW", "RW", "RO", "W1C", "WO")

# 맵 → (레지스터 수, 이름 패턴, 인스턴스 이름, 인스턴스 수, 배열인지)
_MAPS = {
    "sys_ctrl_map": (300, ("CLK#_CFG", "RST#_CTRL", "PLL#_STAT"), "sys_ctrl", 1, False),
    "uart_map": (11, ("UART#_REG",), "uart", 4, False),
    "spi_map": (16, ("SPI#_REG",), "spi", 2, False),
    "i2c_map": (8, ("I2C#_REG",), "i2c", 2, False),
    "dma_map": (6, ("DMA#_CTRL",), "dma", 1, False),
    "dma_ch_map": (6, ("CH#_REG",), "dma_ch", 8, True),
    "gpio_map": (32, ("PIN#_CFG", "PIN#_STAT"), "gpio", 2, False),
    "timer_map": (14, ("TMR#_REG",), "timer", 3, True),
    "pwm_map": (20, ("PWM#_DUTY",), "pwm", 1, False),
    "adc_map": (28, ("ADC#_DATA",), "adc", 1, False),
    "usb_map": (448, ("USB#_CFG", "USB#_INT"), "usb", 2, False),
    "usb_ep_map": (12, ("EP#_REG",), "usb_ep", 32, True),
    "ddrc_map": (0, ("PHY_DQ#_CFG", "PHY_CA#_CFG", "TIMING#", "TRAIN#_STAT"), "ddrc", 2, False),
}


def _fields(rng: random.Random) -> list[Field]:
    fields, bit = [], 0
    for n in range(rng.randint(1, 4)):
        bit += 2 if rng.random() < 0.3 else 0
        width = rng.choice(_WIDTHS)
        if bit + width > 32:
            break
        sw = rng.choice(_ACCESS)
        attrs = {"RO": {"IN": "port:"}, "W1C": {"IN": "port:", "LOAD": "port:"}}.get(sw, {})
        reset = 0 if rng.random() < 0.7 else rng.randrange(1 << width)
        kind = "status" if attrs else "configuration"
        fields.append(Field(f"F{n}", bit + width - 1, bit, sw, kind, reset, attrs=attrs))
        bit += width
    return fields


def make_sample(regs: int = DEFAULT_REGS) -> Project:
    """regs는 인스턴스를 펼친 레지스터 수. ddrc_map의 크기로 맞춘다."""
    rng = random.Random(SEED)
    maps: dict[str, RegMap] = {}
    instances: list[Instance] = []
    offset = 0
    for name, (count, patterns, base, copies, is_array) in _MAPS.items():
        count = count or max(1, (regs - _FIXED) // 2)
        registers = [
            Register(
                new_uid(), patterns[n % len(patterns)].replace("#", str(n)), n * 4, _fields(rng)
            )
            for n in range(count)
        ]
        size = 1 << (count * 4 - 1).bit_length()
        maps[name] = RegMap(name, size, registers)
        offset = (offset + size - 1) // size * size
        if is_array:
            instances.append(Instance(new_uid(), base, name, offset, copies, size))
        else:
            for n in range(copies):
                label = f"{base}{n}" if copies > 1 else base
                instances.append(Instance(new_uid(), label, name, offset + n * size))
        offset += copies * size
    clash = maps["sys_ctrl_map"].registers
    clash[57].offset = clash[56].offset  # 일부러 넣은 주소 중복
    return Project(None, "soc_top", Top("soc_top", 0x4000_0000, instances), maps, ProjectConfig())
