"""Отзыв ученика о работе репетитора: копия в .tutor/reportes.jsonl и предзаполненная Google Form."""
import json
import urllib.parse

from tutorlib import cli, novedades, render, textin
from tutorlib.codigos import BAD_CALL, TutorError

FORMA = "tutor reporte --json '{\"que\": ..., \"esperado\": ..., \"modo\": ...}'"
MODOS = ("empezar", "clase", "explicar", "practicar", "repasar", "progreso", "ajustes", "otro")
ARCHIVO = "reportes.jsonl"


def parse(raw: str, cfg) -> dict:
    try:
        p = json.loads(raw)
    except json.JSONDecodeError:
        raise TutorError(BAD_CALL, "отзыв не JSON. Форма: " + FORMA)
    if not isinstance(p, dict) or set(p) != {"que", "esperado", "modo"}:
        raise TutorError(BAD_CALL, "нужны ровно поля que, esperado, modo. Форма: " + FORMA)
    try:
        out = {"que": textin.field(p["que"], "que", cfg.REPORTE_QUE_MAX, multiline=True),
               "esperado": textin.field(p["esperado"], "esperado", cfg.REPORTE_ESPERADO_MAX, multiline=True)}
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, e.msg)
    if p["modo"] not in MODOS:
        raise TutorError(BAD_CALL, "modo - одно из: " + ", ".join(MODOS))
    return {**out, "modo": p["modo"]}


def url(cfg, r: dict) -> str | None:
    if not cfg.REPORTE_FORM or not all(cfg.REPORTE_CAMPOS):
        return None
    valores = (r["que"], r["esperado"], r["modo"], r["version"])
    q = urllib.parse.urlencode([("usp", "pp_url"), *((f"entry.{e}", v) for e, v in zip(cfg.REPORTE_CAMPOS, valores))])
    return f"{cfg.REPORTE_FORM}?{q}"


def cmd_reporte(ctx, args, _stdin):
    r = parse(args.json or "", ctx.cfg)
    r = {"t": ctx.clock().isoformat(timespec="seconds"), **r, "version": novedades._version(ctx) or "dev"}
    with (ctx.tdir / ARCHIVO).open("a", encoding="utf-8", newline="") as f:   # копия: отзыв не пропадет без сети или формы
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
    enlace = url(ctx.cfg, r)
    if enlace is None:
        msg = "Отзыв не отправлен: отправка пока не подключена. Он сохранен только в папке занятий."
    elif render.abrir(enlace):
        msg = "Форма открыта в браузере: проверь текст и нажми «Отправить»."
    else:
        msg = "Не получилось открыть браузер. Отзыв сохранен; открой ссылку сам: " + enlace
    print(msg, file=ctx.out)
    return 0


def _setup(sub):
    p = sub.add_parser("reporte", usage=FORMA)
    p.add_argument("--json", default=None)
    p.set_defaults(_func=cmd_reporte)


cli.register("reporte", _setup)
