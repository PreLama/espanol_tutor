"""Разбор команд tutor, вывод ошибок одной строкой и log.txt (дизайн 5.5)."""
import argparse
import contextlib
import importlib
import os
import sys
from pathlib import Path
from typing import Callable, TextIO

from tutorlib.ctx import Config, Ctx, make_ctx
from tutorlib.codigos import BAD_CALL, INTERNAL, TutorError, log_failure

_SUBCOMMANDS: dict[str, Callable] = {}
COMMAND_MODULES: tuple[str, ...] = ("tutorlib.temas", "tutorlib.perfil", "tutorlib.errores", "tutorlib.vocab", "tutorlib.clase", "tutorlib.render", "tutorlib.estado", "tutorlib.anki", "tutorlib.reporte", "tutorlib.libros", "tutorlib.servidor")
OCULTAS = ("servidor",)   # служебные команды: в списке команд для модели их нет


def register(name: str, setup: Callable[[argparse._SubParsersAction], None]) -> None:
    _SUBCOMMANDS[name] = setup


class TutorParser(argparse.ArgumentParser):
    def __init__(self, *a, **kw):
        kw["add_help"] = False
        kw["allow_abbrev"] = False
        super().__init__(*a, **kw)

    def error(self, _message):  # английский текст argparse ученику не показывается
        if self.prog == "tutor":
            raise TutorError(BAD_CALL, "неизвестная команда. Команды: " + ", ".join(k for k in _SUBCOMMANDS if k not in OCULTAS))
        form = " ".join(self.format_usage().removeprefix("usage: ").split())
        raise TutorError(BAD_CALL, "неверный вызов. Форма: " + form)

    def parse_known_args(self, args=None, namespace=None):
        if self.prog == "tutor" and args is not None and not args:
            raise TutorError(BAD_CALL, "не указана команда. Команды: " + ", ".join(k for k in _SUBCOMMANDS if k not in OCULTAS))
        ns, extra = super().parse_known_args(args, namespace)
        if extra and self.prog != "tutor":  # иначе о лишних аргументах сообщит корень и форма потеряется
            self.error("extra")
        return ns, extra


LIBRES = (["tema", "buscar"], ["vocab", "quitar"], ["vocab", "etiquetar"], ["vocab", "nota"])
LIBRES_CON_OPCIONES = {("vocab", "buscar"): {"--limite": 1}, ("vocab", "para_ejercicio"): {"-n": 1, "--contraste": 0}}   # опция: сколько значений


def libre(argv: list[str]) -> list[str]:
    """Свободный текст в аргументах («-mente», «-marcha3») - не опции: перед ним ставится --.
    У команд со своими опциями они остаются опциями до и после текста: известные уходят вперед, остальное - после --."""
    if argv[:2] in LIBRES:
        return [*argv[:2], "--", *argv[2:]] if "--" not in argv else argv
    if (known := LIBRES_CON_OPCIONES.get(tuple(argv[:2]))) is None or "--" in argv:
        return argv
    opts, rest, i = [], [], 2
    while i < len(argv):
        k = known.get(argv[i])
        if k is None:
            rest.append(argv[i])
        else:
            opts += argv[i:i + 1 + k]
            i += k
        i += 1
    return [*argv[:2], *opts, "--", *rest] if any(x.startswith("-") and len(x) > 1 for x in rest) else argv


def build_parser() -> argparse.ArgumentParser:
    for m in COMMAND_MODULES:
        importlib.import_module(m)
    p = TutorParser(prog="tutor")
    sub = p.add_subparsers(dest="_cmd", required=True, parser_class=TutorParser)
    for setup in _SUBCOMMANDS.values():
        setup(sub)
    return p


def main(argv: list[str], cfg: Config, *, ctx_factory: Callable[[], Ctx] | None = None,
         stdin: TextIO | None = None) -> int:
    factory = ctx_factory or (lambda: make_ctx(cfg, os.environ, Path.cwd()))
    ctx = None
    try:
        args = build_parser().parse_args(libre(argv))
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
        root = ctx.root if ctx else None
        if root is None:
            with contextlib.suppress(Exception):
                root = factory().root
        log_failure(root, sub, INTERNAL, e)
        print("внутренняя ошибка репетитора (код 13)", file=ctx.out if ctx else sys.stdout)
        return INTERNAL


def _sub(argv: list[str]) -> str:
    return argv[0] if argv and argv[0] in _SUBCOMMANDS else "-"
