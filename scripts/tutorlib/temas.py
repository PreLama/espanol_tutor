"""Статусы тем, уровень, зона, «на потом», личные темы (дизайн 5.3)."""
from datetime import timedelta, tzinfo

from tutorlib import cli, curriculum, dias, store, textin
from tutorlib.dias import local_day, parse_iso, utc_iso
from tutorlib.codigos import BAD_CALL, TutorError

LEVELS = curriculum.LEVELS
ESTADOS = ("nuevo", "visto", "practicando", "dominado")


def entry(state: dict, tid: str) -> dict:
    return state["temas"].setdefault(tid, {"estado": "nuevo", "bases": [], "res": []})


def _entrada(state: dict, cur, tid: str) -> dict:
    """Запись темы для чтения: под живым id, иначе под старым (5.3); пишет только canon."""
    t = state["temas"]
    c = curriculum.canonical(cur, tid)
    for k in (c, tid):
        if k in t:
            return t[k]
    return next((e for k, e in t.items() if k in cur and cur[k].deprecated and curriculum.canonical(cur, k) == c), {})


def _estado(state: dict, cur, tid: str) -> str:
    return _entrada(state, cur, tid).get("estado", "nuevo")


def practicada(e: dict) -> bool:   # был блок практики, не лесенка
    return any(not x.get("pl") for x in e.get("res", []))


def _serie(res: list, cfg) -> tuple[list, list]:
    """Верные в окне из 5 блоков и моменты верных, по которым меряются дни и разрыв для «уверенно»."""
    oks = [x for x in res[-cfg.DOMINADO_LAST:] if x["r"] == "ok"]
    # разрыв меряется и по всей серии верных после последнего провала: иначе у занимающегося каждый день
    # окно из 5 блоков съезжает, недели в нем нет, и тема не становится «уверенно» никогда (аудит темпа)
    ult = max((i for i, x in enumerate(res) if x["r"] != "ok"), default=-1)
    return oks, sorted(parse_iso(x["t"]) for x in [*oks, *res[ult + 1:]])


def recompute(e: dict, cfg, tz: tzinfo) -> str:
    res = e["res"]
    def bad(xs):
        return sum(x["r"] != "ok" for x in xs)
    if e.get("estado") == "dominado":
        return "practicando" if bad(res[-cfg.ROLLBACK_LAST:]) >= cfg.ROLLBACK_FAIL else "dominado"
    oks, ts = _serie(res, cfg)
    # два блока вокруг границы дня - не два дня: между первым и последним ok нужен разрыв
    if len(oks) >= cfg.DOMINADO_OK and len({local_day(t, tz, cfg.DAY_START_H) for t in ts}) >= cfg.DOMINADO_DAYS \
            and ts[-1] - ts[0] >= timedelta(hours=cfg.DOMINADO_GAP_H):
        return "dominado"
    if len(res) >= cfg.PRACTICANDO_MIN and any(x["r"] == "ok" for x in res):
        return "practicando"
    return "visto" if e["bases"] or practicada(e) else "nuevo"


def falta_dominado(e: dict, cfg, tz: tzinfo, now) -> str | None:
    """Чего «тренируем» не хватает до «уверенно»: условия recompute по сегодняшним результатам."""
    if e.get("estado") != "practicando":
        return None
    hoy = utc_iso(now)
    res, k = list(e["res"]), 0
    while sum(x["r"] == "ok" for x in res[-cfg.DOMINADO_LAST:]) < cfg.DOMINADO_OK:   # верные сегодня, пока окно не наберется
        res.append({"t": hoy, "r": "ok"})
        k += 1
    ts = _serie(res, cfg)[1]
    # дни и неделя - по серии после добавленных верных: окно съезжает, и старые верные из счета уходят
    dias_ok = {local_day(t, tz, cfg.DAY_START_H) for t in ts[:len(ts) - k]}
    falta = [f"верных блоков еще {k}"] if k else []
    if (d := cfg.DOMINADO_DAYS - len(dias_ok)) > 0:
        falta.append(f"дней с верным блоком еще {d}")
    hasta = ts[0] + timedelta(hours=cfg.DOMINADO_GAP_H)
    if hasta > now:
        falta.append(f"последний верный не раньше {hasta.astimezone(tz):%d.%m %H:%M}")
    return "до уверенно: " + ", ".join(falta) if falta else None


def add_result(state, tid, r: str, t: str, placement: bool, cfg, tz: tzinfo, extra: dict | None = None) -> str:
    e = entry(state, tid)
    e["res"].append({"t": t, "r": r, "pl": placement, **(extra or {})})
    bases = set(e["bases"])
    if placement:
        if r == "ok":
            bases.add("probado")
        else:
            bases.discard("inferido")
    e["bases"] = sorted(bases)
    e["estado"] = recompute(e, cfg, tz)
    return e["estado"]


def on_clase(state, tid, base: str = "clase") -> None:
    """base explicado - объяснение из любопытства: тема начата, но не «было на уроке»."""
    e = entry(state, tid)
    e["bases"] = sorted(set(e["bases"]) | {base})
    if e["estado"] == "nuevo":
        e["estado"] = "visto"
    state["luego"] = [x for x in state["luego"] if x["tema"] != tid]


def _firme(e: dict, desde, now, cfg, tz) -> bool:
    """«Уверенно» в счет уровня: статус заново из результатов с начала уровня, записанному estado не верим."""
    tmp = {"estado": "nuevo", "bases": [], "res": []}
    for r in e.get("res", []):
        if desde is None or parse_iso(r["t"]) >= desde:   # блоки, накопленные до уровня, его не закрывают
            tmp["res"].append(r)
            tmp["estado"] = recompute(tmp, cfg, tz)
    oks = [parse_iso(r["t"]) for r in tmp["res"] if r["r"] == "ok"]
    return tmp["estado"] == "dominado" and now - max(oks) <= timedelta(days=cfg.DOMINADO_FRESH_D)


def nivel_info(state, cur, cfg, now, tz) -> dict:
    nivel = state["perfil"].get("nivel")
    ids = [t.id for t in curriculum.vivos(cur, nivel)] if nivel else []
    checked = sum(1 for tid in ids if _entrada(state, cur, tid).get("res"))
    pct = None
    # профиль без nivel_desde (до аудита темпа): срок и отсечка по дате не действуют до первой смены уровня
    desde = parse_iso(state["perfil"]["nivel_desde"]) if state["perfil"].get("nivel_desde") else None
    ultimo = nivel == LEVELS[-1]
    # дни с блоком по темам уровня: срок меряет занятия, а не ожидание
    activos = len({local_day(parse_iso(r["t"]), tz, cfg.DAY_START_H) for tid in ids for r in _entrada(state, cur, tid).get("res", [])
                   if not r.get("pl") and (desde is None or parse_iso(r["t"]) >= desde)})
    pr = state["perfil"].get("prueba")
    try:   # проверка другого уровня, давняя или испорченная ручной правкой - как несданная
        hace = (now - parse_iso(pr["t"])).days
        nota = 100 * pr["ok"] // pr["de"] if pr["nivel"] == nivel and hace <= cfg.DOMINADO_FRESH_D else -1
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        hace = nota = -1
    pr = pr if nota >= 0 else None
    aprobada = nota >= cfg.PRUEBA_OK_PCT
    espera = max(0, cfg.PRUEBA_ESPERA_D - hace) if pr else 0
    base = cfg.LEVEL_MIN_ACTIVOS[LEVELS.index(nivel)] if nivel and not ultimo else None
    dias_min = base and (base // 2 if nota >= cfg.PRUEBA_ALTO_PCT else base)
    # practicando не снимается после провалов: «уверенно» считает только dominado
    dom = sum(_firme(_entrada(state, cur, tid), desde, now, cfg, tz) for tid in ids)
    if nivel and ids and checked >= cfg.LEVEL_MIN_CHECKED:
        pct = 100 * dom // len(ids)
    n = len(ids)
    umbral = next((k for k in range(n + 1) if 100 * k // n > cfg.LEVEL_UP_PCT), n) if n else None   # сколько тем дают переход
    temas_ok = pct is not None and pct > cfg.LEVEL_UP_PCT and not ultimo
    return {"nivel": nivel, "checked": checked, "pct": pct, "dom": dom, "total": n, "umbral": umbral,
            "dias": activos, "dias_min": dias_min, "prueba": pr, "aprobada": aprobada, "espera": espera,
            "prueba_lista": temas_ok and activos >= base // 2 and not aprobada and not espera,
            "sobre_umbral": temas_ok and aprobada and activos >= dias_min}


def prueba_texto(info) -> str:
    pr = info.get("prueba")
    if info.get("prueba_lista"):
        return "si"
    if not pr:
        return "no"
    if info["aprobada"]:
        return f"сдана {pr['ok']} из {pr['de']}"
    return f"не сдана {pr['ok']} из {pr['de']}" + (f", повтор через {info['espera']} дн." if info["espera"] else "")


def nivel_texto(info) -> str:
    if not info["nivel"]:
        return "уровень не задан"
    # счет вместо процента: по 17-37 темам процент выглядел бы точнее, чем он есть (аудит методики, placement-4)
    return f"в работе: {info['nivel']}" if info["pct"] is None else f"{info['nivel']}: уверенно {info['dom']} из {info['total']} тем"


def _faltan(state, cur, tid) -> list[str]:
    out = []
    for r in cur[tid].requiere:
        rid = curriculum.canonical(cur, r)
        if _estado(state, cur, rid) == "nuevo" and rid not in out:
            out.append(rid)
    return out


def zona(state, cur, tid, nivel) -> tuple[bool, list[str]]:
    personal = tid.startswith("p:")
    faltan = [] if personal else _faltan(state, cur, tid)
    # предпосылки держат только еще не начатую тему; начатой они идут подсказкой для мини-объяснения
    libre = not faltan or _estado(state, cur, tid) != "nuevo"
    tnivel = state["personales"][tid]["nivel"] if personal else cur[tid].nivel
    return LEVELS.index(tnivel) <= LEVELS.index(nivel or LEVELS[0]) and libre, faltan


def luego_add(state, tid, t) -> None:
    if not any(x["tema"] == tid for x in state["luego"]):
        state["luego"].append({"tema": tid, "t": t})


def luego_listos(state, cur, nivel) -> list[str]:
    return [x["tema"] for x in state["luego"] if zona(state, cur, x["tema"], nivel)[0]]


def personal_id(state, es: str) -> tuple[str, bool]:
    """id личной темы и признак «слаг уже занят другим названием»."""
    k = textin.search_key(es)
    for old, p in state["personales"].items():   # тема с тем же названием, в том числе со старым слагом (до ñ -> ny)
        if textin.search_key(p["es"]) == k:
            return old, False
    pid = "p:" + textin.slug(es)
    ya = state["personales"].get(pid)
    return pid, bool(ya) and textin.search_key(ya["es"]) != textin.search_key(es)


def ensure_personal(state, es: str, ru: str | None, nivel: str, t: str) -> str:
    pid, choque = personal_id(state, es)
    if choque:
        raise TutorError(BAD_CALL, f"тема {pid} уже есть под названием «{state['personales'][pid]['es']}»: дай другое название")
    state["personales"].setdefault(pid, {"es": es, "ru": ru, "nivel": nivel, "t": t})
    return pid


def resolve_id(state, cur, raw) -> str | None:
    if raw.startswith("p:"):
        return raw if raw in state["personales"] else None
    return curriculum.resolve(cur, raw)


def canon(state, cur, cfg=None, tz=None) -> None:
    """Старые id -> живые; с cfg и tz статус слитой записи пересчитывается."""
    for old in list(state["temas"]):
        new = curriculum.canonical(cur, old)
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
        if cfg is not None:
            b["estado"] = recompute(b, cfg, tz)
    luego, seen = [], set()
    for x in state["luego"]:
        x["tema"] = curriculum.canonical(cur, x["tema"])
        if x["tema"] not in seen:
            seen.add(x["tema"])
            luego.append(x)
    state["luego"] = luego
    for c in state["clases"]:
        c["temas"] = list(dict.fromkeys(curriculum.canonical(cur, x) for x in c["temas"]))


def _linea(state, cur, tid, nivel, ctx) -> str:
    e = {"estado": "nuevo", "bases": [], **_entrada(state, cur, tid)}
    if tid.startswith("p:"):
        p = state["personales"][tid]
        nombre, tnivel, trampa = p["es"] + (f" / {p['ru']}" if p.get("ru") else ""), p["nivel"], None
    else:
        t = cur[tid]
        nombre, tnivel, trampa = f"{t.es} / {t.ru}", t.nivel, t.ru_trampas
    parts = [tid, nombre, tnivel, e["estado"] + (f" ({', '.join(e['bases'])})" if e["bases"] else "")]
    if "clase" in e["bases"]:
        parts.append("было на уроке")
    # shortcut: вопрос о правиле без ответа на блок не оставляет следа и вернется в новом чате; нужен - отдельный флаг
    if practicada(e):
        parts.append("практика была")
    ok, faltan = zona(state, cur, tid, nivel)
    if ok:
        parts.append("в зоне" + (", нужны " + ", ".join(faltan) if faltan else ""))
    else:
        why = []
        if LEVELS.index(tnivel) > LEVELS.index(nivel or LEVELS[0]):
            why.append(f"уровень {tnivel}")
        if faltan:
            why.append("нужны " + ", ".join(faltan))
        parts.append("рано: " + "; ".join(why))
    if falta := falta_dominado(e, ctx.cfg, ctx.tz, ctx.clock()):
        parts.append(falta)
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
    canon(state, cur, ctx.cfg, ctx.tz)
    ids = curriculum.buscar(cur, state["personales"], texto, ctx.cfg.SEARCH_LIMIT)
    nivel = state["perfil"].get("nivel")
    lines = [_linea(state, cur, tid, nivel, ctx) for tid in ids]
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
        canon(d.state, cur, ctx.cfg, ctx.tz)
        luego_add(d.state, tid, dias.now_iso(ctx))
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
