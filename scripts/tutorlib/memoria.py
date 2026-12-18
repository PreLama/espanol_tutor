"""Память слов: две карточки на слово (и карточка рода по просьбе агента), очередь дня, оценка, отмена, слабые слова (план карточек, этап 2).

Журнал повторов только дописывается: отмена - строка deshacer, которая гасит прежнюю оценку; читатели берут vivas().
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from itertools import islice

from fsrs import Card, Rating, Scheduler, State

from tutorlib import dias, store, textin
from tutorlib.codigos import BAD_CALL, REFUSED, TutorError
from tutorlib.ctx import Config

SCHEDULER = Scheduler(desired_retention=0.9, learning_steps=(), relearning_steps=(), enable_fuzzing=False)
RATING = {"ok": Rating.Good, "pista": Rating.Hard, "fallo": Rating.Again, "facil": Rating.Easy}
CAMPO = {"rec": "fsrs", "prod": "fsrs_prod", "gen": "fsrs_gen"}
FUENTES = ("panel", "anki", "ejercicio")   # прежние строки журнала с src chat читаются, новых нет
_DECAY = -SCHEDULER.parameters[20]
_FACTOR = 0.9 ** (1 / _DECAY) - 1


def abierta(p: dict) -> bool:
    """Карточка RU-ES: у формы всегда; у слова - по prod_abierta, которую ставят review и перенос (abre_prod)."""
    return bool(p.get("forma") or p.get("prod_abierta"))


def abre_prod(s: object, dias_rec: int) -> bool:
    """RU-ES открывается при прочном узнавании, проверенном в разные дни; после провала узнавания не закрывается."""
    return isinstance(s, (int, float)) and s >= Config.PROD_ABRE_S and dias_rec >= Config.PROD_ABRE_DIAS


def tarjetas(p: dict) -> tuple[str, ...]:
    if p.get("forma"):
        return ("prod",)
    # род (el/la) - последней: tarjetas(p)[0] остается первой карточкой слова
    # слово правили и артикль el/la пропал - карточка рода молчит, пока он не вернется
    return ("rec", "prod")[:1 + abierta(p)] + (("gen",) if p.get("genero") and textin.genero(p["es"]) else ())


def estado(p: dict, t: str) -> dict | None:
    return p.get(CAMPO[t])


def nueva(p: dict) -> bool:
    """Ни одна карточка слова еще не оценивалась."""
    return all(estado(p, t) is None for t in tarjetas(p))


def de_fila(r: dict, p: dict) -> str:
    # строка до двух карточек: меняла единственное состояние, которое стало узнаванием (у формы - произведением)
    return r.get("tarjeta") or ("prod" if p.get("forma") else "rec")


def rr(card: dict | None, ahora: datetime) -> float | None:
    """Вспоминаемость FSRS-6 по дробным дням: py-fsrs берет целые дни, и внутри дня rr ступенькой."""
    if not card or not isinstance(card.get("stability"), (int, float)) or not card.get("last_review"):
        return None
    t = max(0.0, (ahora - dias.parse_iso(card["last_review"])).total_seconds() / 86400)
    return (1 + _FACTOR * t / card["stability"]) ** _DECAY


def _calculo(card: dict | None, cuando: datetime) -> datetime:
    """Время для FSRS: очередь идет по локальному дню, а py-fsrs считает прошедшее время, и вечерняя карточка с интервалом
    в день, отвеченная утром (<24 ч), попала бы в краткосрочную ветку; такой ответ считается как ровно через сутки."""
    if card and card.get("last_review") and (u := dias.parse_iso(card["last_review"]) + timedelta(days=1)) > cuando:
        return u
    return cuando


def vivas(repasos: list[dict], reinicio: bool = True) -> list[dict]:
    """Журнал без погашенных оценок и служебных строк; гасится последняя прежняя оценка с тем же t, поэтому порядок строк важен.

    reinicio: строки слова до его последней границы reinicio (расписание с нуля) отбрасываются; False - вся история (дни занятий)."""
    if not any(r.get("r") in ("deshacer", "reinicio") for r in repasos):
        return repasos
    out, idx, por = [], {}, {}
    for r in repasos:
        if r.get("r") == "deshacer" and "anula_clave" in r:   # отмена повтора (practica): строка находится по clave, а не по t
            k = (r["palabra"], r["anula_clave"])
            if idx.get(k) is not None:
                out[idx.pop(k)] = None
            continue
        if r.get("clave") and r.get("practica"):
            idx[(r["palabra"], r["clave"])] = len(out)
        if r.get("r") == "reinicio":
            for i in por.pop(r["palabra"], []) if reinicio else ():
                out[i] = None
            continue
        if r.get("r") == "deshacer":
            k = (r["palabra"], r.get("tarjeta"), r.get("anula"))
            if idx.get(k):
                out[idx[k].pop()] = None
            continue
        if "antes" in r and not r.get("practica"):
            idx.setdefault((r["palabra"], r.get("tarjeta"), r["t"]), []).append(len(out))
        por.setdefault(r["palabra"], []).append(len(out))
        out.append(r)
    return [r for r in out if r is not None]


def _calificada(r: dict) -> bool:
    """Оценка, которая шла в FSRS: не повтор того же дня, не упражнение, не отмена."""
    return r.get("r") in RATING and not r.get("practica")


def _palabra(d, pid: int) -> dict:
    p = next((x for x in d.vocab["palabras"] if x["id"] == pid), None)
    if p is None:
        raise TutorError(REFUSED, f"слова с номером {pid} нет в словаре: возможно, его убрали")
    return p


def _dia(r: dict, ctx) -> date:
    return dias.local_day(dias.parse_iso(r["t"]), ctx.tz, ctx.cfg.DAY_START_H)


def _hoy(d, ctx) -> tuple[dict[int, set], dict[str, int], int]:
    """За сегодня: карточки с оценкой FSRS по словам, новых по видам (pal - слова и формы, prod - RU-ES слов, forma)
    и потраченный бюджет: повтор - 1, новая - COSTE_NUEVA, как при планировании, чтобы очередь не росла от своих же ответов."""
    hoy = dias.today(ctx)
    corte = (hoy - timedelta(days=2)).isoformat()   # строка старше двух дней сегодня не попадет ни в каком поясе: без разбора даты
    por_id = {p["id"]: p for p in d.vocab["palabras"]}
    hechas, nuevas, gasto = {}, {"pal": 0, "prod": 0, "forma": 0}, 0
    for r in vivas(d.vocab["repasos"]):
        if r["t"][:10] < corte or (p := por_id.get(r["palabra"])) is None or not _calificada(r) or _dia(r, ctx) != hoy:
            continue
        t = de_fila(r, p)
        hechas.setdefault(p["id"], set()).add(t)
        nueva_ = "antes" in r and r["antes"] is None   # у старых строк antes нет: в день переноса их новые не в счет
        if nueva_ and t != "gen":   # карточку рода ставит агент после ошибки: она идет вне лимита новых
            nuevas["prod" if t == "prod" and not p.get("forma") else "pal"] += 1
            nuevas["forma"] += bool(p.get("forma"))
        if r.get("src") not in ("ejercicio", "anki"):
            gasto += ctx.cfg.COSTE_NUEVA if nueva_ else 1
    return hechas, nuevas, gasto


def _elegir(p: dict, hechas: dict, ahora: datetime, hoy, ctx) -> dict | None:
    """Карточка слова на сегодня; слово с оценкой сегодня ждет завтра: две карточки слова в один день не идут."""
    if p.get("suspendida") or p["id"] in hechas:
        return None
    # новую карточку рода поставил агент после ошибки: она идет раньше сроков слова (ошибка и сдвинула rec на сейчас)
    if "gen" in tarjetas(p) and estado(p, "gen") is None and not nueva(p):
        return {"p": p, "tarjeta": "gen", "nueva": True, "rr": None, "due": None}
    vencidas = []
    for t in tarjetas(p):
        c = estado(p, t)
        if c is not None:
            due = dias.parse_iso(c["due"])
            if dias.local_day(due, ctx.tz, ctx.cfg.DAY_START_H) <= hoy:
                vencidas.append((rr(c, ahora) or 0.0, due, t))
    if vencidas:
        x, due, t = min(vencidas)
        return {"p": p, "tarjeta": t, "nueva": False, "rr": x, "due": due}
    t = next((t for t in tarjetas(p) if estado(p, t) is None), None)
    return {"p": p, "tarjeta": t, "nueva": True, "rr": None, "due": None} if t else None


def _segundos(repasos: list[dict], cfg) -> float:
    ms = list(islice((r["ms"] for r in reversed(repasos) if type(r.get("ms")) in (int, float) and r["ms"] > 0), cfg.MS_MUESTRA))
    return max(1.0, sum(ms) / len(ms) / 1000) if ms else cfg.SEG_POR_TARJETA


def cola(d, ctx) -> list[dict]:
    """Очередь дня: к сроку по возрастанию вспоминаемости, затем новые по бюджету минут.

    Новые делятся пополам между новыми словами (формы - своей квотой внутри) и открытыми карточками RU-ES;
    неиспользованная половина переходит другой. Элемент: {p, tarjeta, nueva, rr, due}."""
    ahora, hoy = ctx.clock(), dias.today(ctx)
    hechas, hecho, gasto = _hoy(d, ctx)
    vencidas, n_pal, n_prod, n_gen = [], [], [], []
    for p in d.vocab["palabras"]:
        e = _elegir(p, hechas, ahora, hoy, ctx)
        if e is None:
            continue
        if e["nueva"] and e["tarjeta"] == "gen":
            n_gen.append(e)
            continue
        (n_prod if e["nueva"] and e["tarjeta"] == "prod" and not p.get("forma") else n_pal if e["nueva"] else vencidas).append(e)
    vencidas.sort(key=lambda e: (e["rr"], e["due"], e["p"]["id"]))
    cfg = ctx.cfg
    minutos = d.state["perfil"].get("minutos_dia") or store.PERFIL["minutos_dia"]
    libre = minutos * 60 / _segundos(d.vocab["repasos"], cfg) - gasto - len(vencidas)
    n = max(0, min(cfg.NUEVAS_MAX - hecho["pal"] - hecho["prod"], int(libre // cfg.COSTE_NUEVA))) if libre > 0 else 0
    ids = {e["p"].get("clase_id") for e in n_pal}
    ultimo = next((c["id"] for c in reversed(d.state["clases"]) if c["id"] in ids), None)
    n_pal.sort(key=lambda e: (e["p"].get("clase_id") != ultimo, -e["p"]["id"]))
    # формы первыми, но не больше своей квоты: их пул конечен, а слова идут потоком
    n_pal = [e for e in n_pal if e["p"].get("forma")][:max(0, cfg.NEW_FORMAS_PER_DAY - hecho["forma"])] + \
            [e for e in n_pal if not e["p"].get("forma")]
    # после переноса открыты сотни RU-ES сразу: первыми - самые прочные в узнавании
    n_prod.sort(key=lambda e: (-((e["p"].get("fsrs") or {}).get("stability") or 0), e["p"]["id"]))
    # половины - от новых за весь день, а не от остатка: иначе после каждого подхода доля сдвигается к RU-ES
    dia = n + hecho["pal"] + hecho["prod"]
    w = min(len(n_pal), max(0, dia // 2 - hecho["pal"]), n)
    k = min(len(n_prod), n - w)
    w = min(len(n_pal), n - k)
    return n_gen + vencidas + n_prod[:k] + n_pal[:w]


def nuevas_pendientes(d) -> int:
    """Новых слов и форм всего (без пауз), включая сегодняшние в очереди; открытые RU-ES известных слов не в счет."""
    return sum(nueva(p) for p in d.vocab["palabras"] if not p.get("suspendida"))


def _por_defecto(p: dict, filas: list[dict], ahora, hoy, ctx) -> str:
    """Карточка для оценки без --tarjeta: оцененная сегодня, иначе из очереди, иначе с ближайшим сроком."""
    hoy_t = [de_fila(r, p) for r in filas if _calificada(r) and _dia(r, ctx) == hoy]
    if hoy_t:
        return hoy_t[-1]
    e = _elegir({**p, "suspendida": False}, {}, ahora, hoy, ctx)
    if e:
        return e["tarjeta"]
    return min(tarjetas(p), key=lambda t: (estado(p, t) or {}).get("due") or "")


def _anular(d, p: dict, f: dict, ahora: datetime) -> None:
    """Возврат карточки к состоянию до оценки f и строка deshacer, которая гасит f в журнале."""
    p[CAMPO[f["tarjeta"]]] = f["antes"]
    if "primer" in f:
        p["primer_repaso"] = f["primer"]
    if f.get("abrio"):
        p["prod_abierta"] = False
    d.vocab["repasos"].append({"t": dias.utc_iso(ahora), "palabra": p["id"], "tarjeta": f["tarjeta"], "r": "deshacer",
                               "anula": f["t"], "practica": True})


def review(d, pid: int, outcome: str, ctx, tarjeta: str | None = None, src: str = "panel",
           ms: int | None = None, resp: str | None = None, clave: str | None = None) -> dict | None:
    """Оценка карточки; возвращает строку журнала.

    В FSRS идет только первая оценка карточки за день, следующие - строки practica. Тот же clave - прежняя строка."""
    p = _palabra(d, pid)
    if clave is not None:
        prev = next((r for r in reversed(d.vocab["repasos"]) if r.get("clave") == clave and r["palabra"] == pid), None)
        if prev:
            return prev
    if src not in FUENTES:
        raise ValueError(src)
    now, hoy = ctx.clock(), dias.today(ctx)
    filas = [r for r in vivas(d.vocab["repasos"]) if r["palabra"] == pid]
    t = tarjeta or _por_defecto(p, filas, now, hoy, ctx)
    if t not in tarjetas(p):
        raise TutorError(BAD_CALL, "у формы глагола только карточка RU-ES" if p.get("forma") else
                         "карточки рода у этого слова нет: ее ставит tutor vocab genero" if t == "gen" else
                         "карточка RU-ES этого слова еще закрыта: она откроется, когда слово закрепится в узнавании")
    mias = [r for r in filas if de_fila(r, p) == t and r.get("r") in RATING]
    fila = {"t": None, "palabra": pid, "tarjeta": t, "r": outcome, "rating": RATING[outcome].name.lower(), "src": src}
    if any(_calificada(r) and _dia(r, ctx) == hoy for r in mias):
        fila["practica"] = True   # провал в сессии повторяется до успеха, но интервал считает только первая оценка дня
    else:
        antes = estado(p, t)
        card = Card.from_dict(antes) if antes else Card(card_id=pid)
        if card.last_review:
            now = max(now, card.last_review)   # часы Mac ушли назад: расписание не откатывается
            if (x := rr(antes, now)) is not None:
                fila["rr"] = round(x, 4)
        calc = _calculo(antes, now)
        if calc != now:
            fila["calc"] = dias.utc_iso(calc)   # last_review ушел вперед от t: отмене нужно прежнее время расчета
        card, _ = SCHEDULER.review_card(card, RATING[outcome], review_datetime=calc)
        p[CAMPO[t]] = card.to_dict()
        fila["antes"] = antes
        if antes is None and t == tarjetas(p)[0]:   # первая карточка слова: день первого повтора, для отмены - прежнее значение
            fila["primer"] = p.get("primer_repaso")
            p["primer_repaso"] = hoy.isoformat()
        dias_rec = {_dia(r, ctx) for r in mias if _calificada(r)} | {hoy}
        if t == "rec" and not abierta(p) and abre_prod(p["fsrs"]["stability"], len(dias_rec)):
            p["prod_abierta"] = fila["abrio"] = True
    fila["t"] = dias.utc_iso(now)
    if isinstance(ms, (int, float)) and ms > 0:
        fila["ms"] = min(int(ms), ctx.cfg.MS_MAX)
    fila.update({k: v for k, v in (("resp", resp), ("clave", clave)) if v is not None})
    d.vocab["repasos"].append(fila)
    return fila


def deshacer(d, pid: int, ctx) -> dict:
    """Отмена последней оценки слова, которая шла в FSRS: состояние из antes, строка гасится строкой deshacer."""
    p = _palabra(d, pid)
    f = next((r for r in reversed(vivas(d.vocab["repasos"])) if r["palabra"] == pid and _calificada(r) and "antes" in r), None)
    c = estado(p, f["tarjeta"]) if f else None
    # расписание сменилось после оценки (возврат из Anki): прежнее состояние вернуло бы старое расписание
    if not (c and c.get("last_review") and abs((dias.parse_iso(c["last_review"]) - dias.parse_iso(f.get("calc", f["t"]))).total_seconds()) < 1):
        raise TutorError(REFUSED, "у этого слова нет оценки, которую можно отменить")
    _anular(d, p, f, ctx.clock())
    return f


def deshacer_practica(d, pid: int, clave: str, ctx) -> dict:
    """Отмена повтора проваленной карточки (practica): расписание он не менял, гасится только его строка журнала."""
    _palabra(d, pid)
    f = next((r for r in vivas(d.vocab["repasos"]) if r["palabra"] == pid and r.get("clave") == clave and r.get("practica")), None)
    if f is None:
        raise TutorError(REFUSED, "у этого слова нет повтора, который можно отменить")
    d.vocab["repasos"].append({"t": dias.utc_iso(ctx.clock()), "palabra": pid, "tarjeta": f["tarjeta"], "r": "deshacer",
                               "anula_clave": clave, "practica": True})
    return f


def ejercicio(d, pid: int, resultado: str, ctx) -> dict:
    """Слово в упражнении: ошибка (fallo, pista) ставит карточку на ближайший повтор без оценки FSRS, ok - только строка журнала.

    Карточка - RU-ES, если открыта и уже оценивалась, иначе узнавание; у новой карточки срока нет, она и так придет новой."""
    p = _palabra(d, pid)
    ts = [t for t in tarjetas(p) if t != "gen"]   # ошибка в упражнении - о слове, а не о его роде
    t = next((t for t in reversed(ts) if estado(p, t)), ts[-1])
    now = ctx.clock()
    fila = {"t": dias.utc_iso(now), "palabra": pid, "tarjeta": t, "r": "visto" if resultado == "ok" else "adelantar",
            "ej": resultado, "src": "ejercicio", "practica": True}
    c = estado(p, t)
    if resultado != "ok" and c is not None and dias.parse_iso(c["due"]) > now:
        p[CAMPO[t]] = {**c, "due": now.astimezone(timezone.utc).isoformat()}
    d.vocab["repasos"].append(fila)
    return fila


def adelantar(d, pid: int, ctx) -> dict:
    return ejercicio(d, pid, "fallo", ctx)


def cola_p(rrs: list[float], fallos: int) -> float:
    """P(провалов >= fallos), если каждый ответ проваливается независимо с вероятностью 1 - rr (Пуассон-биномиальное)."""
    dist = [1.0]
    for x in rrs:
        dist = [a * x + b * (1 - x) for a, b in zip(dist + [0.0], [0.0] + dist)]
    return sum(dist[fallos:])


def etapa(p: dict, cfg=Config) -> str:
    """nueva, madura (все карточки слова прочные) или aprendiendo; журнал не нужен."""
    s = [(estado(p, t) or {}).get("stability") for t in tarjetas(p)]
    return "nueva" if nueva(p) else "madura" if None not in s and min(s) >= cfg.MADURA_S else "aprendiendo"


def recuerdos(rows: list[dict], p: dict, t: str) -> tuple[list[dict], list[dict]]:
    """Оценки карточки слова по времени (rows - vivas) и из них вспоминания: первая оценка - знакомство, а не вспоминание."""
    # по времени: ответы из Anki дописываются в журнал позже, чем даны
    g = sorted((r for r in rows if r["palabra"] == p["id"] and de_fila(r, p) == t and _calificada(r)),
               key=lambda r: dias.parse_iso(r["t"]))
    return g, [r for i, r in enumerate(g) if not (("antes" in r and r["antes"] is None) or (i == 0 and "antes" not in r))]


def analisis_palabra(p: dict, rows: list[dict], ahora: datetime, cfg=Config) -> dict:
    """Память слова по карточкам и автотеги (не хранятся): nueva, aprendiendo, madura, debil, sanguijuela, en_pausa.

    Слабость - неожиданные провалы: по последним VENTANA_DEBIL оценкам вероятность стольких провалов при предсказанной rr.
    Первая оценка карточки - знакомство, а не вспоминание, и в проверку не идет."""
    rows = vivas([r for r in rows if r["palabra"] == p["id"]])
    out = {}
    for t in tarjetas(p):
        g, rec = recuerdos(rows, p, t)
        ult = rec[-cfg.VENTANA_DEBIL:]
        fallos = sum(r["r"] == "fallo" for r in ult)
        pv = cola_p([r.get("rr", cfg.RR_SIN) for r in ult], fallos) if len(ult) >= cfg.DEBIL_MIN and fallos else 1.0
        visto, lapsos = False, 0
        for r in g:
            lapsos += visto and r["r"] == "fallo"
            visto = visto or r["r"] != "fallo"
        c = estado(p, t) or {}
        out[t] = {"reps": len(g), "lapsos": lapsos, "fallos": round(fallos / len(ult), 2) if ult else None,
                  "s": c.get("stability"), "d": c.get("difficulty"), "rr": rr(c, ahora), "p": pv,
                  "debil": pv < cfg.DEBIL_P, "sanguijuela": pv < cfg.SANGUIJUELA_P}
    s = [out[t]["s"] for t in ("rec", "prod") if t in out]
    brecha = out["rec"]["s"] - out["prod"]["s"] if not p.get("forma") and len(s) == 2 and None not in s else None
    tags = [etapa(p, cfg)]
    tags += [x for x in ("debil", "sanguijuela") if any(c[x] for c in out.values())]
    tags += ["en_pausa"] if p.get("suspendida") else []
    return {"tarjetas": out, "brecha_s": brecha, "tags": tags}


def por_palabra(repasos: list[dict]) -> dict[int, list[dict]]:
    """Журнал по словам одним проходом; порядок строк сохраняется (нужен vivas)."""
    out: dict[int, list[dict]] = {}
    for r in repasos:
        out.setdefault(r["palabra"], []).append(r)
    return out


def reconstruir(p: dict, t: str, filas: list[dict], ctx, base: dict | None = None) -> tuple[dict | None, set[date]]:
    """Состояние карточки заново по журналу (перенос из Anki): оценки, шедшие в FSRS, по времени - тот же прогон,
    что Scheduler.reschedule_card. Строкам из Anki без rr дописывает вспоминаемость перед ответом. Состояние и дни оценок.
    base - сохраненное состояние без строк журнала за ним: прогон идет поверх него, только по более новым строкам."""
    card, dias_ = base, set()
    for r in sorted((r for r in vivas(filas) if r["palabra"] == p["id"] and de_fila(r, p) == t and _calificada(r)),
                    key=lambda r: dias.parse_iso(r["t"])):
        cuando = dias.parse_iso(r["t"])
        if base and cuando <= dias.parse_iso(base["last_review"]):
            continue
        if card and r.get("src") == "anki" and "rr" not in r and (x := rr(card, cuando)) is not None:
            r["rr"] = round(x, 4)
        c, _ = SCHEDULER.review_card(Card.from_dict(card) if card else Card(card_id=p["id"]), RATING[r["r"]], review_datetime=cuando if r.get("src") == "anki" else _calculo(card, cuando))
        card = c.to_dict()
        dias_.add(_dia(r, ctx))
    return card, dias_


def reconstruir_sobre(p: dict, t: str, filas: list[dict], ctx) -> tuple[dict | None, set[date]]:
    """reconstruir с сохраненным состоянием: если журнал до его last_review его не дает (aproximar), прогон идет поверх него."""
    card, dias_ = reconstruir(p, t, filas, ctx)
    c = p.get(CAMPO[t])
    if c and c.get("last_review"):
        corte = dias.parse_iso(c["last_review"])
        previo, _ = reconstruir(p, t, [r for r in filas if dias.parse_iso(r["t"]) <= corte], ctx)
        if not previo or abs(previo["stability"] - c["stability"]) > 1e-6:
            card, dias_ = reconstruir(p, t, filas, ctx, base=c)
    return card, dias_


def aproximar(pid: int, intervalo: int, ahora: datetime) -> dict:
    """Карточка из Anki без истории ответов: стабильность - интервал Anki, прошлый ответ - интервал назад, срок сегодня.
    shortcut: дата прошлого ответа и сложность неизвестны (сложность 5 - середина); точнее - due карточки и дата коллекции Anki."""
    return Card(card_id=pid, state=State.Review, stability=float(intervalo), difficulty=5.0,
                last_review=ahora - timedelta(days=intervalo), due=ahora).to_dict()
