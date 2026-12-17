"""Сводка состояния для скиллов и проверка окружения; estado (дизайн 5.5)."""
import contextlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from tutorlib import anki, cli, curriculum, dias, errores, lanzador, lexico, libros, novedades, perfil, store, temas, vocab
from tutorlib.codigos import INTERNAL, TutorError, log_failure, log_path

PERFIL_KEYS = ("nombre", "genero", "trato", "nivel", "espanol", "vocab_modo", "objetivos", "trabajo")
CLT = "нет служебных инструментов macOS: запусти «Обновить репетитора» в папке занятий"
CANALES = ("ambos", "contexto", "system")   # куда попадает строка открытия
ORDEN = "\n\nПервой фразой первого ответа скажи дословно: «{}»"   # обновление и сбой
# предложение - только к месту: сказанное поверх чужого вопроса, оно звучит скриптом
ORDEN_OFERTA = ("\n\nСтрока открытия: «{}» Предложи ее своими словами, только если ученик просто поздоровался "
                "или спросил, чем заняться; пришел с другим - отвечай, о ней молчи.")
SIN_FECHA = datetime.min.replace(tzinfo=timezone.utc)
COPIAS = ("в папке репетитора есть копии от синхронизации ({}): папку нельзя держать в iCloud, OneDrive или Dropbox, "
          "покажи это тому, кто ставил репетитора")


def _v(x) -> str:
    if isinstance(x, list):
        return ", ".join(map(str, x)) or "-"
    return "-" if x in (None, "") else str(x)


def _cerrada(state, tid) -> bool:
    """dominado с верным последним блоком: --error пишется и при ok, такая тема в ошибки не идет."""
    e = state["temas"].get(tid, {})
    return e.get("estado") == "dominado" and (e.get("res") or [{}])[-1].get("r") == "ok"


def _ultima_actividad(state) -> dict[str, datetime]:
    """Последняя запись по теме; запись без читаемой даты пропускается."""
    z, last = {}, {}   # utc_iso ("...Z", 20 знаков) сравнивается строкой: дат десятки тысяч; прочее (ручные правки) разбирается

    otras = []
    for tid, e in state["temas"].items():
        for r in e.get("res", []):
            t = r.get("t")
            if isinstance(t, str) and len(t) == 20 and t[-1] == "Z":
                if t > z.get(tid, ""):
                    z[tid] = t
            else:
                otras.append((tid, t))
    for c in state["clases"]:
        t = c.get("t")
        for tid in c.get("temas", []):
            if isinstance(t, str) and len(t) == 20 and t[-1] == "Z":
                if t > z.get(tid, ""):
                    z[tid] = t
            else:
                otras.append((tid, t))
    for tid, t in otras:
        with contextlib.suppress(TypeError, ValueError):
            last[tid] = max(last.get(tid, SIN_FECHA), dias.parse_iso(t))
    for tid, t in z.items():
        with contextlib.suppress(ValueError):
            last[tid] = max(last.get(tid, SIN_FECHA), dias.parse_iso(t))
    return last


def _antiguas(ctx, last, today) -> list[str]:
    limite = today - timedelta(days=ctx.cfg.OLD_TOPIC_DAYS)
    old = [(t, tid) for tid, t in last.items() if dias.local_day(t, ctx.tz, ctx.cfg.DAY_START_H) < limite]
    return [tid for _, tid in sorted(old)]


def _inferido_alto(state, cur) -> list[str]:
    ids = {tid for tid, e in state["temas"].items() if tid in cur and e.get("estado") == "visto"
           and e.get("bases") == ["inferido"] and not e.get("res")}
    if not ids:
        return []
    top = max(temas.LEVELS.index(cur[t].nivel) for t in ids)
    return [t for t in cur if t in ids and temas.LEVELS.index(cur[t].nivel) == top]


def _base(ctx, d, cur, ob, est_d) -> list[tuple[str, str]]:
    """Профиль, уровень и счет тем: общие строки plain и compacto (ob и est_d считает вызывающий, один раз)."""
    s, p = d.state, d.state["perfil"]
    rows = [(k, _v(p.get(k))) for k in PERFIL_KEYS]
    rows.append(("onboarding", ob))
    rows.append(("lesenka_repetir", "si" if perfil.repetir_posible(s, cur) else "-"))
    if p.get("nivel"):
        info = temas.nivel_info(s, cur, ctx.cfg, ctx.clock(), ctx.tz)
        rows += [("nivel_texto", temas.nivel_texto(info)), ("nivel_subir", "si" if info["sobre_umbral"] else "no")]
        if info["dias_min"]:
            rows += [("nivel_dias", f"{info['dias']} из {info['dias_min']}"), ("nivel_prueba", temas.prueba_texto(info))]
    else:
        rows += [("nivel_texto", temas.nivel_texto({"nivel": None})), ("nivel_subir", "no")]
    est = list(est_d.values())
    # visto только по анкете - не «было на уроке»: считается отдельно
    inf = sum(est_d.get(t) == "visto" and e.get("bases") == ["inferido"] for t, e in s["temas"].items())
    rows.append(("temas", ", ".join(f"{x} {est.count(x) - (inf if x == 'visto' else 0)}" for x in temas.ESTADOS)
                 + (f", по уровню {inf}" if inf else "")))
    return rows


def plain(ctx, d, avisos=None) -> str:
    cur = curriculum.load(ctx.curriculum_path)
    s, p = d.state, d.state["perfil"]
    today = dias.today(ctx)
    ob = perfil.onboarding(s)
    est = temas.estados(s, cur)
    rows = _base(ctx, d, cur, ob, est)
    tiempos = [t.id for lv in temas.LEVELS for t in curriculum.vivos(cur, lv, "tiempo")]
    rows.append(("tiempos", _v([f"{t}={est[t]}" for t in tiempos])))
    rows.append(("curso", _v(libros.linea_curso(ctx, p))))
    rows.append(("palabras", str(len(d.vocab["palabras"]))))
    if store.is_anki(p):
        rows.append(("repasar", "anki"))
    else:
        rows.append(("repasar", str(min(vocab.count_due(d, ctx), ctx.cfg.OPENING_CAP))))
    rows.append(("dificiles", _v([f"{w['es']} ({w['ru'][0]})" if w.get("forma") else w["es"] for w in lexico.dificiles(d, ctx.cfg.LAPSOS_DIFICIL)][:10])))
    rows.append(("sin_marcar", str(sum(lexico.sin_marcar(w) for w in d.vocab["palabras"]))))
    ultima = next((c["temas"] for c in reversed(s["clases"]) if c.get("temas")), [])
    rows.append(("ultima_clase", _v([f"{t}={est.get(t, 'nuevo')}" for t in ultima])))
    desde = today - timedelta(days=ctx.cfg.ERRORS_DAYS)
    def _top(c):
        return _v([f"{t} {n}" for t, n in sorted(c.items(), key=lambda x: (-x[1], x[0]))])
    por_tema = {t: n for t, n in errores.por_tema(d, desde, ctx.tz, ctx.cfg.DAY_START_H, cur).items() if not _cerrada(s, t)}
    rows.append(("errores", _top(por_tema)))
    rows.append(("errores_sub", _top(errores.por_subtipo(d, desde, ctx.tz, ctx.cfg.DAY_START_H))))   # и ошибки без темы
    # начатые темы без слота: без них тема после двух блоков ждала бы OLD_TOPIC_DAYS и не доходила до dominado
    last = _ultima_actividad(s)
    pend = sorted((last.get(tid, SIN_FECHA), tid) for tid, e in s["temas"].items() if tid not in ultima
                  and (est.get(tid) == "practicando" or (est.get(tid) == "visto" and ("clase" in e.get("bases", []) or temas.practicada(e)))))
    rows.append(("en_practica", _v([tid for _, tid in pend][:5])))
    rows.append(("antiguas", _v(_antiguas(ctx, last, today))))
    rows.append(("inferido_alto", _v(_inferido_alto(s, cur))))
    rows.append(("luego_listos", _v(temas.luego_listos(s, cur, p["nivel"]) if p.get("nivel") else [])))
    if ob != "listo":
        rows.append(("anketa_faltan", _v(perfil.anketa_faltan(s))))
        rows.append(("placement", _v([f"{t} {lv} {'ok' if ok else 'fallo'}" for t, lv, ok in perfil.placement(s, cur)])))
        rows.append(("lesenka", perfil.lesenka_texto(perfil.lesenka(s, cur))))
    rows += [("aviso", a) for a in [*(checks(ctx) if avisos is None else avisos), anki.linea_pendientes(d)] if a]
    return "\n".join(f"{k}: {v}" for k, v in rows)


def checks(ctx) -> list[str]:
    out = []
    try:   # хук ограничен по времени: зависший xcode-select не должен съесть его целиком
        # git нужен плагину Claude; в Codex обновление ставит кнопка без git
        if sys.platform == "darwin" and not novedades.en_codex(ctx) and subprocess.run(["xcode-select", "-p"], capture_output=True, timeout=2).returncode != 0:
            out.append(CLT)
    except (OSError, subprocess.TimeoutExpired):
        out.append(CLT)
    try:
        copias = sorted(f.name for f in ctx.tdir.iterdir() if f.name.startswith(("state ", "vocab ", "errores ", "state-", "vocab-", "errores-")))
    except OSError:
        copias = []
    if copias:
        out.append(COPIAS.format(copias[0]))
    return out


def _cola(path, n: int) -> list[str]:
    """Последние n строк файла: читается только хвост, файл может быть большим; нет файла или он нечитаем - пусто."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 64 * 1024))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[-n:] if size <= 64 * 1024 else lines[1:][-n:]   # первая строка хвоста может быть обрезана


def diag(ctx) -> str:
    out = [f"plugin: {ctx.plugin.name if novedades.en_cache(ctx) else 'dev'}"]
    try:
        v = json.loads(store._paths(ctx)[0].read_text(encoding="utf-8-sig")).get("schema_version", "-")
    except FileNotFoundError:
        v = "нет"
    except (OSError, ValueError, AttributeError):
        v = "не читается"
    out.append(f"schema_version: {v}")
    tail = _cola(log_path(ctx.root), ctx.cfg.LOG_TAIL)
    out += ["log.txt:", *tail] if tail else ["log.txt: пусто"]
    return "\n".join(out)


def _palabra(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "слово"
    return "слова" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "слов"


def _tarjeta(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "карточку"
    return "карточки" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "карточек"


def _tema_errores(ctx, d, cur) -> str | None:
    """Тема с наибольшим числом ошибок в последний день с ошибками за окно ERRORS_DAYS."""
    desde = dias.today(ctx) - timedelta(days=ctx.cfg.ERRORS_DAYS)
    nivel = d.state["perfil"].get("nivel")
    tope = temas.LEVELS.index(nivel) if nivel in temas.LEVELS else len(temas.LEVELS)

    def sobre_nivel(raw):   # ошибки лесенки на темах выше уровня ученику не предлагаются
        tid = curriculum.canonical(cur, raw)
        nv = cur[tid].nivel if tid in cur else d.state["personales"].get(tid, {}).get("nivel")
        return nv in temas.LEVELS and temas.LEVELS.index(nv) > tope

    by_day = {}
    for e in d.errores:
        if not e.get("tema") or sobre_nivel(e["tema"]) or _cerrada(d.state, curriculum.canonical(cur, e["tema"])):
            continue
        day = dias.local_day(dias.parse_iso(e["t"]), ctx.tz, ctx.cfg.DAY_START_H)
        if day >= desde:
            by_day.setdefault(day, []).append(e)
    if not by_day:
        return None
    count, last = {}, {}
    for e in by_day[max(by_day)]:
        tid = curriculum.canonical(cur, e["tema"])
        count[tid] = count.get(tid, 0) + 1
        last[tid] = max(last.get(tid, ""), e["t"])
    tid = max(count, key=lambda x: (count[x], last[x]))
    if tid in cur:
        return cur[tid].es
    es = d.state["personales"].get(tid, {}).get("es")
    return es and es.replace("«", "").replace("»", "")  # имя личной темы не закрывает кавычки приказа «скажи дословно»


def _frase(items) -> str | None:
    text = "; ".join(x.rstrip(".") for x in items)
    return text[0].upper() + text[1:] + "." if text else None


def apertura(ctx, d, anki_n, cur=None) -> str | None:
    """Предложение, чем заняться; обновления и сбои идут отдельно (_dinamico)."""
    cur = cur or curriculum.load(ctx.curriculum_path)
    s = d.state
    modo_anki = store.is_anki(s["perfil"])
    cap = ctx.cfg.OPENING_CAP
    objs = []
    k = min(anki_n or 0, cap) if modo_anki else min(vocab.count_due(d, ctx), cap)
    if k > 0:
        objs.append(f"{k} {_palabra(k)} в Anki" if modo_anki else f"{k} {_tarjeta(k)} в панели")
    tema = _tema_errores(ctx, d, cur)
    if tema:
        objs.append(f"{tema} из прошлого раза")
    items = ["можно повторить " + " и ".join(objs)] if objs else []
    listos = temas.luego_listos(s, cur, s["perfil"].get("nivel"))
    if listos and listos[0] in cur:
        items.append(f"уже по силам {cur[listos[0]].es} из «на потом»")
    if perfil.onboarding(s) == "parcial":
        items.append("можно продолжить знакомство")
    pend = anki.linea_pendientes(d) if modo_anki and anki_n is None else None
    if pend:
        items.append(pend)
    return _frase(items)


def compacto(ctx, d, cur=None, avisos=None) -> str:
    cur = cur or curriculum.load(ctx.curriculum_path)
    s = d.state
    ob = perfil.onboarding(s)
    # знакомство идет сразу после заголовка: при нехватке места режутся последние строки, эта - нет
    out = ["Состояние ученика:"]
    if ob == "pendiente":
        out.append("Знакомство не начато: на первую же реплику ученика, какой бы она ни была, запусти скилл espanol:empezar")
    elif ob == "parcial":
        parts = ["Проверка уровня заново, по новой методике" if s["perfil"].get("onboarding") == "repetir"
                 else "Знакомство не закончено"]
        faltan = perfil.anketa_faltan(s)
        if faltan:
            parts.append("не заполнено: " + ", ".join(faltan))
        ls = perfil.lesenka(s, cur)
        parts.append(perfil.lesenka_texto(ls) + ("; задания: " + ", ".join(
            f"{t} {lv} {'верно' if ok else 'неверно'}" for t, lv, ok in ls["rows"][-10:]) if ls["rows"] else ""))
        out.append("; ".join(parts))
    out += (f"{k}: {v}" for k, v in _base(ctx, d, cur, ob, temas.estados(s, cur)) if v != "-")
    n = len(d.vocab["palabras"])
    out.append(f"Слова: {n}" + (", расписание ведет Anki, ответы ученика в ней - tutor anki repaso" if store.is_anki(s["perfil"]) else ""))
    sm = sum(lexico.sin_marcar(w) for w in d.vocab["palabras"])
    if sm:
        out.append(f"Слов без темы: {sm}")
    if libros.existe(ctx.root):
        out.append("Библиотека: есть")
    curso = libros.linea_curso(ctx, s["perfil"])
    if curso:
        out.append(curso)
    out += checks(ctx) if avisos is None else avisos
    return "\n".join(out)


def _dinamico(ctx, abre: bool) -> tuple[str, str | None, str | None]:
    """Состояние ученика, сообщение (обновление, сбой) и строка открытия; TutorError - не сбой, а строка про данные."""
    try:
        d = store.load(ctx)
    except TutorError as e:
        estado_txt = f"{e.line} (код {e.code})"
        return estado_txt, estado_txt if abre else None, None
    cur = curriculum.load(ctx.curriculum_path)
    avisos = checks(ctx)
    estado_txt, aviso, oferta = compacto(ctx, d, cur, avisos), None, None
    if abre:
        anki_n, problema = None, None
        if store.is_anki(d.state["perfil"]):
            try:
                anki_n = anki.poll_due(ctx, d, ctx.cfg.ANKI_HOOK_TIMEOUT_S)
            except anki.AnkiError as e:  # сюда доходит только чужой профиль
                anki_n, problema = 0, anki.linea(e, "")
        oferta = apertura(ctx, d, anki_n, cur)
        aviso = _frase([problema] if problema else avisos[:1])
        try:
            nueva = novedades.linea(ctx)
        except Exception as e:   # проверка обновления не должна ронять хук
            log_failure(ctx.root, "estado", INTERNAL, e)
            nueva = None
        if nueva:
            aviso = nueva + "." + (" " + aviso if aviso else "")
    return estado_txt, aviso, oferta


MIN_ESTADO = 600   # меньше этого состояние ученика не отдаем под заметку об обновлении


def _recortar(texto: str, cupo: int, minimo: int = 2) -> str:
    """Режет по целым строкам: заголовок и строка про знакомство остаются при любом cupo."""
    keep, usado = [], 0
    for ln in texto.split("\n"):
        if len(keep) >= minimo and usado + len(ln) + 1 > cupo:
            break
        keep.append(ln)
        usado += len(ln) + 1
    return "\n".join(keep)


def _dinamico_seguro(ctx, abre: bool) -> tuple[str, str | None, str | None]:
    try:
        return _dinamico(ctx, abre)
    except Exception as e:   # сессия не остается без правил: сбой в журнал, вместо состояния короткая строка
        log_failure(ctx.root, "estado", INTERNAL, e)
        return f"Состояние ученика недоступно (код {INTERNAL})", None, None


def _orden(aviso, oferta, resume: bool = False) -> str:
    out = ""
    if aviso and resume:   # приложение поднимает чат заново и посреди урока: сообщение не должно рвать задание
        out = (f"\n\nЧат продолжен. Если твой последний ответ в нем ждет ответа ученика (задание, пункт лесенки, вопрос), "
               f"сообщение не говори; иначе первой фразой первого ответа скажи дословно: «{aviso}»")
    elif aviso:
        out = ORDEN.format(aviso)
    return out + (ORDEN_OFERTA.format(oferta) if oferta else "")


def apertura_chat(ctx) -> str:
    """Начало чата в Codex: то же, что дает хук Claude, но без правил - они лежат в AGENTS.md."""
    lanzador.asegurar(ctx)
    estado_txt, aviso, oferta = _dinamico_seguro(ctx, True)
    return estado_txt + _orden(aviso, oferta)


def hook(ctx, stdin_text: str) -> str:
    try:
        source = json.loads(stdin_text).get("source")
    except (ValueError, AttributeError):
        source = None
    lanzador.asegurar(ctx)
    rules = (ctx.plugin / "rules" / "tutor.md").read_text(encoding="utf-8")
    abre = source in ctx.cfg.APERTURA_SOURCES
    estado_txt, aviso, oferta = _dinamico_seguro(ctx, abre)
    canal = ctx.cfg.APERTURA_CANAL
    if canal not in CANALES:
        canal = "contexto"
    orden = _orden(aviso, oferta, source == "resume") if canal != "system" else ""
    # бюджет контекста: режется состояние, правила и строка открытия остаются целыми
    cupo = ctx.cfg.CONTEXT_MAX - len(rules) - 2 - len(orden)
    if cupo < MIN_ESTADO and aviso and aviso.startswith(novedades.HECHO):   # длинная заметка об обновлении вытесняла состояние
        orden = _orden(novedades.HECHO + ".", oferta, source == "resume")
        cupo = ctx.cfg.CONTEXT_MAX - len(rules) - 2 - len(orden)
    contexto = rules + "\n\n" + _recortar(estado_txt, cupo) + orden
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": contexto}}
    if (aviso or oferta) and canal != "contexto":
        out["systemMessage"] = " ".join(x for x in (aviso, oferta) if x)
    return json.dumps(out, ensure_ascii=False)


def cmd_estado(ctx, args, stdin):
    if args.hook:
        print(hook(ctx, stdin or ""), file=ctx.out)
    elif args.apertura:
        print(apertura_chat(ctx), file=ctx.out)
    else:
        print(diag(ctx) if args.diag else plain(ctx, store.load(ctx)), file=ctx.out)
    return 0


def _setup(sub):
    p = sub.add_parser("estado")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--diag", action="store_true")
    g.add_argument("--hook", action="store_true")
    g.add_argument("--apertura", action="store_true")
    p.set_defaults(_func=cmd_estado, _stdin=lambda a: a.hook)


cli.register("estado", _setup)
