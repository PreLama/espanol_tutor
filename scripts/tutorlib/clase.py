"""Запись урока: проверка «все или ничего», применение и блок clases/<день>.md (дизайн 5.5)."""
import copy
import hashlib
import json
from datetime import date, timedelta

from tutorlib import anki, cli, curriculum, dias, errores, lexico, store, temas, textin, vocab
from tutorlib.errors import BAD_CALL, REFUSED, TutorError

EJEMPLO = ('{"unidad": "5", "palabras": [{"es": "el billete", "ru": ["билет"], '
           '"ejemplo": "Compré el ___ en la estación."}], "errores": [{"sub": "concordancia"}]}')
FORMA = "tutor clase --json '{...}' (апостроф внутри JSON - только ’, прямой рвет аргумент)"
REPETIDO_MIN = 10
TOP = ("resumen_md", "unidad", "temas", "palabras", "errores", "luego", "foto")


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


def _tema_ok(d, cur, tid) -> bool:
    return isinstance(tid, str) and (curriculum.resolve(cur, tid) is not None or tid in d.state["personales"])


def _no_tema(path, tid) -> str:
    return f"- {path}: нет темы {tid}, найди id через tutor tema buscar"


def validate(payload: dict, d, cur, cfg) -> list[str]:
    pr = _Problems()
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
    for k in ("temas", "palabras", "errores", "luego"):
        if k in payload and not isinstance(payload[k], list):
            pr.append(f"- {k}: нужен список")
            payload[k] = []
    if not (payload.get("temas") or payload.get("palabras") or "unidad" in payload):
        pr.append("- temas, palabras или unidad: нужен хотя бы один")

    for i, t in enumerate(payload.get("temas", [])):
        p = f"temas[{i}]"
        if isinstance(t, str):
            t = payload["temas"][i] = {"id": t}
        if not isinstance(t, dict):
            pr.append(f"- {p}: нужен id темы или объект")
            continue
        if "id" in t:
            pr.keys(t, ("id",), p)
            if not _tema_ok(d, cur, t["id"]):
                pr.append(_no_tema(f"{p}.id", t["id"]))
            continue
        pr.keys(t, ("es", "nivel", "ru"), p)
        if "es" not in t:
            pr.append(f"- {p}.es: нужен id или es с nivel")
        elif pr.field(t, "es", f"{p}.es", cfg):
            try:
                textin.slug(t["es"])
            except textin.Invalid as e:
                pr.append(f"- {p}.{e.msg}")
        if t.get("nivel") not in temas.LEVELS:
            pr.append(f"- {p}.nivel: допустимо {', '.join(temas.LEVELS)}")
        if t.get("ru") is not None:
            pr.field(t, "ru", f"{p}.ru", cfg)

    prueba = copy.deepcopy(d.vocab)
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
        if "ejemplo" in w and pr.field(w, "ejemplo", f"{p}.ejemplo", cfg) and "___" not in w["ejemplo"]:
            del w["ejemplo"]  # пример без пропуска не нужен карточке, урок из-за него не отвергается
        if "tags" in w:
            if not isinstance(w["tags"], list):
                pr.append(f"- {p}.tags: нужен список строк")
            else:
                for j in range(len(w["tags"])):
                    pr.field(w["tags"], j, f"{p}.tags", cfg)
        pr.extend(lexico.problemas(w, p))
        if len(pr) == n:
            try:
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
        if e.get("tema") is not None and not _tema_ok(d, cur, e["tema"]):
            pr.append(_no_tema(f"{p}.tema", e["tema"]))

    for i, tid in enumerate(payload.get("luego", [])):
        if not isinstance(tid, str) or curriculum.resolve(cur, tid) is None:
            pr.append(f"- luego[{i}]: в «на потом» - только темы справочника, найди id через tutor tema buscar")
    return list(pr)


def _rid(cur, tid):
    return curriculum.resolve(cur, tid) or tid  # личный id как есть


def apply(d, payload: dict, cid: str, ctx) -> dict:
    t, day = dias.utc_iso(ctx.clock()), dias.today(ctx)
    cur = curriculum.load(ctx.curriculum_path)
    state = d.state
    if "unidad" in payload:
        state["perfil"]["unidad"] = payload["unidad"]
    tids = []
    for x in payload.get("temas", []):
        tid = _rid(cur, x["id"]) if "id" in x else temas.ensure_personal(state, x["es"], x.get("ru"), x["nivel"], t)
        temas.on_clase(state, tid)
        if tid not in tids:
            tids.append(tid)
    before = d.vocab["next_id"]
    fuente = f"{'foto' if payload.get('foto') else 'clase'} {day.isoformat()}"
    for w in payload.get("palabras", []):
        vocab.add_or_merge(d.vocab, w, t, fuente, cid)
    errs = payload.get("errores", [])
    if not any(e.get("clase_id") == cid for e in d.errores):
        errores.add(d, [(e["sub"], _rid(cur, e["tema"]) if e.get("tema") else None) for e in errs], t, cid)
    luego = [x for x in dict.fromkeys(_rid(cur, x) for x in payload.get("luego", [])) if x not in tids]
    for tid in luego:
        temas.luego_add(state, tid, t)
    state["clases"].append({"id": cid, "t": t, "temas": tids})
    path = ctx.root / "clases" / f"{day.isoformat()}.md"
    try:
        old = path.read_text(encoding="utf-8") if path.exists() else ""
    except UnicodeDecodeError:
        raise TutorError(REFUSED, f"файл clases/{path.name} не читается: переименуй его и повтори запись урока") from None
    if f"<!-- clase_id: {cid} -->" not in old:
        d.extra[path] = old + block_md(payload, cid, t, tids, state)
    return {"temas": len(tids), "palabras": len(payload.get("palabras", [])),
            "nuevas": d.vocab["next_id"] - before, "errores": len(errs), "luego": len(luego)}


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
    if payload.get("errores"):
        lines.append("Ошибки: " + ", ".join(e["sub"] + (f" ({e['tema']})" if e.get("tema") else "")
                                            for e in payload["errores"]))
    if payload.get("luego"):
        lines.append("На потом: " + ", ".join(payload["luego"]))
    return "\n".join(lines) + "\n\n"


def _resumen(n: dict) -> str:
    parts = []
    if n["temas"]:
        parts.append(f"темы {n['temas']}")
    if n["palabras"]:
        parts.append(f"слова {n['palabras']} (новых {n['nuevas']})")
    if n["errores"]:
        parts.append(f"ошибки {n['errores']}")
    if n["luego"]:
        parts.append(f"на потом {n['luego']}")
    return "урок записан" + (": " + ", ".join(parts) if parts else "")


def cmd_clase(ctx, args, stdin):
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
    if any(c["id"] == cid or (c["id"] == ayer and ahora - dias.parse_iso(c["t"]) < timedelta(minutes=REPETIDO_MIN))
           for c in d.state["clases"]):
        print("уже записано", file=ctx.out)
        return 0
    sin_hueco = [w["es"] for w in payload.get("palabras") or [] if isinstance(w, dict) and isinstance(w.get("es"), str)
                 and isinstance(w.get("ejemplo"), str) and w["ejemplo"].strip() and "___" not in w["ejemplo"]]
    problems = validate(payload, d, cur, ctx.cfg)
    if problems:
        print("\n".join([*problems, "пример: " + EJEMPLO]), file=ctx.out)
        raise TutorError(BAD_CALL, "урок не записан")

    def mutate(d):
        temas.canon(d.state, cur)
        if any(c["id"] == cid for c in d.state["clases"]):
            return {"ya": True}
        if validate(payload, d, cur, ctx.cfg):
            raise TutorError(BAD_CALL, "данные изменились во время записи, повтори вызов")
        return apply(d, payload, cid, ctx)

    n, marks = store.write_cycle(ctx, mutate)
    if n.get("ya"):
        print("уже записано", file=ctx.out)
        return 0
    nota = ["пример без ___ не сохранен: " + ", ".join(sin_hueco)] if sin_hueco else []
    print("\n".join([_resumen(n), *nota, *marks, *anki.send_pending(ctx, siempre=bool(n["palabras"]))]), file=ctx.out)  # Anki - вне замка; слитое слово догоняет заметку
    return 0


def _setup(sub):
    p = sub.add_parser("clase", usage=FORMA)  # одна форма: heredoc и stdin всегда спрашивают разрешение
    p.add_argument("--json", default=None)
    p.set_defaults(_func=cmd_clase)


cli.register("clase", _setup)
