"""명령줄 도구. TUI 사양 15장."""

import argparse
import json
import sys
from pathlib import Path

from .core import numfmt
from .core import project as projects
from .core.io_yaml import LoadError, dumps, loads
from .core.model import Project, ProjectConfig, Top
from .core.ops import IDENT
from .core.sample import DEFAULT_REGS, make_sample
from .core.validate import validate

SUFFIX = ".reg.yaml"


def _say(text: str) -> None:
    print(text)


def _fail(text: str) -> int:
    print(text, file=sys.stderr)
    return 1


def _reason(error: Exception) -> str:
    return error.strerror if isinstance(error, OSError) and error.strerror else str(error)


# ---- 명령 ----------------------------------------------------------------
def cmd_check(args: argparse.Namespace) -> int:
    failed, report = False, []
    for file in args.files:
        try:
            issues = validate(projects.load(file, args.config))
        except (LoadError, OSError) as e:
            failed = True
            rule, line = getattr(e, "id", None), getattr(e, "line", None)
            report.append({"file": file, "id": rule, "level": "error", "path": None,
                           "message": getattr(e, "message", _reason(e)), "line": line})  # fmt: skip
            if not args.json:
                _say(f"{file} · 열 수 없음 · {_reason(e)}")
            continue
        failed |= issues.errors > 0
        for issue in issues.all:
            report.append({"file": file, "id": issue.id, "level": issue.level,
                           "path": issue.path, "message": issue.message})  # fmt: skip
            if not args.json:
                mark = "오류" if issue.level == "error" else "경고"
                _say(f"{file}: {mark} {issue.id} {issue.path} · {issue.message}")
        if not args.json:
            _say(f"{file} · 오류 {issues.errors} · 경고 {issues.warnings}")
    if args.json:
        _say(json.dumps(report, ensure_ascii=False, indent=2))
    return int(failed)


def cmd_new(args: argparse.Namespace) -> int:
    path = Path(args.file)
    name = path.name.removesuffix(SUFFIX)
    if not path.name.endswith(SUFFIX) or not IDENT.fullmatch(name):
        return _fail(f"{path.name} · 파일 이름은 IP이름{SUFFIX} 형태여야 함")
    project = Project(None, name, Top(name, 0, []), {}, ProjectConfig())
    try:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(dumps(project))
    except FileExistsError:
        return _fail(f"{path} · 이미 있는 파일 · 덮어쓰지 않음")
    except OSError as e:
        return _fail(f"{path} · 만들 수 없음 · {_reason(e)}")
    _say(f"{path} · 만듦 · regforge {path} 로 열기")
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    from .tui.app import RegForgeApp

    try:
        if args.file:
            project = projects.load(args.file, args.config)
        else:
            project = projects.blank(args.config)
    except (LoadError, OSError) as e:
        return _fail(f"{args.file or '빈 화면'} · 열 수 없음 · {_reason(e)}")
    app = RegForgeApp(project, args.config)
    app.run()
    return app.return_code or 0


def cmd_gen(args: argparse.Namespace) -> int:
    from . import gen

    try:
        paths = gen.generate(projects.load(args.file, args.config), args.only)
    except (LoadError, OSError, gen.GenError) as e:
        return _fail(f"{args.file} · 생성하지 못함 · {_reason(e)}")
    for path in paths:
        _say(str(path))
    _say(f"{args.file} · {len(paths)}개 생성")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    from .core import io_table

    out = Path(args.out)
    if not out.name.endswith(SUFFIX):
        return _fail(f"{out.name} · 파일 이름은 이름{SUFFIX} 형태여야 함")
    if out.exists():
        return _fail(f"{out} · 이미 있는 파일 · 덮어쓰지 않음")
    try:
        config = projects.load_config(
            Path(args.config) if args.config else projects.find_config(out.parent)
        )
        base = numfmt.parse(args.base) if args.base else None
        name = args.ip or out.name.removesuffix(SUFFIX)
        if args.map:
            result = io_table.import_mapped(
                args.source, args.map, args.ip, base, args.dedupe, config
            )
        else:
            result = io_table.import_sheet(args.source, name, base or 0, args.dedupe, config)
        text = dumps(result.project)
        project = loads(text, config)  # 파일을 다시 열었을 때와 같은 오류를 알린다
        projects.write_atomically(out, text)
    except io_table.TableError as e:
        for problem in e.problems:
            print(f"{args.source}: {problem}", file=sys.stderr)
        return _fail(f"{args.source} · 문제 {len(e.problems)}개 · 파일을 만들지 않음")
    except (LoadError, OSError, ValueError) as e:
        return _fail(f"{args.source} · 가져오지 못함 · {_reason(e)}")
    for warning in result.warnings:
        _say(f"{args.source}: 경고 {warning}")
    issues = validate(project)
    registers = sum(len(m.registers) for m in project.maps.values())
    _say(f"{out} · 맵 {len(project.maps)} · 레지스터 {registers} · "
         f"오류 {issues.errors} · 경고 {issues.warnings}")  # fmt: skip
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from . import gen
    from .core import io_table

    if (args.cols is not None or args.flat or args.maps) and args.kind not in ("csv", "sheet"):
        return _fail("--cols, --flat, --maps는 csv와 sheet에만 쓸 수 있음")
    try:
        project = projects.load(args.file, args.config)
        if args.kind == "html":
            gen.export_html(project, Path(args.out))
        elif args.kind != "csv_legacy":
            try:
                columns = None if args.cols is None else args.cols.split(",")
                io_table.export_sheet(project, args.out, columns, args.flat, args.maps)
            except io_table.TableError as e:
                return _fail(f"{args.file} · {e}")
        else:
            mapping = args.map or gen.legacy_mapping(project)
            if mapping is None:
                return _fail("매핑 없음 · --map 으로 지정하거나 outputs의 csv_legacy에 적기")
            io_table.export_legacy(project, mapping, args.out)
    except io_table.TableError as e:
        return _fail("\n".join(e.problems))
    except (LoadError, OSError, gen.GenError) as e:
        return _fail(f"{args.file} · 내보내지 못함 · {_reason(e)}")
    _say(f"{args.out} · 내보냄")
    return 0


def cmd_sample(args: argparse.Namespace) -> int:
    path = Path(args.file)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(dumps(make_sample(args.regs)))
    except FileExistsError:
        return _fail(f"{path} · 이미 있는 파일 · 덮어쓰지 않음")
    except OSError as e:
        return _fail(f"{path} · 만들 수 없음 · {_reason(e)}")
    _say(f"{path} · 만듦")
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    from .bench import run

    try:
        return run(args.file)
    except (LoadError, OSError) as e:
        return _fail(f"{args.file} · 열 수 없음 · {_reason(e)}")


# ---- 인자 ----------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="regforge", description="레지스터 맵 편집기와 생성기")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, run, help: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help)
        sub.set_defaults(run=run)
        return sub

    check = add("check", cmd_check, "검사만 한다. 오류가 있으면 종료 코드 1")
    check.add_argument("files", nargs="+", metavar="FILE")
    check.add_argument("--json", action="store_true")
    check.add_argument("--config", metavar="PATH")

    def add_config(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--config", metavar="PATH", help="공용 설정 파일")

    open_ = add("open", cmd_open, "화면으로 연다. regforge FILE 과 같다. FILE이 없으면 빈 화면")
    open_.add_argument("file", metavar="FILE", nargs="?")
    add_config(open_)

    gen = add("gen", cmd_gen, "공용 설정의 outputs를 생성한다")
    gen.add_argument("file", metavar="FILE")
    gen.add_argument("--only", metavar="KIND", help="한 종류만. 예: c_header")
    add_config(gen)

    import_ = add("import", cmd_import, "엑셀이나 CSV를 IP 파일로 바꾼다")
    import_.add_argument("source", metavar="SRC")
    import_.add_argument("--out", required=True, metavar="NAME.reg.yaml")
    import_.add_argument("--ip", metavar="NAME", help="IP 이름. 없으면 출력 파일 이름")
    import_.add_argument("--base", metavar="ADDR", help="절대 주소. 없으면 0x0")
    import_.add_argument("--map", metavar="import_map.yaml", help="형식이 다른 표의 열 매핑")
    import_.add_argument("--dedupe", action="store_true", help="내용이 같은 맵을 합친다")
    add_config(import_)

    export = add("export", cmd_export, "표나 HTML 문서로 내보낸다")
    export.add_argument("kind", choices=["sheet", "csv", "csv_legacy", "html"])
    export.add_argument("file", metavar="FILE")
    export.add_argument("out", metavar="OUT")
    export.add_argument("--map", metavar="import_map.yaml", help="csv_legacy의 매핑")
    export.add_argument("--cols", metavar="NAME,BITS,…", help="csv와 sheet에 쓸 열과 순서")
    export.add_argument(
        "--flat",
        action="store_true",
        help="이름과 포트의 대괄호를 밑줄로: test[4:0] → test_4_0",
    )
    export.add_argument(
        "--maps", action="store_true", help="인스턴스로 펼치지 않고 맵마다 한 번만 내보내기"
    )
    add_config(export)

    sample = add("sample", cmd_sample, "성능 시험용 큰 샘플을 만든다")
    sample.add_argument("file", metavar="OUT.reg.yaml")
    sample.add_argument("--regs", type=int, default=DEFAULT_REGS)

    bench = add("bench", cmd_bench, "성능 기준 항목을 잰다")
    bench.add_argument("file", metavar="FILE")

    new = add("new", cmd_new, "빈 IP 파일을 만든다")
    new.add_argument("file", metavar="NAME.reg.yaml")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        argv = ["open"]  # vim처럼 빈 화면으로 시작한다
    if argv[0].endswith((".yaml", ".yml")):
        argv = ["open", *argv]
    args = build_parser().parse_args(argv)
    return args.run(args)
