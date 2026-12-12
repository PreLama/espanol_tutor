"""Сводка состояния для скиллов и проверка окружения; estado (дизайн 5.5)."""
import json
import subprocess
from datetime import timedelta

from tutorlib import anki, cli, curriculum, dias, errores, lexico, novedades, perfil, store, temas, vocab
from tutorlib.errors import TutorError

PERFIL_KEYS = ("nombre", "genero", "trato", "nivel", "espanol", "vocab_modo", "objetivos", "trabajo")
CLT = "нет служебных инструментов macOS: запусти «Обновить репетитора» в папке Espanol"
COPIAS = ("в папке репетитора есть копии от синхронизации ({}): папку нельзя держать в iCloud или Dropbox, "
          "покажи это тому, кто ставил репетитора")


def _v(x) -> str:
    if isinstance(x, list):
        return ", ".join(map(str, x)) or "-"
    return "-" if x in (None, "") else str(x)


def _cerrada(state, tid) -> bool:
    """dominado с верным последним блоком: --error пишется и при ok, такая тема в ошибки не идет."""
    e = state["temas"].get(tid, {})
    return e.get("estado") == "dominado" and (e.get("res") or [{}])[-1].get("r") == "ok"


def _ultima_actividad(state) -> dict[str, str]:
    last = {}
    for tid, e in state["temas"].items():
        for r in e.get("res", []):
            last[tid] = max(last.get(tid, ""), r["t"])
    for c in state["clases"]:
        for tid in c.get("temas", []):
            last[tid] = max(last.get(tid, ""), c["t"])
    return last


def _antiguas(ctx, state, today) -> list[str]:
    last = _ultima_actividad(state)
    limite = today - timedelta(days=ctx.cfg.OLD_TOPIC_DAYS)
    old = [(t, tid) for tid, t in last.items()
           if t and dias.local_day(dias.parse_iso(t), ctx.tz, ctx.cfg.DAY_START_H) < limite]
    return [tid for _, tid in sorted(old)]


def _inferido_alto(state, cur) -> list[str]:
    ids = [tid for tid, e in state["temas"].items() if tid in cur and e.get("estado") == "visto"
           and e.get("bases") == ["inferido"] and not e.get("res")]
    if not ids:
        return []
    top = max(temas.LEVELS.index(cur[t].nivel) for t in ids)
    return [t for t in cur if t in ids and temas.LEVELS.index(cur[t].nivel) == top]


def _base(ctx, d, cur) -> list[tuple[str, str]]:
    """Профиль, уровень и счет тем: общие строки plain и compacto."""
    s, p = d.state, d.state["perfil"]
    rows = [(k, _v(p.get(k))) for k in PERFIL_KEYS]
    rows.append(("onboarding", perfil.onboarding(s)))
    if p.get("nivel"):
        info = temas.nivel_info(s, cur, ctx.cfg)
        rows += [("nivel_texto", temas.nivel_texto(info)), ("nivel_subir", "si" if info["sobre_umbral"] else "no")]
    else:
        rows += [("nivel_texto", temas.nivel_texto({"nivel": None})), ("nivel_subir", "no")]
    est_d = temas.estados(s, cur)
    est = list(est_d.values())
    # visto только по анкете - не «было на уроке»: считается отдельно
    inf = sum(est_d.get(t) == "visto" and e.get("bases") == ["inferido"] for t, e in s["temas"].items())
    rows.append(("temas", ", ".join(f"{x} {est.count(x) - (inf if x == 'visto' else 0)}" for x in temas.ESTADOS)
                 + (f", по уровню {inf}" if inf else "")))
    return rows


def plain(ctx, d) -> str:
    cur = curriculum.load(ctx.curriculum_path)
    s, p = d.state, d.state["perfil"]
    today = dias.today(ctx)
    rows = _base(ctx, d, cur)
    ob = perfil.onboarding(s)
    est = temas.estados(s, cur)
    tiempos = [t.id for lv in temas.LEVELS for t in cur.values()
               if t.nivel == lv and t.tipo == "tiempo" and not t.deprecated]
    rows.append(("tiempos", _v([f"{t}={est[t]}" for t in tiempos])))
    rows.append(("palabras", str(len(d.vocab["palabras"]))))
    if p.get("vocab_modo") == "anki":
        rows.append(("repasar", "anki"))
    else:
        rows.append(("repasar", str(min(vocab.count_due(d, ctx), ctx.cfg.OPENING_CAP))))
    rows.append(("dificiles", _v([w["es"] for w in lexico.dificiles(d)][:10])))
    rows.append(("sin_marcar", str(sum(lexico.sin_marcar(w) for w in d.vocab["palabras"]))))
    ultima = next((c["temas"] for c in reversed(s["clases"]) if c.get("temas")), [])
    rows.append(("ultima_clase", _v([f"{t}={est.get(t, 'nuevo')}" for t in ultima])))
    desde = today - timedelta(days=ctx.cfg.ERRORS_DAYS)
    for k, c in (("errores", errores.por_tema(d, desde, ctx.tz, ctx.cfg.DAY_START_H, cur)),
                 ("errores_sub", errores.por_subtipo(d, desde, ctx.tz, ctx.cfg.DAY_START_H))):   # и ошибки без темы
        if k == "errores":
            c = {t: n for t, n in c.items() if not _cerrada(s, t)}
        rows.append((k, _v([f"{t} {n}" for t, n in sorted(c.items(), key=lambda x: (-x[1], x[0]))])))
    # начатые темы без слота: без них тема после двух блоков ждала бы OLD_TOPIC_DAYS и не доходила до dominado
    last = _ultima_actividad(s)
    pend = sorted((last.get(tid, ""), tid) for tid, e in s["temas"].items() if tid not in ultima
                  and (est.get(tid) == "practicando" or (est.get(tid) == "visto" and ("clase" in e.get("bases", []) or temas.practicada(e)))))
    rows.append(("en_practica", _v([tid for _, tid in pend][:5])))
    rows.append(("antiguas", _v(_antiguas(ctx, s, today))))
    rows.append(("inferido_alto", _v(_inferido_alto(s, cur))))
    rows.append(("luego_listos", _v(temas.luego_listos(s, cur, p["nivel"]) if p.get("nivel") else [])))
    if ob != "listo":
        rows.append(("anketa_faltan", _v(perfil.anketa_faltan(s))))
        rows.append(("placement", _v([f"{t} {lv} {'ok' if ok else 'fallo'}" for t, lv, ok in perfil.placement(s, cur)])))
    rows += [("aviso", a) for a in [*checks(ctx), anki.linea_pendientes(d)] if a]
    return "\n".join(f"{k}: {v}" for k, v in rows)


def checks(ctx) -> list[str]:
    out = []
    try:
        if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode != 0:
            out.append(CLT)
    except OSError:
        out.append(CLT)
    copias = sorted(f.name for f in ctx.tdir.iterdir() if f.name.startswith(("state ", "vocab ", "errores ")))
    if copias:
        out.append(COPIAS.format(copias[0]))
    return out


def diag(ctx) -> str:
    parts = ctx.plugin.parts
    cached = any(parts[i:i + 2] == ("plugins", "cache") for i in range(len(parts)))
    out = [f"plugin: {ctx.plugin.name if cached else 'dev'}"]
    try:
        v = json.loads((ctx.tdir / "state.json").read_text(encoding="utf-8")).get("schema_version", "-")
    except FileNotFoundError:
        v = "нет"
    except (OSError, ValueError, AttributeError):
        v = "не читается"
    out.append(f"schema_version: {v}")
    log = ctx.tdir / "log.txt"
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-ctx.cfg.LOG_TAIL:] if log.exists() else []
    out += ["log.txt:", *tail] if tail else ["log.txt: пусто"]
    return "\n".join(out)


def _palabra(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "слово"
    return "слова" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "слов"


def _tema_errores(ctx, d, cur) -> str | None:
    """Тема с наибольшим числом ошибок в последний день с ошибками за окно ERRORS_DAYS."""
    desde = dias.today(ctx) - timedelta(days=ctx.cfg.ERRORS_DAYS)
    nivel = d.state["perfil"].get("nivel")
    tope = temas.LEVELS.index(nivel) if nivel in temas.LEVELS else len(temas.LEVELS)

    def sobre_nivel(raw):   # ошибки лесенки на темах выше уровня ученику не предлагаются
        tid = curriculum.resolve(cur, raw) or raw
        nv = cur[tid].nivel if tid in cur else d.state["personales"].get(tid, {}).get("nivel")
        return nv in temas.LEVELS and temas.LEVELS.index(nv) > tope

    by_day = {}
    for e in d.errores:
        if not e.get("tema") or sobre_nivel(e["tema"]) or _cerrada(d.state, curriculum.resolve(cur, e["tema"]) or e["tema"]):
            continue
        day = dias.local_day(dias.parse_iso(e["t"]), ctx.tz, ctx.cfg.DAY_START_H)
        if day >= desde:
            by_day.setdefault(day, []).append(e)
    if not by_day:
        return None
    count, last = {}, {}
    for e in by_day[max(by_day)]:
        tid = curriculum.resolve(cur, e["tema"]) or e["tema"]
        count[tid] = count.get(tid, 0) + 1
        last[tid] = max(last.get(tid, ""), e["t"])
    tid = max(count, key=lambda x: (count[x], last[x]))
    if tid in cur:
        return cur[tid].es
    es = d.state["personales"].get(tid, {}).get("es")
    return es and es.replace("«", "").replace("»", "")  # имя личной темы не закрывает кавычки приказа «скажи дословно»


def apertura(ctx, d, anki_n, problema: str | None = None) -> str | None:
    cur = curriculum.load(ctx.curriculum_path)
    s = d.state
    modo_anki = s["perfil"].get("vocab_modo") == "anki"
    cap = ctx.cfg.OPENING_CAP
    objs = []
    k = min(anki_n or 0, cap) if modo_anki else min(vocab.count_due(d, ctx), cap)
    if k > 0:
        objs.append(f"{k} {_palabra(k)}" + (" в Anki" if modo_anki else ""))
    tema = _tema_errores(ctx, d, cur)
    if tema:
        objs.append(f"{tema} из прошлого раза")
    items = ["можно повторить " + " и ".join(objs)] if objs else []
    listos = temas.luego_listos(s, cur, s["perfil"].get("nivel"))
    if listos and listos[0] in cur:
        items.append(f"уже по силам {cur[listos[0]].es} из «на потом»")
    if perfil.onboarding(s) == "parcial":
        items.append("можно продолжить знакомство")
    prob = problema or next(iter(checks(ctx)), None) or (anki.linea_pendientes(d) if modo_anki and anki_n is None else None)
    if prob:
        items.append(prob.rstrip("."))
    if not items:
        return None
    text = "; ".join(items)
    return text[0].upper() + text[1:] + "."


def compacto(ctx, d) -> str:
    cur = curriculum.load(ctx.curriculum_path)
    s = d.state
    out = ["Состояние ученика:", *(f"{k}: {v}" for k, v in _base(ctx, d, cur) if v != "-")]
    n = len(d.vocab["palabras"])
    out.append(f"Слова: {n}" + (", расписание ведет Anki" if s["perfil"].get("vocab_modo") == "anki" else ""))
    sm = sum(lexico.sin_marcar(w) for w in d.vocab["palabras"])
    if sm:
        out.append(f"Слов без темы: {sm}")
    ob = perfil.onboarding(s)
    if ob == "pendiente":
        out.append("Знакомство не начато: на первую же реплику ученика, какой бы она ни была, запусти скилл empezar")
    elif ob == "parcial":
        parts = ["Знакомство не закончено"]
        faltan = perfil.anketa_faltan(s)
        if faltan:
            parts.append("не заполнено: " + ", ".join(faltan))
        pl = perfil.placement(s, cur)[-10:]
        if pl:
            parts.append("лесенка: " + ", ".join(f"{t} {lv} {'верно' if ok else 'неверно'}" for t, lv, ok in pl))
        out.append("; ".join(parts))
    out += checks(ctx)
    return "\n".join(out)


def hook(ctx, stdin_text: str) -> str:
    try:
        source = json.loads(stdin_text).get("source")
    except (ValueError, AttributeError):
        source = None
    rules = (ctx.plugin / "rules" / "tutor.md").read_text(encoding="utf-8")
    abre = source in ctx.cfg.APERTURA_SOURCES
    try:
        d = store.load(ctx)
    except TutorError as e:
        estado_txt = f"{e.line} (код {e.code})"
        linea = estado_txt if abre else None
    else:
        estado_txt, linea = compacto(ctx, d), None
        if abre:
            anki_n, problema = None, None
            if d.state["perfil"].get("vocab_modo") == "anki":
                try:
                    anki_n = anki.poll_due(ctx, d, ctx.cfg.ANKI_HOOK_TIMEOUT_S)
                except anki.AnkiError as e:  # сюда доходит только чужой профиль
                    problema = anki.linea(e, "")
            linea = apertura(ctx, d, anki_n, problema)
            try:
                nueva = novedades.linea(ctx)
            except Exception:   # проверка обновления не должна ронять хук
                nueva = None
            if nueva:
                linea = nueva + "." + (" " + linea if linea else "")
    canal = ctx.cfg.APERTURA_CANAL
    # бюджет контекста: режется состояние, правила и строка открытия остаются целыми
    contexto = rules + "\n\n" + estado_txt[:max(0, ctx.cfg.CONTEXT_MAX - len(rules) - len(linea or "") - 100)]
    if linea and canal in ("ambos", "contexto"):
        contexto += "\n\nПервой фразой первого ответа скажи дословно: «" + linea + "»"
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": contexto}}
    if linea and canal in ("ambos", "system"):
        out["systemMessage"] = linea
    return json.dumps(out, ensure_ascii=False)


def cmd_estado(ctx, args, stdin):
    if args.hook:
        print(hook(ctx, stdin or ""), file=ctx.out)
    else:
        print(diag(ctx) if args.diag else plain(ctx, store.load(ctx)), file=ctx.out)
    return 0


def _setup(sub):
    p = sub.add_parser("estado")
    p.add_argument("--diag", action="store_true")
    p.add_argument("--hook", action="store_true")
    p.set_defaults(_func=cmd_estado, _stdin=lambda a: a.hook)


cli.register("estado", _setup)
