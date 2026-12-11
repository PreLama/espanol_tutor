"""Сводка состояния для скиллов и проверка окружения; estado (дизайн 5.5)."""
import json
import subprocess
from datetime import timedelta

from tutorlib import anki, cli, curriculum, dias, errores, perfil, render, store, temas, vocab  # noqa: F401

PERFIL_KEYS = ("nombre", "genero", "trato", "nivel", "espanol", "vocab_modo", "objetivos", "trabajo")
CLT = "нет служебных инструментов macOS: запусти «Обновить репетитора» в папке Espanol"
COPIAS = ("в папке репетитора есть копии от синхронизации ({}): папку нельзя держать в iCloud или Dropbox, "
          "покажи это тому, кто ставил репетитора")


def _v(x) -> str:
    if isinstance(x, list):
        return ", ".join(map(str, x)) or "-"
    return "-" if x in (None, "") else str(x)


def _antiguas(ctx, state, today) -> list[str]:
    last = {}
    for tid, e in state["temas"].items():
        for r in e.get("res", []):
            last[tid] = max(last.get(tid, ""), r["t"])
    for c in state["clases"]:
        for tid in c.get("temas", []):
            last[tid] = max(last.get(tid, ""), c["t"])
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


def plain(ctx, d) -> str:
    cur = curriculum.load(ctx.curriculum_path)
    s, p = d.state, d.state["perfil"]
    today = dias.today(ctx)
    rows = [(k, _v(p.get(k))) for k in PERFIL_KEYS]
    ob = perfil.onboarding(s)
    rows.append(("onboarding", ob))
    if p.get("nivel"):
        info = temas.nivel_info(s, cur, ctx.cfg)
        rows += [("nivel_texto", temas.nivel_texto(info)), ("nivel_subir", "si" if info["sobre_umbral"] else "no")]
    else:
        rows += [("nivel_texto", temas.nivel_texto({"nivel": None})), ("nivel_subir", "no")]
    est = temas.estados(s, cur)
    rows.append(("temas", ", ".join(f"{x} {list(est.values()).count(x)}" for x in temas.ESTADOS)))
    tiempos = [t.id for lv in temas.LEVELS for t in cur.values()
               if t.nivel == lv and t.tipo == "tiempo" and not t.deprecated]
    rows.append(("tiempos", _v([f"{t}={est[t]}" for t in tiempos])))
    rows.append(("palabras", str(len(d.vocab["palabras"]))))
    if p.get("vocab_modo") == "anki":
        rows.append(("repasar", "anki"))
    else:
        rows.append(("repasar", str(min(vocab.count_due(d, ctx), ctx.cfg.OPENING_CAP))))
    ultima = next((c["temas"] for c in reversed(s["clases"]) if c.get("temas")), [])
    rows.append(("ultima_clase", _v(ultima)))
    pt = errores.por_tema(d, today - timedelta(days=ctx.cfg.ERRORS_DAYS), ctx.tz, ctx.cfg.DAY_START_H, cur)
    rows.append(("errores", _v([f"{t} {n}" for t, n in sorted(pt.items(), key=lambda x: (-x[1], x[0]))])))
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


def cmd_estado(ctx, args, _stdin):
    print(diag(ctx) if args.diag else plain(ctx, store.load(ctx)), file=ctx.out)
    return 0


def _setup(sub):
    p = sub.add_parser("estado")
    p.add_argument("--diag", action="store_true")
    p.set_defaults(_func=cmd_estado)


cli.register("estado", _setup)
