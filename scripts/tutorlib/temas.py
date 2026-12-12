"""Статусы тем, уровень, зона, «на потом», личные темы (дизайн 5.3)."""
from datetime import timedelta, tzinfo

from tutorlib import cli, curriculum, store, textin
from tutorlib.dias import local_day, parse_iso, utc_iso
from tutorlib.errors import BAD_CALL, TutorError

LEVELS = ("A1", "A2", "B1", "B2")
ESTADOS = ("nuevo", "visto", "practicando", "dominado")


def entry(state: dict, tid: str) -> dict:
    return state["temas"].setdefault(tid, {"estado": "nuevo", "bases": [], "res": []})


def _estado(state: dict, tid: str) -> str:
    return state["temas"].get(tid, {}).get("estado", "nuevo")


def practicada(e: dict) -> bool:   # был блок практики, не лесенка
    return any(not x.get("pl") for x in e.get("res", []))


def recompute(e: dict, cfg, tz: tzinfo) -> str:
    res = e["res"]
    bad = lambda xs: sum(x["r"] != "ok" for x in xs)
    if e.get("estado") == "dominado":
        return "practicando" if bad(res[-cfg.ROLLBACK_LAST:]) >= cfg.ROLLBACK_FAIL else "dominado"
    oks = [x for x in res[-cfg.DOMINADO_LAST:] if x["r"] == "ok"]
    ts = sorted(parse_iso(x["t"]) for x in oks)
    # два блока вокруг границы дня - не два дня: между первым и последним ok нужен разрыв
    if len(oks) >= cfg.DOMINADO_OK and len({local_day(t, tz, cfg.DAY_START_H) for t in ts}) >= cfg.DOMINADO_DAYS \
            and ts[-1] - ts[0] >= timedelta(hours=cfg.DOMINADO_GAP_H):
        return "dominado"
    if len(res) >= cfg.PRACTICANDO_MIN and any(x["r"] == "ok" for x in res):
        return "practicando"
    return "visto" if e["bases"] or practicada(e) else "nuevo"


def add_result(state, tid, r: str, t: str, placement: bool, cfg, tz: tzinfo) -> str:
    e = entry(state, tid)
    e["res"].append({"t": t, "r": r, "pl": placement})
    bases = set(e["bases"])
    if placement:
        if r == "ok":
            bases.add("probado")
        else:
            bases.discard("inferido")
    e["bases"] = sorted(bases)
    e["estado"] = recompute(e, cfg, tz)
    return e["estado"]


def on_clase(state, tid) -> None:
    e = entry(state, tid)
    e["bases"] = sorted(set(e["bases"]) | {"clase"})
    if e["estado"] == "nuevo":
        e["estado"] = "visto"
    state["luego"] = [x for x in state["luego"] if x["tema"] != tid]


def nivel_info(state, cur, cfg) -> dict:
    nivel = state["perfil"].get("nivel")
    ids = [t.id for t in cur.values() if t.nivel == nivel and not t.deprecated]
    checked = sum(1 for tid in ids if state["temas"].get(tid, {}).get("res"))
    pct = None
    # practicando не снимается после провалов: «уверенно» считает только dominado
    dom = sum(_estado(state, tid) == "dominado" for tid in ids)
    if nivel and ids and checked >= cfg.LEVEL_MIN_CHECKED:
        pct = 100 * dom // len(ids)
    return {"nivel": nivel, "checked": checked, "pct": pct, "dom": dom, "total": len(ids),
            "sobre_umbral": pct is not None and pct > cfg.LEVEL_UP_PCT and nivel != LEVELS[-1]}


def nivel_texto(info) -> str:
    if not info["nivel"]:
        return "уровень не задан"
    # счет вместо процента: по 17-37 темам процент выглядел бы точнее, чем он есть (аудит методики, placement-4)
    return f"в работе: {info['nivel']}" if info["pct"] is None else f"{info['nivel']}: уверенно {info['dom']} из {info['total']} тем"


def _faltan(state, cur, tid) -> list[str]:
    out = []
    for r in cur[tid].requiere:
        rid = curriculum.resolve(cur, r) or r
        if _estado(state, rid) == "nuevo" and rid not in out:
            out.append(rid)
    return out


def zona(state, cur, tid, nivel) -> tuple[bool, list[str]]:
    if tid.startswith("p:"):
        return True, []
    faltan = _faltan(state, cur, tid)
    # предпосылки держат только еще не начатую тему; начатой они идут подсказкой для мини-объяснения
    libre = not faltan or _estado(state, tid) != "nuevo"
    return LEVELS.index(cur[tid].nivel) <= LEVELS.index(nivel or "A1") and libre, faltan


def luego_add(state, tid, t) -> None:
    if not any(x["tema"] == tid for x in state["luego"]):
        state["luego"].append({"tema": tid, "t": t})


def luego_listos(state, cur, nivel) -> list[str]:
    return [x["tema"] for x in state["luego"] if zona(state, cur, x["tema"], nivel)[0]]


def ensure_personal(state, es: str, ru: str | None, nivel: str, t: str) -> str:
    pid = "p:" + textin.slug(es)
    state["personales"].setdefault(pid, {"es": es, "ru": ru, "nivel": nivel, "t": t})
    return pid


def resolve_id(state, cur, raw) -> str | None:
    if raw.startswith("p:"):
        return raw if raw in state["personales"] else None
    return curriculum.resolve(cur, raw)


def _nuevo_id(cur, tid):
    if tid in cur and cur[tid].deprecated:
        new = curriculum.resolve(cur, tid)
        if new and new != tid:
            return new
    return tid


def canon(state, cur) -> None:
    for old in list(state["temas"]):
        new = _nuevo_id(cur, old)
        if new == old:
            continue
        a = state["temas"].pop(old)
        b = state["temas"].get(new)
        if b is None:
            state["temas"][new] = a
            continue
        b["bases"] = sorted(set(a["bases"]) | set(b["bases"]))
        b["res"] = sorted(a["res"] + b["res"], key=lambda x: x["t"])
        b["estado"] = max(a["estado"], b["estado"], key=ESTADOS.index)
    luego, seen = [], set()
    for x in state["luego"]:
        x["tema"] = _nuevo_id(cur, x["tema"])
        if x["tema"] not in seen:
            seen.add(x["tema"])
            luego.append(x)
    state["luego"] = luego
    for c in state["clases"]:
        c["temas"] = [_nuevo_id(cur, x) for x in c["temas"]]


def _linea(state, cur, tid, nivel) -> str:
    e = state["temas"].get(tid, {"estado": "nuevo", "bases": []})
    if tid.startswith("p:"):
        p = state["personales"][tid]
        nombre, tnivel, trampa = p["es"] + (f" / {p['ru']}" if p.get("ru") else ""), p["nivel"], None
    else:
        t = cur[tid]
        nombre, tnivel, trampa = f"{t.es} / {t.ru}", t.nivel, t.ru_trampas
    parts = [tid, nombre, tnivel, e["estado"] + (f" ({', '.join(e['bases'])})" if e["bases"] else "")]
    if "clase" in e["bases"]:
        parts.append("было на уроке")
    ok, faltan = zona(state, cur, tid, nivel)
    if ok:
        parts.append("в зоне" + (", нужны " + ", ".join(faltan) if faltan else ""))
    else:
        why = []
        if LEVELS.index(tnivel) > LEVELS.index(nivel or "A1"):
            why.append(f"уровень {tnivel}")
        if faltan:
            why.append("нужны " + ", ".join(faltan))
        parts.append("рано: " + "; ".join(why))
    if trampa:
        parts.append(f"ловушка: {trampa}")
    return " | ".join(parts)


def cmd_tema_buscar(ctx, args, _stdin):
    try:
        texto = textin.field(" ".join(args.texto), "texto", ctx.cfg.FIELD_MAX)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, e.msg) from None
    cur = curriculum.load(ctx.curriculum_path)
    state = store.load(ctx).state
    canon(state, cur)
    ids = curriculum.buscar(cur, state["personales"], texto, ctx.cfg.SEARCH_LIMIT)
    nivel = state["perfil"].get("nivel")
    lines = [_linea(state, cur, tid, nivel) for tid in ids]
    if ids and ids[0] in cur:   # объем - только у лучшего совпадения: остальные строки нужны для выбора id
        lines[0] += f" | объем: {cur[ids[0]].suma}"
    print("\n".join(lines) or "совпадений нет", file=ctx.out)
    return 0


def cmd_luego_add(ctx, args, _stdin):
    cur = curriculum.load(ctx.curriculum_path)
    tid = curriculum.resolve(cur, args.id)
    if tid is None:
        raise TutorError(BAD_CALL, "в «на потом» - только темы справочника: найди id через tutor tema buscar <текст>")

    def mutate(d):
        canon(d.state, cur)
        luego_add(d.state, tid, utc_iso(ctx.clock()))
    _, marks = store.write_cycle(ctx, mutate)
    print("\n".join([f"в «на потом»: {tid}", *marks]), file=ctx.out)
    return 0


def _setup_tema(sub):
    p = sub.add_parser("tema").add_subparsers(dest="_tema", required=True)
    b = p.add_parser("buscar")
    b.add_argument("texto", nargs="+")
    b.set_defaults(_func=cmd_tema_buscar)


def _setup_luego(sub):
    p = sub.add_parser("luego").add_subparsers(dest="_luego", required=True)
    a = p.add_parser("add")
    a.add_argument("id")
    a.set_defaults(_func=cmd_luego_add)


cli.register("tema", _setup_tema)
cli.register("luego", _setup_luego)


def estados(state: dict, cur: dict) -> dict[str, str]:
    """Статусы тем справочника и личных; запись под старым id читается для его замены (5.3)."""
    out = {tid: state["temas"].get(tid, {}).get("estado", "nuevo") for tid, t in cur.items() if not t.deprecated}
    for tid in state["personales"]:
        out[tid] = state["temas"].get(tid, {}).get("estado", "nuevo")
    for old, e in state["temas"].items():
        if old in cur and cur[old].deprecated:
            new = curriculum.resolve(cur, old)
            if new and new in out and new not in state["temas"]:
                out[new] = e.get("estado", "nuevo")
    return out
