"""Запись урока: проверка «все или ничего», применение и блок clases/<день>.md (дизайн 5.5)."""
import copy
import hashlib
import json
from datetime import date, timedelta

from tutorlib import anki, cli, curriculum, dias, errores, lexico, store, temas, textin, vocab
from tutorlib.codigos import BAD_CALL, REFUSED, TutorError

EJEMPLO = ('{"unidad": "5", "palabras": [{"es": "el billete", "ru": ["билет"], '
           '"ejemplo": "Compré el {billete} en la estación."}], "errores": [{"sub": "concordancia"}]}')
FORMA = "tutor clase --json '{...}' (апостроф внутри JSON - только ’, прямой рвет аргумент)"
TOP = ("resumen_md", "unidad", "temas", "palabras", "formas", "errores", "luego", "explicado", "foto")


def parse(raw: str) -> dict:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as e:
        raise TutorError(BAD_CALL, f"JSON урока не разобран: строка {e.lineno}, позиция {e.colno}") from None
    except ValueError:  # число длиннее лимита цифр Python
        raise TutorError(BAD_CALL, "JSON урока не разобран: слишком длинное число") from None
    if not isinstance(payload, dict):
        raise TutorError(BAD_CALL, "JSON урока должен быть объектом {...}")
    return payload


def clase_id(payload: dict, day: date) -> str:
    s = json.dumps({"dia": day.isoformat(), "clase": payload}, sort_keys=True, ensure_ascii=False,
                   separators=(",", ":"))
    return hashlib.sha256(s.encode()).hexdigest()[:16]


class _Problems(list):
    def field(self, obj, key, path, cfg, max_len=None, multiline=False):
        try:
            obj[key] = textin.field(obj[key], path, max_len or cfg.FIELD_MAX, multiline)
            return True
        except textin.Invalid as e:
            self.append(f"- {e.msg}")
            return False

    def keys(self, obj, allowed, path):
        for k in obj:
            if k not in allowed:
                self.append(f"- {path}.{k}: неизвестное поле")


def _tema_ok(d, cur, tid, nuevos) -> bool:
    return isinstance(tid, str) and (temas.resolve_id(d.state, cur, tid) is not None or tid in nuevos)


def _no_tema(path, tid) -> str:
    return f"- {path}: нет темы {tid}, найди id через tutor tema buscar"


def validate(payload: dict, d, cur, cfg) -> list[str]:
    pr = _Problems()
    nuevos = {}   # личные темы, создаваемые этим уроком: на них можно ссылаться в errores
    for k in ("resumen_md", "unidad"):  # пустое необязательное поле - то же, что его отсутствие
        if payload.get(k, 0) in (None, ""):
            del payload[k]
    for k in payload:
        if k not in TOP:
            pr.append(f"- {k}: неизвестное поле")
    if "resumen_md" in payload:
        pr.field(payload, "resumen_md", "resumen_md", cfg, cfg.RESUMEN_MAX, multiline=True)
    if "unidad" in payload:
        u = payload["unidad"]
        if isinstance(u, int) and not isinstance(u, bool):
            payload["unidad"] = str(u)
        if isinstance(payload["unidad"], str):
            pr.field(payload, "unidad", "unidad", cfg)
        else:
            pr.append("- unidad: нужна строка или число")
    if "foto" in payload and not isinstance(payload["foto"], bool):
        pr.append("- foto: нужно true или false")
    for k in ("temas", "palabras", "formas", "errores", "luego", "explicado"):
        if k in payload and not isinstance(payload[k], list):
            pr.append(f"- {k}: нужен список")
            payload[k] = []
    if not (payload.get("temas") or payload.get("palabras") or payload.get("formas") or payload.get("explicado")
            or "unidad" in payload):
        pr.append("- temas, palabras, formas, explicado или unidad: нужен хотя бы один")
    if len(payload.get("formas", [])) > cfg.FORMAS_CLASE_MAX:
        pr.append(f"- formas: не больше {cfg.FORMAS_CLASE_MAX} за урок")
    claves = set()
    for i, w in enumerate(payload.get("formas", [])):
        p = f"formas[{i}]"
        if not isinstance(w, dict):
            pr.append(f"- {p}: нужен объект формы")
            continue
        n = len(pr)
        pr.extend(vocab.problemas_forma(w, p, cfg.FIELD_MAX))
        if len(pr) == n:
            k = textin.clave_forma(w)
            if k in claves:
                pr.append(f"- {p}: та же форма указана дважды")
            claves.add(k)

    for i in range(len(payload.get("temas", []))):
        p, t = f"temas[{i}]", payload["temas"][i]
        if isinstance(t, str):
            t = payload["temas"][i] = {"id": t}
        if not isinstance(t, dict):
            pr.append(f"- {p}: нужен id темы или объект")
            continue
        if "id" in t:
            pr.keys(t, ("id",), p)
            if not _tema_ok(d, cur, t["id"], nuevos):
                pr.append(_no_tema(f"{p}.id", t["id"]))
            continue
        pr.keys(t, ("es", "nivel", "ru"), p)
        if "es" not in t:
            pr.append(f"- {p}.es: нужен id или es с nivel")
        elif pr.field(t, "es", f"{p}.es", cfg):
            try:
                pid, choque = temas.personal_id(d.state, t["es"])
                prev = nuevos.setdefault(pid, t["es"])
                if choque or textin.search_key(prev) != textin.search_key(t["es"]):
                    pr.append(f"- {p}.es: слаг {pid} уже занят другим названием, дай другое")
            except textin.Invalid as e:
                pr.append(f"- {p}.{e.msg}")
        if t.get("nivel") not in temas.LEVELS:
            pr.append(f"- {p}.nivel: допустимо {', '.join(temas.LEVELS)}")
        if t.get("ru") is not None:
            pr.field(t, "ru", f"{p}.ru", cfg)

    prueba = {"palabras": [], "next_id": d.vocab["next_id"]}   # пробное слияние: только записи, куда слова могут слиться
    idx = vocab.indice(d.vocab) if payload.get("palabras") else {}   # один проход по словарю на весь урок
    for i, w in enumerate(payload.get("palabras", [])):
        p, n = f"palabras[{i}]", len(pr)
        if not isinstance(w, dict):
            pr.append(f"- {p}: нужен объект слова")
            continue
        for k in ("ejemplo", "tags"):
            if w.get(k, 0) in (None, ""):
                del w[k]
        pr.keys(w, ("es", "ru", "ejemplo", "tags", "campo"), p)
        if "es" not in w:
            pr.append(f"- {p}.es: нужно слово")
        elif pr.field(w, "es", f"{p}.es", cfg):
            try:
                textin.dup_key(w["es"])
            except textin.Invalid as e:
                pr.append(f"- {p}.{e.msg}")
        if isinstance(w.get("ru"), str):
            w["ru"] = [w["ru"]]
        if not (isinstance(w.get("ru"), list) and w["ru"]):
            pr.append(f"- {p}.ru: нужен непустой список переводов")
        else:
            for j in range(len(w["ru"])):
                pr.field(w["ru"], j, f"{p}.ru", cfg)
        if "ejemplo" in w and pr.field(w, "ejemplo", f"{p}.ejemplo", cfg) and not textin.con_forma(w["ejemplo"]):
            del w["ejemplo"]  # пример без формы в {} не нужен карточке, урок из-за него не отвергается
        if "tags" in w:
            if not isinstance(w["tags"], list):
                pr.append(f"- {p}.tags: нужен список строк")
            else:
                for j in range(len(w["tags"])):
                    pr.field(w["tags"], j, f"{p}.tags", cfg)
        pr.extend(lexico.problemas(w, p))
        if len(pr) == n:
            try:
                for m in vocab.find(d.vocab, w["es"], idx):
                    if not any(x["id"] == m["id"] for x in prueba["palabras"]):
                        prueba["palabras"].append(copy.deepcopy(m))
                vocab.add_or_merge(prueba, w, "", "", None)
            except textin.Invalid as e:
                pr.append(f"- {p}.es: {e.msg}")

    for i, e in enumerate(payload.get("errores", [])):
        p = f"errores[{i}]"
        if not isinstance(e, dict):
            pr.append(f"- {p}: нужен объект ошибки")
            continue
        pr.keys(e, ("sub", "tema"), p)
        if e.get("sub") not in errores.SUBTIPOS:
            pr.append(f"- {p}.sub: подтипы {', '.join(errores.SUBTIPOS)}")
        if e.get("tema") is not None and not _tema_ok(d, cur, e["tema"], nuevos):
            pr.append(_no_tema(f"{p}.tema", e["tema"]))

    for i, tid in enumerate(payload.get("luego", [])):
        if not isinstance(tid, str) or curriculum.resolve(cur, tid) is None:
            pr.append(f"- luego[{i}]: в «на потом» - только темы справочника, найди id через tutor tema buscar")
    for i, tid in enumerate(payload.get("explicado", [])):
        if not isinstance(tid, str) or curriculum.resolve(cur, tid) is None:
            pr.append(f"- explicado[{i}]: только темы справочника, найди id через tutor tema buscar")
    return list(pr)


def apply(d, payload: dict, cid: str, ctx) -> dict:
    t, day = dias.now_iso(ctx), dias.today(ctx)
    cur = curriculum.load(ctx.curriculum_path)
    state = d.state
    if "unidad" in payload:
        state["perfil"]["unidad"] = payload["unidad"]
    tids = []
    for x in payload.get("temas", []):
        tid = curriculum.canonical(cur, x["id"]) if "id" in x else temas.ensure_personal(state, x["es"], x.get("ru"), x["nivel"], t)
        temas.on_clase(state, tid)
        if tid not in tids:
            tids.append(tid)
    before = d.vocab["next_id"]
    hoy = sum(bool(p.get("t")) and not p.get("forma") and dias.local_day(dias.parse_iso(p["t"]), ctx.tz, ctx.cfg.DAY_START_H) == day
              for p in d.vocab["palabras"])
    fuente = f"{'foto' if payload.get('foto') else 'clase'} {day.isoformat()}"
    idx = vocab.indice(d.vocab)
    for w in payload.get("palabras", []):
        vocab.add_or_merge(d.vocab, w, t, fuente, cid, idx)
    nuevas = d.vocab["next_id"] - before
    formas_nuevas = sum(vocab.add_forma(d.vocab, w, t, fuente, cid)[1] for w in payload.get("formas", []))
    errs = [dict(e, tema=curriculum.canonical(cur, e["tema"])) if e.get("tema") else e for e in payload.get("errores", [])]
    if not any(e.get("clase_id") == cid for e in d.errores):
        errores.add(d, [(e["sub"], e.get("tema")) for e in errs], t, cid)
    # пометка только у новой темы: начатой или повторно объясненной она ничего не добавляет
    explicado = [x for x in dict.fromkeys(curriculum.canonical(cur, x) for x in payload.get("explicado", []))
                 if x not in tids and state["temas"].get(x, {}).get("estado", "nuevo") == "nuevo"]
    for tid in explicado:
        temas.on_clase(state, tid, "explicado")
    luego = [x for x in dict.fromkeys(curriculum.canonical(cur, x) for x in payload.get("luego", [])) if x not in tids + explicado]
    for tid in luego:
        temas.luego_add(state, tid, t)
    state["clases"].append({"id": cid, "t": t, "temas": tids})
    path = ctx.root / "clases" / f"{day.isoformat()}.md"
    try:
        old = path.read_text(encoding="utf-8") if path.exists() else ""
    except UnicodeDecodeError:
        raise TutorError(REFUSED, f"файл clases/{path.name} не читается: переименуй его и повтори запись урока") from None
    if f"<!-- clase_id: {cid} -->" not in old:
        d.extra[path] = old + block_md(dict(payload, errores=errs, luego=luego, explicado=explicado), cid, t, tids, state)
    return {"temas": len(tids), "palabras": len(payload.get("palabras", [])),
            "nuevas": nuevas, "hoy": hoy + nuevas,
            "formas": len(payload.get("formas", [])), "formas_nuevas": formas_nuevas,
            "errores": len(errs), "luego": len(luego), "explicado": len(explicado)}


def block_md(payload: dict, cid: str, t: str, tids, state) -> str:
    lines = [f"<!-- clase_id: {cid} -->", f"<!-- t: {t} -->"]
    if payload.get("unidad"):
        lines.append(f"Юнит: {payload['unidad']}")
    if payload.get("resumen_md"):
        lines.append(payload["resumen_md"])
    if tids:
        pers = state.get("personales", {})
        lines.append("Темы: " + ", ".join(pers[x]["es"] if x in pers else x for x in tids))
    if payload.get("palabras"):
        lines.append("Слова: " + "; ".join(f"{w['es']} - {', '.join(w['ru'])}" for w in payload["palabras"]))
    if payload.get("formas"):
        lines.append("Формы: " + "; ".join(f"{w['forma']} - {vocab.etiqueta(w)}" for w in payload["formas"]))
    if payload.get("errores"):
        lines.append("Ошибки: " + ", ".join(e["sub"] + (f" ({e['tema']})" if e.get("tema") else "")
                                            for e in payload["errores"]))
    if payload.get("luego"):
        lines.append("На потом: " + ", ".join(payload["luego"]))
    if payload.get("explicado"):
        lines.append("Объяснено: " + ", ".join(payload["explicado"]))
    return "\n".join(lines) + "\n\n"


def _resumen(n: dict) -> str:
    parts = []
    if n["temas"]:
        parts.append(f"темы {n['temas']}")
    if n["palabras"]:
        parts.append(f"слова {n['palabras']} (новых {n['nuevas']})")
    if n.get("formas"):
        parts.append(f"формы {n['formas']} (новых {n['formas_nuevas']})")
    if n["errores"]:
        parts.append(f"ошибки {n['errores']}")
    if n["luego"]:
        parts.append(f"на потом {n['luego']}")
    if n["explicado"]:
        parts.append(f"объяснено {n['explicado']}")
    return "урок записан" + (": " + ", ".join(parts) if parts else "")


def cmd_clase(ctx, args, _stdin):
    raw = args.json or ""
    if not raw.strip():
        raise TutorError(BAD_CALL, "нужен JSON урока. Форма: " + FORMA)
    if len(raw) > ctx.cfg.CLASE_MAX:
        raise TutorError(BAD_CALL, f"урок длиннее {ctx.cfg.CLASE_MAX} символов: раздели его на два вызова clase")
    payload = parse(raw)
    hoy = dias.today(ctx)
    cid = clase_id(payload, hoy)
    ayer, ahora = clase_id(payload, hoy - timedelta(days=1)), ctx.clock()
    cur = curriculum.load(ctx.curriculum_path)
    d = store.load(ctx)
    # тот же урок, повторенный через границу дня (03:59 и 04:01), - повтор, а не новый урок
    if any(c["id"] == cid or (c["id"] == ayer and ahora - dias.parse_iso(c["t"]) < timedelta(minutes=ctx.cfg.REPETIDO_MIN))
           for c in d.state["clases"]):
        print("уже записано", file=ctx.out)
        return 0
    sin_hueco = [w["es"] for w in payload.get("palabras") or [] if isinstance(w, dict) and isinstance(w.get("es"), str)
                 and isinstance(w.get("ejemplo"), str) and w["ejemplo"].strip() and not textin.con_forma(w["ejemplo"])]
    problems = validate(payload, d, cur, ctx.cfg)
    if problems:
        print("\n".join([*problems, "пример: " + EJEMPLO]), file=ctx.out)
        raise TutorError(BAD_CALL, "урок не записан")

    def mutate(d):
        temas.canon(d.state, cur, ctx.cfg, ctx.tz)
        if any(c["id"] == cid for c in d.state["clases"]):
            return {"ya": True}
        if validate(payload, d, cur, ctx.cfg):
            raise TutorError(BAD_CALL, "данные изменились во время записи, повтори вызов")
        return apply(d, payload, cid, ctx)

    n, marks = store.write_cycle(ctx, mutate)
    if n.get("ya"):
        print("уже записано", file=ctx.out)
        return 0
    nota = ["пример без формы в {} не сохранен: " + ", ".join(sin_hueco)] if sin_hueco else []
    lim = ctx.cfg.PALABRAS_DIA_AVISO
    if n["hoy"] - n["nuevas"] <= lim < n["hoy"]:   # один раз за день: на пересечении порога, а не на каждом слове после
        como = (f"учи их в Anki по частям, не больше {lim} в день" if store.is_anki(d.state["perfil"])
                else f"в повтор они придут по {ctx.cfg.NEW_PER_DAY} в день")
        nota.append(f"новых слов за сегодня: {n['hoy']} - это много: за день мозг обычно не успевает "
                    f"столько обработать и закрепить в памяти; {como}")
    print("\n".join([_resumen(n), *nota, *marks, *anki.send_pending(ctx, siempre=bool(n["palabras"] or n["formas"]))]), file=ctx.out)  # Anki - вне замка; слитое слово догоняет заметку
    return 0


def _setup(sub):
    p = sub.add_parser("clase", usage=FORMA)  # одна форма: heredoc и stdin всегда спрашивают разрешение
    p.add_argument("--json", default=None)
    p.set_defaults(_func=cmd_clase)


cli.register("clase", _setup)
