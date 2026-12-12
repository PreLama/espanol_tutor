"""Разбор команд tutor, вывод ошибок одной строкой и log.txt (дизайн 5.5)."""
import argparse
import importlib
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TextIO

from tutorlib.ctx import Config, Ctx, make_ctx
from tutorlib.errors import BAD_CALL, INTERNAL, TutorError

_SUBCOMMANDS: dict[str, Callable] = {}
COMMAND_MODULES: tuple[str, ...] = ("tutorlib.temas", "tutorlib.perfil", "tutorlib.errores", "tutorlib.vocab", "tutorlib.clase", "tutorlib.render", "tutorlib.estado", "tutorlib.anki")


def register(name: str, setup: Callable[[argparse._SubParsersAction], None]) -> None:
    _SUBCOMMANDS[name] = setup


class TutorParser(argparse.ArgumentParser):
    def __init__(self, *a, **kw):
        kw["add_help"] = False
        kw["allow_abbrev"] = False
        super().__init__(*a, **kw)

    def error(self, message):  # английский текст argparse ученику не показывается
        if self.prog == "tutor":
            raise TutorError(BAD_CALL, "неизвестная команда. Команды: " + ", ".join(_SUBCOMMANDS))
        form = " ".join(self.format_usage().removeprefix("usage: ").split())
        raise TutorError(BAD_CALL, "неверный вызов. Форма: " + form)

    def parse_known_args(self, args=None, namespace=None):
        ns, extra = super().parse_known_args(args, namespace)
        if extra and self.prog != "tutor":  # иначе о лишних аргументах сообщит корень и форма потеряется
            self.error("extra")
        return ns, extra


def build_parser() -> argparse.ArgumentParser:
    for m in COMMAND_MODULES:
        importlib.import_module(m)
    p = TutorParser(prog="tutor")
    sub = p.add_subparsers(dest="_cmd", required=True, parser_class=TutorParser)
    for setup in _SUBCOMMANDS.values():
        setup(sub)
    return p


def log_failure(root: Path | None, sub: str, code: int, exc: BaseException) -> None:
    try:
        if root is None or not (root / ".tutor").is_dir():
            return
        frames = [f for f in traceback.extract_tb(exc.__traceback__) if not f.filename.startswith("<")]
        where = f"{os.path.basename(frames[-1].filename)}:{frames[-1].lineno}" if frames else "-:0"
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(root / ".tutor" / "log.txt", "a", encoding="utf-8") as f:
            f.write(f"{ts} {sub} {code} {type(exc).__name__} {where}\n")
    except OSError:
        pass


def main(argv: list[str], cfg: Config, *, ctx_factory: Callable[[], Ctx] | None = None,
         stdin: TextIO | None = None) -> int:
    factory = ctx_factory or (lambda: make_ctx(cfg, os.environ, Path.cwd()))
    ctx = None
    try:
        if argv[:2] in (["tema", "buscar"], ["vocab", "quitar"]) and "--" not in argv:
            argv = [*argv[:2], "--", *argv[2:]]  # свободный текст: «-mente» - не опция
        args = build_parser().parse_args(argv)
        ctx = factory()
        ctx.cmd = _sub(argv)
        s = getattr(args, "_stdin", False)
        want = s(args) if callable(s) else bool(s)
        text = (stdin or sys.stdin).read() if want else None
        return args._func(ctx, args, text)
    except TutorError as e:
        print(f"{e.line} (код {e.code})", file=ctx.out if ctx else sys.stdout)
        return e.code
    except Exception as e:
        sub = _sub(argv)
        if sub != "estado":
            root = ctx.root if ctx else None
            if root is None:
                try:
                    root = factory().root
                except Exception:
                    pass
            log_failure(root, sub, INTERNAL, e)
        print("внутренняя ошибка репетитора (код 13)", file=ctx.out if ctx else sys.stdout)
        return INTERNAL


def _sub(argv: list[str]) -> str:
    return argv[0] if argv and argv[0] in _SUBCOMMANDS else "-"
