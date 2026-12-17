"""Профиль ученика и знакомство; perfil set (дизайн 5.2, 5.3)."""
import random
from itertools import zip_longest
from typing import Callable

from tutorlib import anki, cli, curriculum, dias, store, temas, textin
from tutorlib.codigos import BAD_CALL, REFUSED, TutorError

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


def _minutos(v: str) -> int:
    if not (v.isascii() and v.isdigit() and 5 <= int(v) <= 120):
        raise textin.Invalid("допустимо целое число минут от 5 до 120")
    return int(v)


FIELDS: dict[str, Callable[[str], object]] = {
    "nombre": _text, "genero": _one_of("f", "m"), "trato": _one_of("ty", "vy"),
    "escuela": _text, "nivel_curso": _one_of(*temas.LEVELS), "unidad": _text, "estudia": _text,
    "objetivos": _objetivos, "trabajo": _text,
    "nivel": _one_of(*temas.LEVELS), "espanol": _one_of("ru", "mixto", "es"),
    "vocab_modo": _one_of("builtin", "anki"), "anki_mazo": _text, "anki_perfil": _text,
    "onboarding": _one_of("listo", "repetir"),
    "minutos_dia": _minutos, "respuesta": _one_of("auto", "botones", "escribir"),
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


def set_fields(d: store.Datos, cur, pairs: list[tuple[str, str]], ctx, anki_datos: list | None = None) -> list[str]:
    """anki_datos - карточки и ответы из Anki для возврата в панель (anki.precheck_switch с leer, до замка)."""
    state = d.state
    temas.canon(state, cur, ctx.cfg, ctx.tz)
    vals = _parse(pairs, ctx.cfg)
    p = state["perfil"]
    if vals.get("onboarding") == "repetir":
        return [repetir(state, cur, vals)]
    if "onboarding" in vals and not (vals.get("nivel") or vals.get("nivel_curso") or p.get("nivel")):
        raise TutorError(BAD_CALL, "onboarding=listo только с уровнем: perfil set nivel=A2 onboarding=listo")
    antes = p.get("onboarding") == "listo"
    viejo, ix = p.get("nivel"), temas.LEVELS.index
    tope = max(ix(x) for x in (p.get("nivel_tope"), viejo, temas.LEVELS[0]) if x)
    # расстановка свободна, пока нет ни listo, ни блока практики: незакрытое знакомство шлюз не обходит
    cerrado = antes or any(temas.practicada(e) for e in state["temas"].values())
    meta = vals.get("nivel") or (None if antes else vals.get("nivel_curso"))
    # дальше вверх - на шаг и по данным; вниз и обратно до уже бывшего уровня - свободно
    # итог лесенки ставится и после закрытого знакомства: выше него - только через шлюз
    ls = lesenka(state, cur)
    pl = ls["nivel"] if ls["sig"] is None else None   # только законченная лесенка: прерванная итог не доказала
    if cerrado and viejo and meta and ix(meta) > tope and not (pl and ix(meta) <= ix(pl)):
        info = temas.nivel_info(state, cur, ctx.cfg, ctx.clock(), ctx.tz)
        if ix(meta) != ix(viejo) + 1 or not info["sobre_umbral"]:
            raise TutorError(REFUSED, f"уровень не изменен: вверх - на один шаг и после nivel_subir: si (сейчас {temas.nivel_texto(info)}, "
                                      f"дней практики {info['dias']} из {info['dias_min']}, проверка: {temas.prueba_texto(info)}); понизить можно сразу")
    esp_viejo = ESPANOL_POR_NIVEL.get(p.get("nivel"))   # espanol, взятый по умолчанию от прежнего уровня
    traslado = []
    if store.is_anki(p) and vals.get("vocab_modo") == "builtin":
        if anki_datos is None:   # режим сменился между чтением и замком: без данных Anki расписание не переносится
            raise TutorError(REFUSED, "режим словаря сменился во время вызова: попроси переключить снова")
        traslado = [anki.volver_a_builtin(d.vocab, anki_datos, ctx)]  # под замком, вместе со сменой режима (5.6)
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
    if p.get("nivel") != viejo:
        p.setdefault("nivel_tope", temas.LEVELS[tope])
        if not viejo or not cerrado or ix(p["nivel"]) > tope:   # с этой даты срок на уровне и блоки в его счет; понижение и возврат дату не сбрасывают
            p["nivel_desde"], p["nivel_tope"] = dias.now_iso(ctx), p["nivel"]
            p.pop("prueba", None)   # проверка сдается на каждом уровне заново
    if "onboarding" in vals:
        p["onboarding"] = "listo"
    return ["профиль записан: " + ", ".join(vals), *traslado]


def onboarding(state) -> str:
    p = state["perfil"]
    if p.get("onboarding") == "listo":
        return "listo"
    filled = any(p.get(k) not in (None, []) for k in (*ANKETA, "trabajo", "nivel"))
    pl = any(r.get("pl") for e in state["temas"].values() for r in e.get("res", []))
    return "parcial" if filled or p.get("trato", "ty") != "ty" or pl else "pendiente"


def anketa_faltan(state) -> list[str]:
    p = state["perfil"]
    if p.get("onboarding") == "repetir":   # повтор лесенки: анкета уже была
        return []
    out = [k for k in ANKETA if p.get(k) in (None, [])]
    if "trabajo" in (p.get("objetivos") or []) and not p.get("trabajo"):
        out.append("trabajo")
    return out


def placement(state, cur) -> list[tuple[str, str, bool]]:
    return [(r["tema"], r["nivel"], r["ok"]) for r in lesenka_filas(state, cur)]


# методика лесенки: поднимается, когда проверка уровня меняется так, что старый итог не годится;
# ученик с итогом прошлой версии может пройти лесенку заново (perfil set onboarding=repetir)
LESENKA_V = 2


def version(r: dict) -> int:
    """Версия методики строки лесенки или рассказа: v1 - строки без текста задания, v2 - блоки до пометки версии."""
    return r.get("v") or (2 if "q" in r or "texto" in r else 1)


def repetir_posible(state, cur) -> bool:
    """Знакомство закрыто, лесенка проходилась по прошлой методике, а по нынешней не закончена."""
    viejas = any(r.get("pl") and version(r) < LESENKA_V for e in state["temas"].values() for r in e.get("res", []))
    return state["perfil"].get("onboarding") == "listo" and viejas and lesenka(state, cur)["sig"] is not None


def repetir(state, cur, vals) -> str:
    if len(vals) > 1:
        raise TutorError(BAD_CALL, "onboarding=repetir - отдельным вызовом: perfil set onboarding=repetir")
    if not repetir_posible(state, cur):
        raise TutorError(REFUSED, "проверка уровня проходится заново только после смены методики проверки; "
                                  "уровень меняется через ajustes: вниз сразу, вверх - по nivel_subir")
    state["perfil"]["onboarding"] = "repetir"
    return "проверка уровня открыта заново, анкета не нужна; " + lesenka_texto(lesenka(state, cur))


BLOQUE = 5          # заданий одного уровня в блоке лесенки
BLOQUE_EXT = 8      # спорный блок (3 или 4 из 5) дополняется до 8 заданий
BLOQUE_EXT_OK = 6   # верных из 8, чтобы уровень был сдан
INICIO = "A2"       # уровень первого блока, если курс не назван
TIPOS_LESENKA = ("gramatica", "tiempo", "contraste")
SIN_LESENKA = ("acentuacion", "tilde_diacritica")   # ударение при наборе в лесенке - описка, точкой быть не может
ITEM_MAX = 600      # текст задания лесенки: «верно или неверно» с текстом в 3-4 фразы
TIEMPOS_BLOQUE = 2  # заданий на времена и их выбор в одном блоке
ESCRITO_MAX = 2000


def _grupo(cur, tid) -> set[str]:
    """Тема и ее предпосылки того же уровня: indefinido_imperfecto и perfecto_indefinido делят indefinido."""
    t = cur[tid]
    return {tid, *(r for r in t.requiere if r in cur and cur[r].nivel == t.nivel)}


def lesenka_filas(state, cur) -> list[dict]:
    """Задания лесенки по порядку. Записи прошлой методики (version) не в счет."""
    rows = [{**r, "tema": tid, "nivel": cur[tid].nivel, "ok": r["r"] == "ok"}
            for tid, e in state["temas"].items() if tid in cur for r in e.get("res", []) if r.get("pl") and version(r) == LESENKA_V]
    return sorted(rows, key=lambda r: r.get("n", 0))


def _bloques(rows) -> list[dict]:
    out = []
    for r in rows:   # уровень проверяется один раз, поэтому блок - подряд идущие задания одного уровня
        if not out or out[-1]["nivel"] != r["nivel"]:
            out.append({"nivel": r["nivel"], "n": 0, "ok": 0})
        out[-1]["n"] += 1
        out[-1]["ok"] += r["ok"]
    for b in out:
        if b["n"] >= BLOQUE_EXT:
            b["pasa"], b["spornyi"] = b["ok"] >= BLOQUE_EXT_OK, b["ok"] in (BLOQUE_EXT_OK - 1, BLOQUE_EXT_OK)
        elif b["n"] == BLOQUE and b["ok"] not in (BLOQUE - 2, BLOQUE - 1):
            b["pasa"], b["spornyi"] = b["ok"] == BLOQUE, False
    return out


def lesenka(state, cur) -> dict:
    """Ход лесенки: блок 5 заданий уровня; 5 из 5 - выше, 0-2 - ниже, 3-4 - еще 3 задания, из 8 сдан при 6.
    Каждый уровень один раз. Рассказ решает только спорные блоки (5 или 6 из 8)."""
    rows, L = lesenka_filas(state, cur), temas.LEVELS
    bloques = _bloques(rows)
    hechos = {b["nivel"]: b for b in bloques if "pasa" in b}
    if bloques and "pasa" not in bloques[-1]:
        sig = bloques[-1]["nivel"]
    elif not bloques:
        sig = state["perfil"].get("nivel") or INICIO
    else:
        b = bloques[-1]
        i = L.index(b["nivel"]) + (1 if b["pasa"] else -1)
        sig = L[i] if 0 <= i < len(L) and L[i] not in hechos else None
    escrito = state["perfil"].get("escrito")
    escrito = escrito if escrito and version(escrito) == LESENKA_V else None   # рассказ прошлой методики не в счет
    pasa, decidio = {lv: b["pasa"] for lv, b in hechos.items()}, set()
    for lv, b in hechos.items():
        arriba = L[L.index(lv) + 1] if lv != L[-1] else None
        # рассказ двигает итог только между проверенными уровнями: спорный несданный становится сданным,
        # если уровень выше проверен; спорный сданный - несданным, если выше ничего не сдано
        if b["spornyi"] and escrito and (arriba in hechos if not b["pasa"] else not hechos.get(arriba, {}).get("pasa")):
            pasa[lv] = L.index(escrito["nivel"]) >= L.index(lv)
            decidio.add(lv)
    nivel = next((lv for lv in L if lv in pasa and not pasa[lv]), None)
    if nivel is None and pasa:
        nivel = L[min(max(L.index(lv) for lv in pasa) + 1, len(L) - 1)]
    usados = set().union(*(_grupo(cur, r["tema"]) for r in rows)) if rows else set()
    bloque = [r for r in rows if bloques and "pasa" not in bloques[-1] and r["nivel"] == sig]
    tiempos = sum(cur[r["tema"]].tipo != "gramatica" for r in bloque) >= TIEMPOS_BLOQUE
    libres = [t for t in curriculum.vivos(cur, sig) if t.tipo in TIPOS_LESENKA and t.id not in SIN_LESENKA
              and not _grupo(cur, t.id) & usados
              and not (tiempos and t.tipo != "gramatica")] if sig else []
    # у каждого ученика свой порядок тем, иначе все получали бы одни и те же задания
    p = state["perfil"]
    random.Random(p.get("nivel_desde") or f"{p.get('nombre')}{p.get('estudia')}{p.get('escuela')}").shuffle(libres)
    por_tipo = [[t.id for t in libres if t.tipo == x] for x in TIPOS_LESENKA]
    libres = [x for fila in zip_longest(*por_tipo) for x in fila if x]   # список чередует типы
    if sig and not libres:   # уровень исчерпан ограничениями - любая еще не бывшая тема уровня
        libres = [t.id for t in curriculum.vivos(cur, sig) if t.id not in {r["tema"] for r in rows} and t.id not in SIN_LESENKA]
    return {"rows": rows, "hechos": hechos, "pasa": pasa, "sig": sig, "nivel": nivel, "usados": usados,
            "libres": libres, "escrito": escrito, "decidio": decidio}


def lesenka_check(state, cur, tid) -> None:
    """Запись задания лесенки: тема уровня текущего блока, не из уже проверенной группы."""
    ls = lesenka(state, cur)
    if ls["sig"] is None:
        raise TutorError(BAD_CALL, "лесенка закончена: " + lesenka_texto(ls))
    if tid not in ls["libres"]:
        raise TutorError(BAD_CALL, f"в лесенке сейчас уровень {ls['sig']}, темы: " + ", ".join(ls["libres"][:3]))


def lesenka_texto(ls) -> str:
    """Строка для репетитора: какое задание дальше, из каких тем, и итог на сейчас."""
    n = len(ls["rows"])
    if ls["sig"]:
        b = sum(r["nivel"] == ls["sig"] for r in ls["rows"])
        de = BLOQUE_EXT if b >= BLOQUE else BLOQUE
        paso = f"задание {n + 1}, блок уровня {ls['sig']} ({b + 1} из {de}), темы: " + ", ".join(ls["libres"][:3])
    elif ls["escrito"]:
        paso = f"закончена после {n} заданий, рассказ: {ls['escrito']['nivel']}"
    else:
        paso = f"закончена после {n} заданий, дальше рассказ, тема уровня {ls['nivel']}"
    cuenta = ", ".join(f"{lv} {'сдан' if ls['pasa'][lv] else 'не сдан'} {b['ok']} из {b['n']}"
                       + (" (спорный, решил рассказ)" if lv in ls["decidio"] else " (спорный)" if b["spornyi"] else "")
                       for lv, b in ls["hechos"].items())
    if ls["sig"]:   # итог незаконченной лесенки не показываем: модель приняла бы его за окончательный
        return f"лесенка: {paso}" + (f"; блоки: {cuenta}" if cuenta else "")
    return f"лесенка: {paso}; итог: {ls['nivel'] or '-'}" + (f" ({cuenta})" if cuenta else "")


def cmd_escrito(ctx, args, _stdin):
    """Рассказ в конце лесенки: уровень по рубрике ставит репетитор, текст хранится для разбора."""
    cur = curriculum.load(ctx.curriculum_path)
    try:
        texto = textin.field(args.texto, "рассказ", ESCRITO_MAX)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, f"{e.msg}; форма: tutor escrito <уровень> --texto '...'") from None

    def mutate(d):
        p = d.state["perfil"]
        ls = lesenka(d.state, cur)
        if p.get("onboarding") == "listo" or not ls["rows"] or ls["sig"] or ls["escrito"]:
            raise TutorError(BAD_CALL, "рассказ записывается один раз, после законченной лесенки и до конца знакомства")
        p["escrito"] = {"t": dias.now_iso(ctx), "nivel": args.nivel, "texto": texto, "v": LESENKA_V}
        return lesenka_texto(lesenka(d.state, cur))

    line, marks = store.write_cycle(ctx, mutate)
    print("\n".join([line, *marks]), file=ctx.out)
    return 0


def _setup_escrito(sub):
    p = sub.add_parser("escrito", usage="tutor escrito A1|A2|B1|B2 --texto '...' (текст ученика одной строкой)")
    p.add_argument("nivel", choices=temas.LEVELS)
    p.add_argument("--texto", default="")
    p.set_defaults(_func=cmd_escrito)


def cmd_perfil_set(ctx, args, _stdin):
    pairs = []
    for raw in args.pares:
        k, eq, v = raw.partition("=")
        if not eq:
            raise TutorError(BAD_CALL, f"в паре нет знака «=»; {FORMA}")
        pairs.append((k, v))
    cur = curriculum.load(ctx.curriculum_path)
    # чтение вне замка - только решение, нужен ли precheck; настоящая смена режима проверяется в set_fields под замком
    modo, es_anki = dict(pairs).get("vocab_modo"), store.is_anki(store.load(ctx).state["perfil"])
    a_anki, a_panel = modo == "anki" and not es_anki, modo == "builtin" and es_anki
    # до замка: отказ отменяет весь вызов; возврат в панель заодно читает историю из Anki
    datos = anki.precheck_switch(ctx, leer=a_panel) if a_anki or a_panel else None
    lines, marks = store.write_cycle(ctx, lambda d: set_fields(d, cur, pairs, ctx, datos))
    # в Anki: заметки (и поле prod открытых RU-ES) отправляются, затем сроки карточек - уже с карточками ru-es
    print("\n".join([*lines, *marks, *(anki.send_pending(ctx, siempre=True) + anki.exportar(ctx) if a_anki else [])]), file=ctx.out)
    return 0


def cmd_prueba(ctx, args, _stdin):
    """Итог переходной проверки: счет пишет репетитор, порог и право на проверку решает код."""
    cur = curriculum.load(ctx.curriculum_path)

    def mutate(d):
        temas.canon(d.state, cur, ctx.cfg, ctx.tz)
        info = temas.nivel_info(d.state, cur, ctx.cfg, ctx.clock(), ctx.tz)
        if args.de < ctx.cfg.PRUEBA_MIN_ITEMS or not 0 <= args.ok <= args.de:
            raise TutorError(BAD_CALL, f"форма: tutor prueba верных всего, в проверке не меньше {ctx.cfg.PRUEBA_MIN_ITEMS} пунктов")
        if not info["prueba_lista"]:
            raise TutorError(REFUSED, f"проверка не записана: она открыта при nivel_prueba: si (сейчас {temas.nivel_texto(info)}, "
                                      f"дней практики {info['dias']}, проверка: {temas.prueba_texto(info)})")
        d.state["perfil"]["prueba"] = {"t": dias.now_iso(ctx), "ok": args.ok, "de": args.de, "nivel": info["nivel"]}
        return "проверка: " + temas.prueba_texto(temas.nivel_info(d.state, cur, ctx.cfg, ctx.clock(), ctx.tz))

    line, marks = store.write_cycle(ctx, mutate)
    print("\n".join([line, *marks]), file=ctx.out)
    return 0


def _setup_prueba(sub):
    p = sub.add_parser("prueba")
    p.add_argument("ok", type=int)
    p.add_argument("de", type=int)
    p.set_defaults(_func=cmd_prueba)


def _setup(sub):
    p = sub.add_parser("perfil").add_subparsers(dest="_perfil", required=True)
    s = p.add_parser("set")
    s.add_argument("pares", nargs="+")
    s.set_defaults(_func=cmd_perfil_set)


cli.register("perfil", _setup)
cli.register("prueba", _setup_prueba)
cli.register("escrito", _setup_escrito)
