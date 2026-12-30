"""`:` 명령. TUI 사양 12.4."""

from __future__ import annotations

import shlex
from collections.abc import Callable
from typing import TYPE_CHECKING

from regforge.core import numfmt, ops
from regforge.core.ops import Selection, fail
from regforge.core.search import CommandError, op_substitute, parse_substitute

from .keymap import COMMANDS

if TYPE_CHECKING:
    from .app import RegForgeApp


def run(app: RegForgeApp, text: str) -> None:
    text = text.strip().removeprefix("'<,'>").strip()
    if not text:
        return
    if text.isascii() and text.isdigit():
        app.goto_row(int(text) - 1)
        return
    if text[0] == "%" or (text[0] == "s" and len(text) > 1 and not text[1].isalnum()):
        _substitute(app, text)
        return
    name, _, rest = text.partition(" ")
    command = _TABLE.get(name)
    if command is None:
        app.say(f"모르는 명령: {text} · :help", "error")
        return
    try:
        command(app, rest.strip())
    except (CommandError, ValueError) as e:
        app.say(str(e), "error")


def _number(text: str, usage: str) -> int:
    try:
        return numfmt.parse(text)
    except ValueError:
        raise CommandError(f"숫자가 아님: {text} · 형식: {usage}") from None


def _substitute(app: RegForgeApp, text: str) -> None:
    try:
        command = parse_substitute(text, app.registry)
    except CommandError as e:
        app.say(str(e), "error")
        return
    session = app.session
    rows = session.all_rows() if command.everywhere else app.target_rows()
    in_block = app.mode == "block" and not command.everywhere
    cols = app.block_cols() if in_block else app.columns.shown(app.view)
    result = app.run_op(op_substitute, command, rows, cols)
    if result.level == "info":
        app.set_pattern(command.find, "i" in command.flags)


def _set(app: RegForgeApp, rest: str) -> None:
    col, mark, value = rest.partition("=")
    col = col.strip().upper()
    if not mark or not col:
        raise CommandError("형식: :set COL=VALUE")
    if col not in app.registry:
        raise CommandError(f"없는 열: {col}")
    app.run_op(ops.op_set, Selection(app.target_rows(), [col]), value.strip())


def _shift(app: RegForgeApp, rest: str) -> None:
    usage = ":shift ±AMOUNT"
    words = rest.split()
    if any(w.startswith("--ripple") for w in words):
        raise CommandError("--ripple 은 아직 지원하지 않음")
    if len(words) != 1:
        raise CommandError(f"형식: {usage}")
    app.run_op(ops.op_shift_by, app.target_rows(), _number(words[0], usage))


def _seq(app: RegForgeApp, rest: str) -> None:
    usage = ":seq START [STEP]"
    words = rest.split()
    if len(words) not in (1, 2):
        raise CommandError(f"형식: {usage}")
    app.run_op(ops.op_seq, app.target_rows(), *(_number(w, usage) for w in words))


def _inst(app: RegForgeApp, rest: str) -> None:
    usage = ":inst MAP NAME [@auto|@주소] [dim=N stride=X]"
    words = rest.split()
    if len(words) < 2:
        raise CommandError(f"형식: {usage}")
    offset, options = None, {"dim": 1, "stride": 0}
    for word in words[2:]:
        key, mark, value = word.partition("=")
        if word.startswith("@"):
            offset = None if word == "@auto" else _number(word[1:], usage)
        elif mark and key in options:
            options[key] = _number(value, usage)
        else:
            raise CommandError(f"모르는 옵션 {word} · 형식: {usage}")
    app.run_op(ops.op_inst, words[0], words[1], offset, options["dim"], options["stride"])


def _newmap(app: RegForgeApp, rest: str) -> None:
    usage = ":newmap NAME SIZE"
    words = rest.split()
    if len(words) != 2:
        raise CommandError(f"형식: {usage}")
    app.run_op(ops.op_newmap, words[0], _number(words[1], usage))


def _renmap(app: RegForgeApp, rest: str) -> None:
    if len(rest.split()) != 1:
        raise CommandError("형식: :renmap 새이름")
    app.run_op(ops.op_rename_map, app.session.current, rest)


def _view(app: RegForgeApp, rest: str) -> None:
    if rest not in app.columns.names():
        raise CommandError(f"없는 뷰: {rest} · {' '.join(app.columns.names())}")
    app.set_view(rest)


def _words(rest: str, usage: str) -> list[str]:
    """공백으로 나눈 인자. 공백이 든 경로는 따옴표로 묶는다."""
    try:
        return shlex.split(rest)
    except ValueError:
        raise CommandError(f"따옴표가 닫히지 않음 · 형식: {usage}") from None


def _one_file(rest: str, usage: str) -> str:
    words = _words(rest, usage)
    if len(words) != 1:
        raise CommandError(f"파일 이름 하나가 필요함 · 형식: {usage}")
    return words[0]


def _table_words(rest: str, usage: str, suffixes: tuple[str, ...] = (".csv",)) -> list[str]:
    """정해진 확장자의 파일 이름과 나머지 인자."""
    words = _words(rest, usage)
    # IP 파일 같은 다른 파일을 덮어쓰지 않게 이름을 확인한다
    if not words or not words[0].lower().endswith(suffixes):
        raise CommandError(f"{'이나 '.join(suffixes)} 파일 이름이 필요함 · 형식: {usage}")
    return words


def _export(app: RegForgeApp, rest: str, force: bool = False) -> None:
    usage = ":export 파일.csv [cols=열,열] [flat] [maps]"
    file, *options = _table_words(rest, usage, (".csv", ".html"))
    columns, flags = None, set()
    for word in options:
        if word.startswith("cols=") and columns is None:
            columns = word.removeprefix("cols=").split(",")
        elif word in ("flat", "maps"):
            flags.add(word)
        else:
            raise CommandError(f"모르는 옵션 {word} · 형식: {usage}")
    if options and not file.lower().endswith(".csv"):
        raise CommandError("cols, flat, maps는 .csv에만 쓸 수 있음")
    app.export_file(file, force, columns, "flat" in flags, "maps" in flags)


def _import(app: RegForgeApp, rest: str) -> None:
    usage = ":import 파일.csv [이름] [base=주소]"
    file, *options = _table_words(rest, usage)
    name, base = None, 0
    for word in options:
        if word.startswith("base="):
            base = _number(word.removeprefix("base="), usage)
        elif name is None:
            name = word
        else:
            raise CommandError(f"모르는 옵션 {word} · 형식: {usage}")
    app.import_csv(file, name, base)


def _save(app: RegForgeApp, rest: str) -> bool:
    return app.save_as(_one_file(rest, ":w 이름")) if rest else app.save()


def _write(app: RegForgeApp, rest: str) -> None:
    _save(app, rest)


def _write_force(app: RegForgeApp, rest: str) -> None:
    if rest:
        _save(app, rest)
    else:
        app.save(force=True)


def _edit(app: RegForgeApp, rest: str) -> None:
    app.open_file(_one_file(rest, ":e 파일.reg.yaml"))


def _edit_force(app: RegForgeApp, rest: str) -> None:
    if rest:
        app.open_file(_one_file(rest, ":e! 파일.reg.yaml"), force=True)
    else:
        app.reload()


def _quit(app: RegForgeApp, _: str) -> None:
    if app.session.changes:
        how = ":wq" if app.session.project.path else ":wq 이름"
        app.show(fail(f"저장하지 않은 변경이 있음 · {how} 저장 후 종료 · :q! 버리고 종료"))
    else:
        app.quit()


def _write_quit(app: RegForgeApp, rest: str) -> None:
    if _save(app, rest):
        app.quit()


Command = Callable[["RegForgeApp", str], None]
_TABLE: dict[str, Command] = {
    "w": _write,
    "w!": _write_force,
    "w?": lambda app, _: app.show_yaml(),
    "e": _edit,
    "e!": _edit_force,
    "q": _quit,
    "q!": lambda app, _: app.quit(),
    "wq": _write_quit,
    "set": _set,
    "shift": _shift,
    "seq": _seq,
    "inst": _inst,
    "newmap": _newmap,
    "renmap": _renmap,
    "dropkeys": lambda app, _: app.run_op(ops.op_drop_keys, app.target_rows()),
    "view": _view,
    "check": lambda app, _: app.check(),
    "problems": lambda app, _: app.show_problems(),
    "diff": lambda app, _: app.show_diff(),
    "gen": lambda app, _: app.show_header(),
    "gen!": lambda app, _: app.generate(),
    "csv": lambda app, _: app.show_csv(),
    "export": _export,
    "export!": lambda app, rest: _export(app, rest, force=True),
    "import": _import,
    "filter": lambda app, rest: app.set_filter(rest),
    "f": lambda app, rest: app.set_filter(rest),
    "nofilter": lambda app, _: app.set_filter(""),
    "noh": lambda app, _: app.clear_pattern(),
    "help": lambda app, _: app.do_help(None),
}


def complete(app: RegForgeApp, text: str) -> str:
    """Tab 완성: 명령, 맵, 열, 뷰 이름. 후보들의 공통 앞부분까지 채운다."""
    head, space, word = text.rpartition(" ")
    if not space:
        names = list(_TABLE)
    elif head.startswith("inst"):
        names = list(app.session.project.maps)
    elif head.startswith("view"):
        names = app.columns.names()
    elif head.split()[0].rstrip("!") in ("e", "w", "wq", "export", "import"):
        return text  # 파일 이름은 채우지 않는다
    else:
        names = app.registry.keys()
        word = word.upper()
    found = [n for n in names if n.startswith(word)]
    if not word or not found:
        return text
    common = found[0]
    for name in found:
        while not name.startswith(common):
            common = common[:-1]
    return head + space + common


HELP_COMMANDS = [f":{usage}" for usage, _ in COMMANDS]
