import re
import shutil
import subprocess

import pytest
from helpers import SMALL, fields_ip

from regforge.core import project as projects
from regforge.core.sample import make_sample
from regforge.gen import GenError, base_header, c_header


def test_register_and_field_macros():
    text = c_header(projects.load(SMALL), "uart_map")
    defines = dict(re.findall(r"#define (\S+)\s+(.+)", text))
    assert defines["UART_CTRL_OFFSET"] == "0x000u"
    assert defines["UART_CTRL_RESET"] == "0x00000001u"
    assert defines["UART_CTRL_EN_Pos"] == "0"
    assert defines["UART_CTRL_EN_Msk"] == "(0x1u << 0)"
    assert defines["UART_CTRL_PARITY_Msk"] == "(0x3u << 6)"
    assert "UART_INT_EN_RESET" not in defines  # 리셋 미지정


def test_base_address_macros():
    text = base_header(projects.load(SMALL))
    assert "#define UART0_BASE" in text and "0x40010000u" in text
    assert "#define TIMER_BASE(n)" in text and "(0x40032000u + (n) * 0x1000u)" in text


def test_macro_name_clash_is_an_error():
    project = fields_ip('OFFSET: { bits: "0", sw: RW }', '"a[1]": { bits: "1", sw: RW }',
                        'a_1: { bits: "2", sw: RW }')  # fmt: skip
    with pytest.raises(GenError, match="a_1"):
        c_header(project, "m")


@pytest.mark.skipif(not shutil.which("cc"), reason="C 컴파일러 없음")
@pytest.mark.parametrize("make", [lambda: projects.load(SMALL), make_sample], ids=["small", "big"])
def test_headers_compile(tmp_path, make):
    project = make()
    (tmp_path / "base.h").write_text(base_header(project), encoding="utf-8")
    uses = []
    for name in project.maps:
        text = c_header(project, name)
        (tmp_path / f"{name}.h").write_text(text, encoding="utf-8")
        uses += re.findall(r"#define (\S+)\s", text)[1:]
    includes = "".join(f'#include "{n}.h"\n' for n in ["base", *project.maps])
    body = "".join(f"  sum += (unsigned){u};\n" for u in uses)
    main = f"{includes}unsigned f(void) {{\n  unsigned sum = 0;\n{body}  return sum;\n}}\n"
    (tmp_path / "t.c").write_text(main, encoding="utf-8")
    command = ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic", "-fsyntax-only", "t.c"]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
