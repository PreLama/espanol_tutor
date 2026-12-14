"""Карточки словаря: дубликаты, слияние, удаление (дизайн 5.6)."""
import json
from collections import Counter

from fsrs import Card, Rating, Scheduler

from tutorlib import anki, cli, dias, lexico, store, textin
from tutorlib.ctx import Ctx
from tutorlib.codigos import BAD_CALL, REFUSED, TutorError

SCHEDULER = Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False)
RATING = {"ok": Rating.Good, "pista": Rating.Hard, "fallo": Rating.Again, "facil": Rating.Easy}
GENERO = {a: "m" if a in ("el", "un", "los", "unos") else "f" for a in textin.ARTICLES}  # el billete = un billete
ANKI_REVIEW = "в режиме anki повтор в чате не записывается"


DEFINIDOS = ("el", "la", "los", "las")
# формы глаголов (разбор 2026-12-14): время с русской подсказкой для метки карточки
TIEMPOS = {"presente": "наст.", "indefinido": "прош. законч.", "imperfecto": "прош. незаконч.",
           "futuro": "буд.", "condicional": "усл.", "subjuntivo": "сослаг. наст.",
           "subjuntivo_imperfecto": "сослаг. прош.", "imperativo": "повел.",
           "participio": "причастие", "gerundio": "герундий"}
SIN_PERSONA = ("participio", "gerundio")
PERSONAS = ("yo", "tú", "él", "nosotros", "vosotros", "ellos", "usted", "ustedes")
ALIAS_PERSONA = {"tu": "tú", "el": "él", "ella": "él", "ellas": "ellos", "nosotras": "nosotros", "vosotras": "vosotros"}
FORMA_CAMPOS = ("inf", "tiempo", "persona", "forma", "frase", "nota")
INF_MAX = 40


def etiqueta(f: dict) -> str:
    t = f"{f['inf']} - {f['tiempo'].replace('_', ' ')} ({TIEMPOS[f['tiempo']]})"
    return t + (f", {f['persona']}" if f.get("persona") else "")


def problemas_forma(w: dict, path: str, max_len: int) -> list[str]:
    """Проверка формы из clase; нормализует поля на месте."""
    pr = [f"- {path}.{k}: неизвестное поле" for k in w if k not in FORMA_CAMPOS]
    if w.get("nota", 0) in (None, ""):   # пустая заметка - то же, что ее отсутствие
        w.pop("nota", None)
    for k, lim in (("inf", INF_MAX), ("forma", INF_MAX), ("frase", max_len), ("nota", max_len)):
        if k in w or k != "nota":
            try:
                w[k] = textin.field(w.get(k), f"{path}.{k}", lim)
            except textin.Invalid as e:
                pr.append(f"- {e.msg}")
    if isinstance(w.get("frase"), str) and w["frase"].count("___") != 1:
        pr.append(f"- {path}.frase: нужна фраза с одним ___ на месте формы")
    if not isinstance(w.get("tiempo"), str) or w["tiempo"] not in TIEMPOS:
        pr.append(f"- {path}.tiempo: допустимо {', '.join(TIEMPOS)}")
    elif w["tiempo"] in SIN_PERSONA:
        if w.get("persona") not in (None, ""):
            pr.append(f"- {path}.persona: у {w['tiempo']} лица нет, поле убери")
        w.pop("persona", None)
    else:
        if isinstance(w.get("persona"), str):
            k = textin.search_key(w["persona"])   # NFC: tú с отдельным знаком ударения - тоже tú
            w["persona"] = ALIAS_PERSONA.get(k, k)
        if w.get("persona") not in PERSONAS:
            pr.append(f"- {path}.persona: допустимо {', '.join(PERSONAS)}")
    return pr


def add_forma(vocab: dict, item: dict, t: str, fuente: str, clase_id: str | None) -> tuple[dict, bool]:
    """Форма глагола - карточка словаря с пометкой forma; та же форма (ключ) добавляет фразу, а не карточку."""
    f = {k: item[k] for k in ("inf", "tiempo", "persona", "nota") if item.get(k)}
    k = textin.clave_forma(f)
    p = next((x for x in vocab["palabras"] if x.get("forma") and textin.clave_forma(x["forma"]) == k), None)
    if p is None:
        p = {"id": vocab["next_id"], "es": item["forma"], "ru": [etiqueta(f)], "ejemplos": [item["frase"]],
             "fuente": fuente, "tags": ["verbo"], "t": t, "clase_id": clase_id,
             "fsrs": None, "dir": "ru_es", "primer_repaso": None, "anki_id": None, "anki_borrada": False, "forma": f}
        vocab["palabras"].append(p)
        vocab["next_id"] += 1
        return p, True
    p["es"] = item["forma"]   # исправленное написание
    p["forma"]["nota"] = f.get("nota", p["forma"].get("nota"))
    if item["frase"] not in p["ejemplos"]:   # новая фраза - против запоминания ответа по первым словам
        p["ejemplos"].append(item["frase"])
    return p, False


def indice(vocab: dict) -> dict[str, list[dict]]:
    """Слова по ключу дубликата: поиск без прохода по всему словарю на каждое слово. Формы глаголов - не слова."""
    idx: dict[str, list[dict]] = {}
    for p in vocab["palabras"]:
        if p.get("forma"):
            continue
        idx.setdefault(textin.dup_key(p["es"])[0], []).append(p)
    return idx


def find(vocab: dict, es: str, idx: dict[str, list[dict]] | None = None) -> list[dict]:
    key, art = textin.dup_key(es)   # артикль выделяется только при «артикль + одно слово»: у фраз ключ целиком
    idx = indice(vocab) if idx is None else idx
    cand = idx.get(key, ())
    if not cand and art is None and " " in key:   # у фразы определенный артикль слово не меняет («los pantalones cortos»), неопределенный меняет («un poco»)
        w, resto = key.split(" ", 1)
        cand = idx.get(resto, ()) if w in DEFINIDOS else [p for a in DEFINIDOS for p in idx.get(f"{a} {key}", ())]
    out = []
    for p in cand:
        a = textin.dup_key(p["es"])[1]
        if a is None or art is None or GENERO[a] == GENERO[art]:
            out.append(p)
    if len(out) > 1:  # старые данные с парой el/un: точный артикль выбирает одну
        exactas = [p for p in out if textin.dup_key(p["es"])[1] == art]
        if len(exactas) == 1:
            return exactas
    return out


def varias(cards: list[dict]) -> str:
    return "несколько слов подходят: " + ", ".join(p["es"] for p in cards) + "; укажи слово с артиклем"


def add_or_merge(vocab: dict, item: dict, t: str, fuente: str, clase_id: str | None,
                 idx: dict[str, list[dict]] | None = None) -> dict:
    m = find(vocab, item["es"], idx)
    if len(m) > 1:
        raise textin.Invalid(varias(m))
    if not m:
        p = {"id": vocab["next_id"], "es": item["es"],
             "ru": [],
             "ejemplos": [item["ejemplo"]] if item.get("ejemplo") else [], "fuente": fuente,
             "tags": list(dict.fromkeys(item.get("tags") or [])), "t": t, "clase_id": clase_id,
             "fsrs": None, "dir": "es_ru", "primer_repaso": None, "anki_id": None, "anki_borrada": False}
        vocab["palabras"].append(p)
        vocab["next_id"] += 1
        if idx is not None:
            idx.setdefault(textin.dup_key(p["es"])[0], []).append(p)
    else:
        [p] = m
        if textin.dup_key(p["es"])[1] is None and textin.dup_key(item["es"])[1]:
            p["es"] = item["es"]   # слово пришло с артиклем, а хранилось без: род нужен карточке
    have = {textin.ru_key(r) for r in p["ru"]}
    for r in item["ru"]:
        if textin.ru_key(r) not in have:
            have.add(textin.ru_key(r))
            p["ru"].append(r)
    if (ej := item.get("ejemplo")) and ej not in p["ejemplos"]:
        if (h := textin.hueco(ej)) in p["ejemplos"]:   # тот же пример, теперь с формой в {}: старый уточняется
            p["ejemplos"][p["ejemplos"].index(h)] = ej
        else:
            p["ejemplos"].append(ej)
    marcar(p, item.get("campo"), item.get("tags") or [])
    if p["fsrs"] is None:
        p["clase_id"] = clase_id
    return p


def marcar(p: dict, campo: int | None, tags: list[str]) -> None:
    """Новая часть речи или уровень заменяет старые, трудности копятся."""
    if campo is not None:
        p["campo"] = campo
    reemplazo = {g for g in (lexico.CATEGORIAS, lexico.NIVELES) if any(t in g for t in tags)}
    viejos = [t for t in p.get("tags") or [] if not any(t in g for g in reemplazo)]
    p["tags"] = list(dict.fromkeys(viejos + list(tags)))


def _nombres_forma(p: dict) -> list[str]:
    """Как назвать форму в vocab quitar, от короткого к точному: di; di dar; veía ver yo; va ir indefinido él."""
    f = p["forma"]
    return [textin.search_key(" ".join(x for x in partes if x)) for partes in (
        (p["es"],), (p["es"], f["inf"]), (p["es"], f["inf"], f.get("persona")),
        (p["es"], f["inf"], f["tiempo"], f.get("persona")))]


def buscar(vocab: dict, es: str) -> list[dict]:
    """Слово, а если такого нет - форма глагола по написанию или с уточнением для омонимов (_nombres_forma)."""
    k = textin.search_key(es)
    return find(vocab, es) or [p for p in vocab["palabras"] if p.get("forma") and k in _nombres_forma(p)]


def _unico(p: dict, m: list[dict]) -> str:
    """Самое короткое имя формы, которое среди совпадений находит только ее."""
    otros = [x for x in m if x is not p]
    return next((n for n in _nombres_forma(p) if not any(n in _nombres_forma(x) for x in otros)), _nombres_forma(p)[-1])


def quitar(vocab: dict, es: str) -> dict:
    m = buscar(vocab, es)
    if not m:
        raise TutorError(REFUSED, "такого слова нет в словаре: " + es)
    if len(m) > 1 and all(p.get("forma") for p in m):
        raise TutorError(REFUSED, "несколько форм подходят: " + ", ".join(f"{p['es']} ({p['ru'][0]})" for p in m)
                         + "; укажи одну так: " + ", ".join(_unico(p, m) for p in m))
    if len(m) > 1:
        raise TutorError(REFUSED, varias(m))
    vocab["palabras"].remove(m[0])
    return m[0]


def _anki(d: store.Datos) -> bool:
    return store.is_anki(d.state["perfil"])


def _split(d: store.Datos, ctx: Ctx) -> tuple[list[dict], list[dict], int]:
    """Слова со сроком по (срок, id), новые по порядку показа и остаток лимита новых."""
    today = dias.today(ctx)
    con_plazo, nuevas = [], []
    for p in d.vocab["palabras"]:
        if p["fsrs"] is None:
            nuevas.append(p)
        else:
            due = Card.from_dict(p["fsrs"]).due
            if dias.local_day(due, ctx.tz, ctx.cfg.DAY_START_H) <= today:
                con_plazo.append((due, p["id"], p))
    ids = {p["clase_id"] for p in d.vocab["palabras"]}
    ultimo = next((c["id"] for c in reversed(d.state["clases"]) if c["id"] in ids), None)
    nuevas.sort(key=lambda p: (p["clase_id"] != ultimo, -p["id"]))
    hoy = sum(p["primer_repaso"] == today.isoformat() for p in d.vocab["palabras"])
    hoy_f = sum(p["primer_repaso"] == today.isoformat() and bool(p.get("forma")) for p in d.vocab["palabras"])
    # формы первыми, но не больше своей квоты: их пул конечен, а слова идут потоком
    nuevas = [p for p in nuevas if p.get("forma")][:max(0, ctx.cfg.NEW_FORMAS_PER_DAY - hoy_f)] + \
             [p for p in nuevas if not p.get("forma")]
    return [x[2] for x in sorted(con_plazo, key=lambda x: x[:2])], nuevas, max(0, ctx.cfg.NEW_PER_DAY - hoy)


def _tarjeta(p: dict, n: int = 0) -> dict:
    es, ru = p["es"], ", ".join(p["ru"])
    pregunta, respuesta = (es, ru) if p["dir"] == "es_ru" else (ru, es)
    # примеры по очереди, чтобы слово не запоминалось одной фразой; при es_ru слово уже в вопросе - пример целиком
    ej = p["ejemplos"][n % len(p["ejemplos"])] if p["ejemplos"] else ""
    if p["dir"] == "ru_es" and (f := textin.forma_en(ej)) and f.casefold() not in es.casefold():
        respuesta += f" (во фразе: {f})"   # в пропуск ученик пишет форму из фразы, а не словарную
    return {"id": p["id"], "dir": p["dir"], "pregunta": pregunta, "respuesta": respuesta,
            "ejemplo": textin.completar(ej, es) if ej and p["dir"] == "es_ru" else textin.hueco(ej)}


def due(d: store.Datos, ctx: Ctx) -> list[dict]:
    if _anki(d):
        cards = sorted(d.vocab["palabras"], key=lambda p: -p["id"])
    else:
        con_plazo, nuevas, resto = _split(d, ctx)
        cards = con_plazo + nuevas[:resto]
    vistos = Counter(r["palabra"] for r in d.vocab["repasos"])
    return [_tarjeta(p, vistos[p["id"]]) for p in cards[:ctx.cfg.SESSION_MAX]]


def count_due(d: store.Datos, ctx: Ctx) -> int:
    if _anki(d):
        return 0
    con_plazo, nuevas, resto = _split(d, ctx)
    return len(con_plazo) + min(len(nuevas), resto)


def review(d: store.Datos, pid: int, outcome: str, ctx: Ctx) -> str | None:
    if _anki(d):
        raise TutorError(REFUSED, ANKI_REVIEW)
    p = next((x for x in d.vocab["palabras"] if x["id"] == pid), None)
    if p is None:
        raise TutorError(REFUSED, f"слова с номером {pid} нет в словаре: возможно, его убрали")
    now = ctx.clock()
    prev = next((r for r in reversed(d.vocab["repasos"]) if r["palabra"] == pid), None)
    if prev and prev["r"] == outcome and abs((now - dias.parse_iso(prev["t"])).total_seconds()) < ctx.cfg.REPETIDO_S:
        return None  # двойной вызов за одну реплику: вторая оценка исказила бы интервал; другой исход - это исправление
    if p["fsrs"] is None:
        card = Card(card_id=pid)
        p["primer_repaso"] = dias.today(ctx).isoformat()
    else:
        card = Card.from_dict(p["fsrs"])
        if card.last_review:
            now = max(now, card.last_review)  # часы Mac ушли назад: расписание не откатывается
    card, _ = SCHEDULER.review_card(card, RATING[outcome], review_datetime=now)
    p["fsrs"] = card.to_dict()
    if outcome != "fallo" and not p.get("forma"):   # после провала то же направление: иначе узнавание маскирует провал в продуктивную сторону; форма всегда RU→ES
        p["dir"] = "ru_es" if p["dir"] == "es_ru" else "es_ru"
    rating = RATING[outcome].name.lower()
    d.vocab["repasos"].append({"t": dias.utc_iso(now), "palabra": pid, "r": outcome, "rating": rating})
    return rating


def cmd_due(ctx: Ctx, _args, _stdin):
    d = store.load(ctx)
    lines = ["режим anki: этот повтор в Anki не засчитается"] if _anki(d) else []
    fallos = Counter()   # провалы подряд, до последнего успеха
    for r in d.vocab["repasos"]:
        fallos[r["palabra"]] = fallos[r["palabra"]] + 1 if r["r"] == "fallo" else 0
    cards = due(d, ctx)
    formas = {p["id"] for p in d.vocab["palabras"] if p.get("forma")}
    lines += [f"{c['id']} | {'ФОРМА' if c['id'] in formas else 'ES→RU' if c['dir'] == 'es_ru' else 'RU→ES'} | {c['pregunta']} | "
              f"{c['respuesta']} | {c['ejemplo'] or '-'}"
              + (f" | провалов: {fallos[c['id']]}" if fallos[c["id"]] >= ctx.cfg.LAPSOS_DIFICIL else "")
              for c in cards]
    if not cards:
        lines.append("сейчас повторять нечего")
        _, nuevas, resto = _split(d, ctx)   # иначе «нечего» при исчерпанном лимите читается как «слов нет»
        esperan = sum(p["fsrs"] is None for p in d.vocab["palabras"]) - min(len(nuevas), resto)   # и формы сверх своей квоты
        if not _anki(d) and esperan > 0:
            lines.append(f"новых слов в очереди: {esperan}, придут в следующие дни, по {ctx.cfg.NEW_PER_DAY} в день")
    print("\n".join(lines), file=ctx.out)
    return 0


def cmd_review(ctx: Ctx, args, _stdin):
    rating, marks = store.write_cycle(ctx, lambda d: review(d, args.id, args.resultado, ctx))
    print("\n".join([f"записано: {rating}" if rating else "уже записано", *marks]), file=ctx.out)
    return 0


def cmd_quitar(ctx: Ctx, args, _stdin):
    try:
        es = textin.field(" ".join(args.es), "es", ctx.cfg.FIELD_MAX)
        textin.dup_key(es)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, e.msg) from None
    def mutate(d):
        m = buscar(d.vocab, es)
        ult = store.ultimo_snap(ctx)
        # только слово моложе последнего снимка: иначе серия удалений вытеснила бы ротацией всю историю
        if len(m) == 1 and (ult is None or not m[0].get("t") or dias.parse_iso(m[0]["t"]) >= ult):
            # shortcut: снимок той же секунды не перезаписывается; значимо только для скриптов, тогда - имя с долями секунды
            store.snapshot(ctx)
            store.rotate(ctx)
        return quitar(d.vocab, es), d.state["perfil"].get("vocab_modo")
    (card, modo), marks = store.write_cycle(ctx, mutate)
    lines = [f"удалено: {card['es']}", *marks]
    if modo == "anki" and card.get("anki_id"):
        msg = anki.delete_note(ctx, card["anki_id"], card["es"])  # вне замка
        if msg:
            lines.append(msg)
    print("\n".join(lines), file=ctx.out)
    return 0


MARCAR_EJEMPLO = """tutor vocab marcar --json '[{"id": 12, "campo": 4, "tags": ["sustantivo", "nivel_a1"]}]'"""


def cmd_campos(ctx: Ctx, _args, _stdin):
    lines = [f"{n} | {es} | {ru}" for n, (es, ru) in lexico.CAMPOS.items()]
    lines += ["часть речи (один): " + ", ".join(lexico.CATEGORIAS),
              "трудности (ноль или несколько): " + ", ".join(lexico.DIFICULTADES),
              "уровень (один): " + ", ".join(lexico.NIVELES)]
    print("\n".join(lines), file=ctx.out)
    return 0


def cmd_sin_marcar(ctx: Ctx, _args, _stdin):
    pal = [p for p in store.load(ctx).vocab["palabras"] if lexico.sin_marcar(p)]
    lines = [f"{p['id']} | {p['es']} | {', '.join(p['ru'])} | {p['ejemplos'][0] if p['ejemplos'] else '-'}"
             for p in pal[:ctx.cfg.SIN_MARCAR_MAX]]
    if len(pal) > ctx.cfg.SIN_MARCAR_MAX:
        lines.append(f"и еще {len(pal) - ctx.cfg.SIN_MARCAR_MAX}: после разметки вызови снова")
    if lines:   # подсказка формы и списков: правило в хуке короткое, детали - здесь
        lines += ["разметь одним вызовом: " + MARCAR_EJEMPLO,
                  "campo - номер темы, tags - часть речи, уровень и трудности; списки - tutor vocab campos"]
    print("\n".join(lines or ["все слова размечены"]), file=ctx.out)
    return 0


def cmd_marcar(ctx: Ctx, args, _stdin):
    try:
        items = json.loads(args.json or "")
    except (ValueError, RecursionError):   # глубокая вложенность дает RecursionError
        raise TutorError(BAD_CALL, "JSON не разобран. Форма: " + MARCAR_EJEMPLO) from None
    if not (isinstance(items, list) and items and all(isinstance(x, dict) for x in items)):
        raise TutorError(BAD_CALL, "нужен список слов. Форма: " + MARCAR_EJEMPLO)
    pr = []
    ids = [x.get("id") for x in items]
    if len(set(map(repr, ids))) < len(ids):
        pr.append("- один id указан дважды")
    for i, x in enumerate(items):
        path = f"[{i}]"
        if set(x) - {"id", "campo", "tags"} or type(x.get("id")) is not int or "campo" not in x \
                or not isinstance(x.get("tags"), list):
            pr.append(f"- {path}: нужны id, campo и tags")
            continue
        pr += lexico.problemas(x, path)
        if not any(t in lexico.CATEGORIAS for t in x["tags"]) or not any(t in lexico.NIVELES for t in x["tags"]):
            pr.append(f"- {path}.tags: нужны часть речи и уровень")
    if pr:
        print("\n".join([*pr, "форма: " + MARCAR_EJEMPLO, "списки: tutor vocab campos"]), file=ctx.out)
        raise TutorError(BAD_CALL, "разметка не записана")

    def mutate(d):
        by_id = {p["id"]: p for p in d.vocab["palabras"]}
        if falta := [x["id"] for x in items if x["id"] not in by_id]:
            raise TutorError(REFUSED, "слов с номерами " + ", ".join(map(str, falta)) + " нет в словаре, разметка не записана")
        for x in items:
            marcar(by_id[x["id"]], x["campo"], x["tags"])
        return len(items), sum(lexico.sin_marcar(p) for p in d.vocab["palabras"])
    (n, resto), marks = store.write_cycle(ctx, mutate)
    print("\n".join([f"размечено слов: {n}" + (f", осталось {resto}" if resto else ""), *marks,
                     *anki.send_pending(ctx, siempre=True)]), file=ctx.out)
    return 0


def setup_cli(sub):
    g = sub.add_parser("vocab").add_subparsers(dest="vocab_cmd", required=True)
    q = g.add_parser("quitar")
    q.add_argument("es", nargs="+")
    q.set_defaults(_func=cmd_quitar)
    g.add_parser("due").set_defaults(_func=cmd_due)
    r = g.add_parser("review")
    r.add_argument("id", type=int)
    r.add_argument("resultado", choices=RATING)
    r.set_defaults(_func=cmd_review)
    g.add_parser("campos").set_defaults(_func=cmd_campos)
    g.add_parser("sin_marcar").set_defaults(_func=cmd_sin_marcar)
    m = g.add_parser("marcar")
    m.add_argument("--json", default=None)
    m.set_defaults(_func=cmd_marcar)


cli.register("vocab", setup_cli)
