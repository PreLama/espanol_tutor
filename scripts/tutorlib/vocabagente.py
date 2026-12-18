"""Словарь для агента: поиск, сводка памяти, слова для упражнения, правки (план карточек, этап 5).

buscar, analisis, para_ejercicio только читают; etiquetar, nota, pausa правят одно слово. Вывод короткий и построчный:
агент пересказывает его, а не показывает ученику.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from tutorlib import consulta, dias, lexico, memoria, store, textin, vocab
from tutorlib.codigos import BAD_CALL, REFUSED, TutorError

BUSCAR_EJEMPLO = "tutor vocab buscar 'tag:verbo es:debil nivel:a2 comida'"
GRUPOS = ("tag", "et", "campo", "categoria")
SIN_GRUPO = {"tag": "без тега", "et": "без своего тега", "campo": "без темы", "categoria": "без части речи"}
NOMBRE = {"rec": "ES-RU", "prod": "RU-ES", "gen": "род"}
GRUPOS_MAX = 12
PARA_MAX = 30
CONFUSION_MIN = 2   # путаница - не меньше стольких неверных вводов одного слова вместо другого
RECIENTE_D = 14   # ошибка в упражнении моложе стольких дней считается недавней


def _t(x: object) -> str:
    return str(x).replace("|", "/")


def _ru(p: dict, n: int = 3) -> str:
    return _t(", ".join(p["ru"][:n]))


def _pct(ok: int, n: int, minimo: int) -> str:
    return f"{round(100 * ok / n)}%" if n >= minimo else "мало данных"


def _hace(ahora, r: dict) -> str:
    n = max(0, (ahora - dias.parse_iso(r["t"])).days)
    return "сегодня" if n == 0 else f"{n} дн. назад"


# --- buscar ---

def _hoy_ids(ctx):
    return lambda: {e["p"]["id"] for e in memoria.cola(store.load(ctx), ctx)}


def _campo(f: dict) -> str:
    return f"тема {f['campo']}" if f["campo"] else "-"


def cmd_buscar(ctx, args, _stdin):
    q = " ".join(args.consulta)
    if store.load(ctx).vocab["palabras"] and not (ctx.tdir / "vocab.db").exists():
        store.write_cycle(ctx, lambda d: None)   # словарь еще в vocab.json: поиск идет по базе, первая запись переносит
    try:
        r = consulta.buscar(ctx, q, 0, args.limite, hoy=_hoy_ids(ctx))
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, f"{e.msg}. Пример: {BUSCAR_EJEMPLO}") from None
    lim = max(1, min(consulta.LIMITE, args.limite))
    if not r["filas"]:
        print("ничего не найдено" if r["total"] == 0 else "на этой странице пусто", file=ctx.out)
        return 0
    lines = [f"найдено: {r['total']}" + (f", показано {len(r['filas'])}: сузь запрос (tag:, nivel:, et:, es:debil, слово) "
                                        f"или добавь --limite N, до {consulta.LIMITE}" if r["total"] > lim else "")]
    for f in r["filas"]:
        lines.append(" | ".join([str(f["id"]), _t(f["es"]), _ru({"ru": f["ru"]}),
                                 "; ".join([_campo(f), ",".join(f["tags"]) or "-", ",".join(f["etiquetas"]) or "-"]),
                                 ", ".join(consulta.ESTADOS[x] for x in f["estado"] if x in consulta.ESTADOS) or "-"]))
    print("\n".join(lines), file=ctx.out)
    return 0


# --- общий разбор памяти ---

def _stats(p: dict, a: dict, rows: list[dict], cfg) -> dict | None:
    """Вспоминания слова: худшая по p карточка (провалов из последних ответов, ожидаемые провалы, последний ответ)
    и итог по всем карточкам (mt, kt). Нет вспоминаний - None."""
    ts = [t for t in a["tarjetas"] if a["tarjetas"][t]["reps"] > 1]
    if not ts:
        return None
    t = min(ts, key=lambda t: a["tarjetas"][t]["p"])
    g, rec = memoria.recuerdos(rows, p, t)
    ult = rec[-cfg.VENTANA_DEBIL:]
    todas = [r for x in ts for r in memoria.recuerdos(rows, p, x)[1][-cfg.VENTANA_DEBIL:]]
    return {"t": t, "m": len(ult), "k": sum(r["r"] == "fallo" for r in ult), "e": sum(1 - r.get("rr", cfg.RR_SIN) for r in ult),
            "ult": g[-1], "p": a["tarjetas"][t]["p"], "mt": len(todas), "kt": sum(r["r"] == "fallo" for r in todas)}


def _motivo(p: dict, st: dict, ahora) -> str:
    return (f"{NOMBRE[st['t']]}: провалов {st['k']} из {st['m']} при ожидаемых {st['e']:.1f}; "
            f"последний ответ {st['ult']['r']}, {_hace(ahora, st['ult'])}")


def _virtual(p: dict, rows: list[dict], ctx) -> dict:
    """Режим anki: расписание ведет Anki, fsrs в данных не обновляется, поэтому состояние карточек - заново по ответам из журнала."""
    q = dict(p)
    q["prod_abierta"] = any(memoria.de_fila(r, p) == "prod" for r in rows)   # карточка без ответов в журнале не открыта
    for t in memoria.tarjetas(q):
        c, _ = memoria.reconstruir_sobre(q, t, rows, ctx)
        if c:
            q[memoria.CAMPO[t]] = c
    return q


def _info(d, ctx, ventana: timedelta | None):
    """Слово -> разбор: автотеги, статистика, ответы-вспоминания в окне, упражнения."""
    ahora, cfg = ctx.clock(), ctx.cfg
    por = memoria.por_palabra(d.vocab["repasos"])
    anki = store.is_anki(d.state["perfil"])
    errores = defaultdict(list)   # режим anki: строк src=ejercicio нет, ошибки слов - в журнале ошибок
    for e in d.errores if anki else ():
        for pid in e.get("palabras") or []:
            errores[pid].append({"t": e["t"], "r": "adelantar"})
    out = {}
    for p in d.vocab["palabras"]:
        rows = memoria.vivas(por.get(p["id"], []))
        if anki and rows:
            p = _virtual(p, rows, ctx)
        a = memoria.analisis_palabra(p, rows, ahora, cfg)
        rec = {t: memoria.recuerdos(rows, p, t)[1] for t in memoria.tarjetas(p)}
        ej = [r for r in rows if r.get("src") == "ejercicio" and r.get("r") in ("adelantar", "visto")] + errores.get(p["id"], [])
        out[p["id"]] = {"p": p, "a": a, "rows": rows, "rec": rec, "ej": ej, "st": _stats(p, a, rows, cfg), "anki": anki,
                        "win": {t: [r for r in x if ventana is None or dias.parse_iso(r["t"]) >= ahora - ventana]
                                for t, x in rec.items()}}
    return out


def _grupos(p: dict, por: str) -> list[str]:
    tags = [t for t in p.get("tags") or [] if t in lexico.CERRADAS]
    if por == "tag":
        g = tags
    elif por == "categoria":
        g = [t for t in tags if t in lexico.CATEGORIAS]
    elif por == "et":
        g = list(p.get("etiquetas") or [])
    else:
        g = [f"{p['campo']} {lexico.CAMPOS[p['campo']][1].split(',')[0]}"] if lexico.es_campo(p.get("campo")) else []
    return g or [SIN_GRUPO[por]]


def _ret(ws: list[dict]) -> tuple[int, int]:
    """Ответов-вспоминаний в окне и верных (не «Снова») у списка слов."""
    r = [x for w in ws for v in w["win"].values() for x in v]
    return len(r), sum(x["r"] != "fallo" for x in r)


def cmd_analisis(ctx, args, _stdin):
    cfg = ctx.cfg
    if not 1 <= args.dias <= 3650:
        raise TutorError(BAD_CALL, "--dias: от 1 до 3650. Пример: tutor vocab analisis --dias 30")
    d = store.load(ctx)
    ahora = ctx.clock()
    info = _info(d, ctx, timedelta(days=args.dias))
    ws = list(info.values())
    if not ws:
        print("слов в словаре нет", file=ctx.out)
        return 0
    anki = store.is_anki(d.state["perfil"])
    etapas = Counter(w["a"]["tags"][0] for w in ws)
    marcas = Counter(t for w in ws for t in w["a"]["tags"][1:])
    lines = [f"слов: {len(ws)}; окно {args.dias} дн." + ("; режим anki: ответы берутся из журнала, куда их дописывает tutor anki repaso"
                                                       if anki else ""),
             f"состояния: новые {etapas['nueva']}, учатся {etapas['aprendiendo']}, зрелые {etapas['madura']}; "
             f"пометки поверх: слабые {marcas['debil']}, пиявки {marcas['sanguijuela']}, на паузе {marcas['en_pausa']}"]
    n, ok = _ret(ws)
    if n == 0 and anki:
        lines.append("ответов из Anki в журнале за окно нет: удержание, слабых и сильных не определить; "
                     "они появятся после повтора в Anki и вызова tutor anki repaso")
    else:
        lines.append(f"удержание за {args.dias} дн.: {_pct(ok, n, cfg.ANALISIS_MIN)} (ответов {n}, верно с первой попытки)"
                     + (f"; для оценки нужно {cfg.ANALISIS_MIN}" if n < cfg.ANALISIS_MIN else ""))
        por_t = {t: (len(x), sum(r["r"] != "fallo" for r in x)) for t in ("rec", "prod")
                 for x in [[r for w in ws for r in w["win"].get(t, [])]]}
        lines.append("; ".join(f"{'узнавание' if t == 'rec' else 'произведение'} {NOMBRE[t]}: "
                               f"{_pct(por_t[t][1], por_t[t][0], cfg.ANALISIS_MIN)} ({por_t[t][0]})" for t in por_t))
    top = cfg.ANALISIS_TOP
    # узнаются, но RU-ES не вспоминается
    brecha = []
    for w in ws:
        p, a = w["p"], w["a"]
        if p.get("forma") or "prod" not in memoria.tarjetas(p):
            continue
        rec = a["tarjetas"]["rec"]
        m = w["rec"]["prod"][-cfg.VENTANA_DEBIL:]
        k = sum(r["r"] == "fallo" for r in m)
        if len(m) >= cfg.DEBIL_MIN and 2 * k >= len(m) and not rec["debil"] and (rec["s"] or 0) >= cfg.PROD_ABRE_S:
            brecha.append((k / len(m), p, k, len(m), rec["s"]))
    if brecha:
        brecha.sort(key=lambda x: (-x[0], x[1]["id"]))
        lines.append(f"узнаются, но не вспоминаются в RU-ES ({len(brecha)}):")
        lines += [f"{p['id']} | {_t(p['es'])} | {_ru(p)} | RU-ES: провалов {k} из {m}; ES-RU: стабильность {s:.0f} дн."
                  for _, p, k, m, s in brecha[:top]]
    else:
        lines.append("узнаются, но не вспоминаются в RU-ES: таких слов нет или мало данных")
    # слабые и сильные: только при достаточном числе ответов у слова
    con_datos = [w for w in ws if w["st"] and w["st"]["mt"] >= cfg.DEBIL_MIN]
    pocos = sum(1 for w in ws if not w["a"]["tags"][0] == "nueva" and not (w["st"] and w["st"]["mt"] >= cfg.DEBIL_MIN))
    debiles = sorted((w for w in ws if "debil" in w["a"]["tags"] and w["st"]), key=lambda w: (w["st"]["p"], w["p"]["id"]))
    fuertes = sorted((w for w in con_datos if "debil" not in w["a"]["tags"] and w["a"]["tags"][0] == "madura" and w["st"]["kt"] == 0
                      and not w["p"].get("suspendida")),
                     key=lambda w: (-min((w["a"]["tarjetas"][t]["s"] or 0) for t in w["a"]["tarjetas"]), w["p"]["id"]))
    lines.append(f"слабые ({len(debiles)}; по последним {cfg.VENTANA_DEBIL} ответам, не меньше {cfg.DEBIL_MIN} вспоминаний):"
                 if debiles else "слабые: нет")
    lines += [f"{w['p']['id']} | {_t(w['p']['es'])} | {_ru(w['p'])} | {_motivo(w['p'], w['st'], ahora)}" for w in debiles[:top]]
    if fuertes:
        lines.append(f"сильные ({len(fuertes)}):")
        lines += [f"{w['p']['id']} | {_t(w['p']['es'])} | {_ru(w['p'])} | стабильность "
                  f"{min((w['a']['tarjetas'][t]['s'] or 0) for t in w['a']['tarjetas']):.0f} дн.; провалов 0 из {w['st']['mt']}"
                  for w in fuertes[:top]]
    else:
        lines.append("сильные: нет" + ("; мало данных" if len(con_datos) < cfg.ANALISIS_MIN else ""))
    if pocos:
        lines.append(f"мало данных (меньше {cfg.DEBIL_MIN} вспоминаний): {pocos} слов, слабыми и сильными они не называются")
    pis = sorted((w for w in ws if "sanguijuela" in w["a"]["tags"] and w["st"]), key=lambda w: (w["st"]["p"], w["p"]["id"]))
    if pis:
        lines.append(f"пиявки ({len(pis)}): переделать карточку - новый пример через clase, контраст с путаемым словом, "
                     "короткая ассоциация в vocab nota; без вопроса ученику не удалять")
        lines += [f"{w['p']['id']} | {_t(w['p']['es'])} | {_ru(w['p'])} | {_motivo(w['p'], w['st'], ahora)}" for w in pis[:top]]
    # ошибки в упражнениях за окно
    desde = ahora - timedelta(days=args.dias)
    ejs = []
    for w in ws:
        v = [r for r in w["ej"] if dias.parse_iso(r["t"]) >= desde]
        err = [r for r in v if r["r"] == "adelantar"]
        if err:
            ejs.append((len(err), err[-1]["t"], w, len(v)))
    ejs.sort(key=lambda x: (-x[0], -dias.parse_iso(x[1]).timestamp()))
    if ejs:
        lines.append(f"ошибки в упражнениях за {args.dias} дн. ({len(ejs)} слов" + ("; в режиме anki - по журналу ошибок" if anki else "") + "):")
        lines += [f"{w['p']['id']} | {_t(w['p']['es'])} | {_ru(w['p'])} | ошибок {k}" + ("" if anki else f" из {m}")
                  + f"; последняя {_hace(ahora, {'t': t})}" for k, t, w, m in ejs[:top]]
    else:
        lines.append("ошибок по словам в упражнениях нет (слово связывается с ошибкой через --palabra у resultado и error)")
    if args.por:
        g = defaultdict(list)
        for w in ws:
            for x in _grupos(w["p"], args.por):
                g[x].append(w)
        filas = []
        for x, v in g.items():
            n, ok = _ret(v)
            tg = Counter(t for w in v for t in w["a"]["tags"])
            filas.append((n < cfg.ANALISIS_MIN, 0 if n < cfg.ANALISIS_MIN else ok / n, -len(v), x, len(v), n, ok, tg))
        filas.sort()
        lines.append(f"по группам ({args.por}; слов | удержание | слабых | пиявок | зрелых):")
        lines += [f"{_t(x)} | {k} | {_pct(ok, n, cfg.ANALISIS_MIN)} ({n}) | {tg['debil']} | {tg['sanguijuela']} | {tg['madura']}"
                  for *_, x, k, n, ok, tg in filas[:GRUPOS_MAX]]
        if len(filas) > GRUPOS_MAX:
            lines.append(f"и еще групп: {len(filas) - GRUPOS_MAX}")
    print("\n".join(lines), file=ctx.out)
    return 0


# --- para_ejercicio ---

def _confusiones(d) -> dict[int, Counter]:
    """Слово -> {путаемое слово: сколько раз}: неверный ввод ученика (resp в журнале) равен написанию другого слова.
    Слова одной ошибки из --palabra парой не считаются: туда идут все слова блока, а не путаемые."""
    c = defaultdict(Counter)
    llave = {}
    for p in d.vocab["palabras"]:
        if not p.get("forma"):
            try:
                llave.setdefault(textin.dup_key(p["es"])[0], p["id"])
            except textin.Invalid:
                pass
    for r in memoria.vivas(d.vocab["repasos"]):
        if r.get("r") == "fallo" and r.get("resp"):
            try:
                otro = llave.get(textin.dup_key(r["resp"])[0])
            except textin.Invalid:
                continue
            if otro is not None and otro != r["palabra"]:
                c[r["palabra"]][otro] += 1
                c[otro][r["palabra"]] += 1
    return {i: Counter({o: n for o, n in x.items() if n >= CONFUSION_MIN}) for i, x in c.items()}


def _ids_consulta(ctx, q: str) -> set[int]:
    try:
        r = consulta.buscar(ctx, q, 0, 10**6, hoy=_hoy_ids(ctx), tope=10**6)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, f"{e.msg}. Пример: tutor vocab para_ejercicio 'tag:verbo comida' -n 8") from None
    return {f["id"] for f in r["filas"]}


def cmd_para_ejercicio(ctx, args, _stdin):
    cfg = ctx.cfg
    if not 1 <= args.n <= PARA_MAX:
        raise TutorError(BAD_CALL, f"-n: от 1 до {PARA_MAX}. Пример: tutor vocab para_ejercicio -n 8")
    q = " ".join(args.consulta)
    d = store.load(ctx)
    ahora, hoy = ctx.clock(), dias.today(ctx)
    permitidos = _ids_consulta(ctx, q) if q.strip() else None
    info = {i: w for i, w in _info(d, ctx, None).items()
            if not w["p"].get("suspendida") and (permitidos is None or i in permitidos)}
    if not info:
        print("подходящих слов нет" + (": по запросу ничего не найдено или слова на паузе" if q.strip() else ""), file=ctx.out)
        return 0
    conf = _confusiones(d)
    es = {i: w["p"]["es"] for i, w in info.items()}

    def rr_min(w):
        x = [v for t in memoria.tarjetas(w["p"]) if (v := memoria.rr(memoria.estado(w["p"], t), ahora)) is not None]
        return min(x) if x else None

    def vencida(w):
        return any(c and dias.local_day(dias.parse_iso(c["due"]), ctx.tz, cfg.DAY_START_H) <= hoy
                   for t in memoria.tarjetas(w["p"]) for c in [memoria.estado(w["p"], t)])

    A, B, C, R = [], [], [], []
    for i, w in info.items():
        tags, st = w["a"]["tags"], w["st"]
        err = [r for r in w["ej"] if r["r"] == "adelantar" and (ahora - dias.parse_iso(r["t"])).days < RECIENTE_D]
        x = rr_min(w)
        if "debil" in tags or err:
            why = (("пиявка" if "sanguijuela" in tags else "слабое") + f": провалов {st['k']} из {st['m']}" if "debil" in tags
                   else f"ошибка в упражнении {_hace(ahora, err[-1])}")
            B.append(((0 if "sanguijuela" in tags else 1, st["p"] if st else 1.0, i), i, why))
        elif x is not None and (x < memoria.SCHEDULER.desired_retention or vencida(w)):
            A.append(((x, i), i, f"к сроку, вспоминаемость {round(100 * x)}%"))
        elif "nueva" in tags:
            C.append(((1, -i), i, "новое"))
        else:
            R.append(((x if x is not None else 1.0, i), i, f"в запасе, вспоминаемость {round(100 * (x or 1))}%"))
    if args.contraste:   # просьба о контрасте: пары рядом, обе половины
        pares = sorted({tuple(sorted((a, b))): n for a, c in conf.items() for b, n in c.items() if a in info and b in info}.items(),
                       key=lambda kv: (-kv[1], kv[0]))
        C = [((0, k), i, f"пара с {es[j]} (id {j}): контраст") for k, ((a, b), _) in enumerate(pares) for i, j in ((a, b), (b, a))]
        usados = {i for _, i, _ in C}
        A, B, R = ([x for x in v if x[1] not in usados] for v in (A, B, R))
    else:   # путаемые слова идут по одному: вторая половина пары в блок не берется (toma)
        for k, (key, i, why) in enumerate(R):
            if conf.get(i):
                C.append(((0, key[0], i), i, why))
        R = [x for x in R if not conf.get(x[1])]
        for lst in (A, B, C):
            for k, (key, i, why) in enumerate(lst):
                if (c := {o: n for o, n in conf.get(i, {}).items() if o in info}):
                    o = max(c, key=lambda o: (c[o], -o))
                    lst[k] = (key, i, f"{why}; путается с {es[o]} (id {o}), вместе не даю")
    for lst in (A, B, C, R):
        lst.sort(key=lambda x: x[0])
    n = args.n
    nA, nB = round(0.6 * n), round(0.25 * n)
    nC = n - nA - nB
    if args.contraste and nC < 2 <= n:
        nA, nC = max(0, nA - (2 - nC)), 2
    take, vistos, hechas = [], set(), {}

    def toma(lst, k):
        got = 0
        for _, i, why in lst:
            if got >= k or len(take) >= n:
                break
            if i in vistos or (not args.contraste and any(o in vistos for o in conf.get(i, ()))):
                continue
            take.append((i, why))
            vistos.add(i)
            got += 1
        return got
    cuotas = [("к сроку", A, nA), ("слабые", B, nB), ("новые или пары", C, nC)]
    for nombre, lst, k in cuotas:
        hechas[nombre] = toma(lst, k)
    for nombre, lst, _ in cuotas:   # пустая корзина отдает места остальным: сначала к сроку, затем слабые, новые, запас
        hechas[nombre] += toma(lst, n)
    toma(R, n)
    if not take:
        print("подходящих слов нет", file=ctx.out)
        return 0
    resto = len(take) - sum(hechas.values())
    cab = "; ".join(x for x in (", ".join(f"{k} {v}" for k, v in hechas.items() if v), f"запас {resto}" if resto > 0 else "") if x)
    lines = [f"слов для упражнения: {len(take)} ({cab})" + (f"; по запросу: {q.strip()}" if q.strip() else "")]
    lines += [f"{i} | {_t(es[i])} | {_ru(info[i]['p'])} | {why}" for i, why in take]
    print("\n".join(lines), file=ctx.out)
    return 0


# --- правки одного слова ---

def _una(ctx, d, ref: str) -> dict:
    """Слово по id или написанию; отказы - как у vocab quitar."""
    try:
        ref = textin.field(ref, "слово", ctx.cfg.FIELD_MAX)
        if ref.isascii() and ref.isdigit():
            if (p := next((x for x in d.vocab["palabras"] if x["id"] == int(ref)), None)) is None:
                raise TutorError(REFUSED, f"слова с номером {ref} нет в словаре: возможно, его убрали")
            return p
        textin.dup_key(ref)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, e.msg) from None
    m = vocab.buscar(d.vocab, ref)
    if not m:
        raise TutorError(REFUSED, "такого слова нет в словаре: " + ref)
    if len(m) > 1:
        raise TutorError(REFUSED, vocab.varias_formas(m, con_id=True) + " или id" if all(p.get("forma") for p in m)
                         else vocab.varias(m) + " или его id")
    return m[0]


def cmd_etiquetar(ctx, args, _stdin):
    mas, menos = [], []
    for c in args.cambios:
        if c[:1] not in "+-" or len(c) < 2:
            raise TutorError(BAD_CALL, f"{c}: тег с + (добавить) или - (убрать). Пример: tutor vocab etiquetar 12 +comida -marcha3::u5")
        try:
            e = lexico.etiqueta(c[1:])
        except textin.Invalid as ex:
            raise TutorError(BAD_CALL, ex.msg) from None
        if e in lexico.CERRADAS:
            raise TutorError(BAD_CALL, f"{e}: системный тег (часть речи, трудность, уровень) ставится через vocab marcar")
        (mas if c[0] == "+" else menos).append(e)
    if set(mas) & set(menos):
        raise TutorError(BAD_CALL, "один тег и с +, и с -")

    def mutate(d):
        p = _una(ctx, d, args.ref)
        lexico.quitar_etiquetas(p, menos)
        return p["id"], p["es"], lexico.poner_etiquetas(p, mas)
    (pid, es, tags), marks = store.write_cycle(ctx, mutate)
    print("\n".join([f"{es} (id {pid}): свои теги {', '.join(tags) or '-'}", *marks]), file=ctx.out)
    return 0


def cmd_nota(ctx, args, _stdin):
    def mutate(d):
        p = _una(ctx, d, args.ref)
        try:
            vocab.poner_nota(p, args.texto.strip() or None, ctx.cfg)
        except textin.Invalid as e:
            raise TutorError(BAD_CALL, e.msg) from None
        return p["id"], p["es"], p.get("nota")
    (pid, es, nota), marks = store.write_cycle(ctx, mutate)
    print("\n".join([f"{es} (id {pid}): " + ("заметка записана" if nota else "заметка убрана"), *marks]), file=ctx.out)
    return 0


def cmd_pausa(ctx, args, _stdin):
    def mutate(d):
        p = _una(ctx, d, " ".join(args.ref))
        vocab.suspender(p, not args.quitar)
        return p["id"], p["es"]
    (pid, es), marks = store.write_cycle(ctx, mutate)
    print("\n".join([f"{es} (id {pid}): " + ("снято с паузы, слово вернется в повтор" if args.quitar else "на паузе, в повтор не идет"),
                     *marks]), file=ctx.out)
    return 0


def cmd_genero(ctx, args, _stdin):
    def mutate(d):
        if store.is_anki(d.state["perfil"]):
            raise TutorError(REFUSED, "в режиме Anki карточки рода нет: она есть только в карточках панели")
        p = _una(ctx, d, " ".join(args.ref))
        return p["id"], p["es"], vocab.poner_genero(p, not args.quitar, ctx.clock())
    (pid, es, msg), marks = store.write_cycle(ctx, mutate)
    print("\n".join([f"{es} (id {pid}): {msg}", *marks]), file=ctx.out)
    return 0


def setup(g):
    b = g.add_parser("buscar")
    b.add_argument("consulta", nargs="*")
    b.add_argument("--limite", type=int, default=20)
    b.set_defaults(_func=cmd_buscar)
    a = g.add_parser("analisis")
    a.add_argument("--por", choices=GRUPOS, default=None)
    a.add_argument("--dias", type=int, default=30)
    a.set_defaults(_func=cmd_analisis)
    x = g.add_parser("para_ejercicio")
    x.add_argument("consulta", nargs="*")
    x.add_argument("-n", type=int, default=8)
    x.add_argument("--contraste", action="store_true")
    x.set_defaults(_func=cmd_para_ejercicio)
    e = g.add_parser("etiquetar")
    e.add_argument("ref")
    e.add_argument("cambios", nargs="+")
    e.set_defaults(_func=cmd_etiquetar)
    n = g.add_parser("nota")
    n.add_argument("ref")
    n.add_argument("texto")
    n.set_defaults(_func=cmd_nota)
    s = g.add_parser("pausa")
    s.add_argument("ref", nargs="+")
    s.add_argument("--quitar", action="store_true")
    s.set_defaults(_func=cmd_pausa)
    r = g.add_parser("genero")
    r.add_argument("ref", nargs="+")
    r.add_argument("--quitar", action="store_true")
    r.set_defaults(_func=cmd_genero)
