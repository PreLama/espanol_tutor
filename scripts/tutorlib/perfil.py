"""Профиль ученика и знакомство; perfil set (дизайн 5.2, 5.3)."""
from typing import Callable

from tutorlib import anki, cli, curriculum, store, temas, textin
from tutorlib.codigos import BAD_CALL, TutorError

ANKETA = ("nombre", "genero", "escuela", "nivel_curso", "estudia", "objetivos")
OBJETIVOS = ("vida", "dele", "trabajo", "viajes")
FORMA = "форма: perfil set поле=значение ..."
ESPANOL_POR_NIVEL = {"A1": "ru", "A2": "ru", "B1": "mixto", "B2": "es"}


def _one_of(*allowed: str) -> Callable[[str], str]:
    def parse(v: str) -> str:
        if v not in allowed:
            raise textin.Invalid("допустимо " + ", ".join(allowed))
        return v
    return parse


def _objetivos(v: str) -> list[str]:
    out = []
    for x in (p.strip() for p in v.split(",")):
        if x not in OBJETIVOS:
            raise textin.Invalid("допустимо через запятую " + ", ".join(OBJETIVOS))
        if x not in out:
            out.append(x)
    return out


def _text(v: str) -> str:
    return v


FIELDS: dict[str, Callable[[str], object]] = {
    "nombre": _text, "genero": _one_of("f", "m"), "trato": _one_of("ty", "vy"),
    "escuela": _text, "nivel_curso": _one_of(*temas.LEVELS), "unidad": _text, "estudia": _text,
    "objetivos": _objetivos, "trabajo": _text,
    "nivel": _one_of(*temas.LEVELS), "espanol": _one_of("ru", "mixto", "es"),
    "vocab_modo": _one_of("builtin", "anki"), "anki_mazo": _text, "anki_perfil": _text,
    "onboarding": _one_of("listo"),
}


def _parse(pairs, cfg) -> dict[str, object]:
    vals = {}
    for k, v in pairs:
        if k not in FIELDS:
            raise TutorError(BAD_CALL, f"неизвестное поле {k}, поля: {', '.join(FIELDS)}; {FORMA}")
        try:
            vals[k] = FIELDS[k](textin.field(v, k, cfg.FIELD_MAX))
        except textin.Invalid as e:
            msg = e.msg if e.msg.startswith(k) else f"{k}: {e.msg}"
            raise TutorError(BAD_CALL, f"{msg}; {FORMA}") from None
    return vals


def apply_inferido(state, cur, nivel) -> None:
    top = temas.LEVELS.index(nivel)
    for t in curriculum.vivos(cur):
        e = state["temas"].get(t.id)
        if temas.LEVELS.index(t.nivel) < top:
            if e is None or (not e["bases"] and not e["res"]):
                e = temas.entry(state, t.id)
                e["estado"], e["bases"] = "visto", ["inferido"]
        elif e is not None and "inferido" in e["bases"]:
            e["bases"] = [b for b in e["bases"] if b != "inferido"]
            if not e["bases"] and e["estado"] == "visto" and not temas.practicada(e):
                e["estado"] = "nuevo"


def set_fields(d: store.Datos, cur, pairs: list[tuple[str, str]], ctx) -> list[str]:
    state = d.state
    temas.canon(state, cur, ctx.cfg, ctx.tz)
    vals = _parse(pairs, ctx.cfg)
    p = state["perfil"]
    if "onboarding" in vals and not (vals.get("nivel") or vals.get("nivel_curso") or p.get("nivel")):
        raise TutorError(BAD_CALL, "onboarding=listo только с уровнем: perfil set nivel=A2 onboarding=listo")
    antes = p.get("onboarding") == "listo"
    esp_viejo = ESPANOL_POR_NIVEL.get(p.get("nivel"))   # espanol, взятый по умолчанию от прежнего уровня
    if store.is_anki(p) and vals.get("vocab_modo") == "builtin":
        anki.volver_a_builtin(d.vocab)  # под замком, вместе со сменой режима (5.6)
    for k, v in vals.items():
        if k != "onboarding":
            p[k] = v
    if not antes:
        nivel = vals.get("nivel") or vals.get("nivel_curso")
        if "nivel_curso" in vals and "nivel" not in vals:
            p["nivel"] = nivel
        if nivel:
            apply_inferido(state, cur, nivel)
            if "espanol" not in vals and p.get("espanol") in (None, esp_viejo):  # выбранный руками espanol не трогаем
                p["espanol"] = ESPANOL_POR_NIVEL[nivel]
    if "onboarding" in vals:
        p["onboarding"] = "listo"
    return ["профиль записан: " + ", ".join(vals)]


def onboarding(state) -> str:
    p = state["perfil"]
    if p.get("onboarding") == "listo":
        return "listo"
    filled = any(p.get(k) not in (None, []) for k in (*ANKETA, "trabajo", "nivel"))
    pl = any(r.get("pl") for e in state["temas"].values() for r in e.get("res", []))
    return "parcial" if filled or p.get("trato", "ty") != "ty" or pl else "pendiente"


def anketa_faltan(state) -> list[str]:
    p = state["perfil"]
    out = [k for k in ANKETA if p.get(k) in (None, [])]
    if "trabajo" in (p.get("objetivos") or []) and not p.get("trabajo"):
        out.append("trabajo")
    return out


def placement(state, cur) -> list[tuple[str, str, bool]]:
    rows = [(r["t"], tid, r["r"] == "ok") for tid, e in state["temas"].items() if tid in cur
            for r in e.get("res", []) if r.get("pl")]
    return [(tid, cur[tid].nivel, ok) for _, tid, ok in sorted(rows, key=lambda x: x[0])]


def cmd_perfil_set(ctx, args, _stdin):
    pairs = []
    for raw in args.pares:
        k, eq, v = raw.partition("=")
        if not eq:
            raise TutorError(BAD_CALL, f"в паре нет знака «=»; {FORMA}")
        pairs.append((k, v))
    cur = curriculum.load(ctx.curriculum_path)
    # чтение вне замка - только решение, нужен ли precheck; настоящая смена режима проверяется в set_fields под замком
    a_anki = dict(pairs).get("vocab_modo") == "anki" and not store.is_anki(store.load(ctx).state["perfil"])
    if a_anki:
        anki.precheck_switch(ctx)  # до замка: отказ отменяет весь вызов
    lines, marks = store.write_cycle(ctx, lambda d: set_fields(d, cur, pairs, ctx))
    print("\n".join([*lines, *marks, *(anki.send_pending(ctx) if a_anki else [])]), file=ctx.out)
    return 0


def _setup(sub):
    p = sub.add_parser("perfil").add_subparsers(dest="_perfil", required=True)
    s = p.add_parser("set")
    s.add_argument("pares", nargs="+")
    s.set_defaults(_func=cmd_perfil_set)


cli.register("perfil", _setup)
