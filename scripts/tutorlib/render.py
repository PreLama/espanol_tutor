"""Файлы прогресса для ученика и панель (дизайн 5.7, 6.1)."""
import html
import subprocess
from pathlib import Path

from tutorlib import bloque, cli, curriculum, errores, store, temas, textin

WARNING = "Файл создается автоматически. Правки - через чат, ручные правки будут перезаписаны"
ESTADO_RU = {"nuevo": "еще не было", "visto": "было", "practicando": "в практике", "dominado": "освоено"}
SUB_RU = {"forma": "форма слова", "uso": "употребление", "eleccion_tiempo": "выбор времени",
          "concordancia": "согласование", "regimen": "управление", "lexico": "лексика", "calco": "калька",
          "ortografia": "орфография"}
NOTA_NIVEL = "уровень по грамматике, не готовность к экзамену"
CSS = """body { font-family: system-ui, sans-serif; color: #1f2933; background: #ffffff; margin: 2em; }
ul { list-style: none; padding: 0; display: flex; flex-wrap: wrap; gap: 0.4em; }
li { padding: 0.4em 0.7em; border-radius: 6px; border: 1px solid #d0d5dc; }
small { display: block; font-size: 0.8em; }
.st-nuevo { background: #e7e5e4 }
.st-visto { background: #d6e6f5 }
.st-practicando { background: #f5e6b8 }
.st-dominado { background: #cde8d2 }"""


def _nivel(ctx, state, cur) -> str:
    info = temas.nivel_info(state, cur, ctx.cfg) if state["perfil"].get("nivel") else {"nivel": None}
    return temas.nivel_texto(info)


def _mapa(state, cur) -> list[tuple[str, list[tuple[str, str]]]]:
    """Уровни и темы на них: (id, имя) в порядке справочника, личные в конце уровня."""
    out = []
    for lv in temas.LEVELS:
        rows = [(t.id, t.es) for t in cur.values() if t.nivel == lv and not t.deprecated]
        rows += [(pid, p["es"]) for pid, p in state["personales"].items() if p.get("nivel") == lv]
        if rows:
            out.append((lv, rows))
    return out


def _tiempos(cur) -> list[tuple[str, str]]:
    return [(t.id, t.es) for lv in temas.LEVELS for t in cur.values()
            if t.nivel == lv and t.tipo == "tiempo" and not t.deprecated]


def _luego(state, cur) -> list[tuple[str, str]]:
    out = []
    for x in state["luego"]:
        tid = curriculum.resolve(cur, x["tema"])
        if tid:
            out.append((cur[tid].es, cur[tid].nivel))
    return out


def _errores(d) -> list[tuple[str, int]]:
    return sorted(((SUB_RU.get(s, s), n) for s, n in errores.por_subtipo(d).items()), key=lambda x: -x[1])


def progreso_md(ctx, d, cur) -> str:
    s, est = d.state, temas.estados(d.state, cur)
    p = s["perfil"]
    out = [WARNING, "", "# Прогресс"]
    if p.get("nombre"):
        out.append(f"Имя: {p['nombre']}")
    out.append(f"Уровень: {_nivel(ctx, s, cur)} ({NOTA_NIVEL})")
    if p.get("objetivos"):
        out.append("Цели: " + ", ".join(p["objetivos"]))

    def section(title, lines):
        out.extend(["", title, *(lines or ["пока пусто"])])

    mapa = []
    for lv, rows in _mapa(s, cur):
        mapa += [f"### {lv}", *(f"- {n} - {ESTADO_RU[est[tid]]}" for tid, n in rows)]
    section("## Карта тем", mapa)
    section("## Времена", [f"- {n} - {ESTADO_RU[est[tid]]}" for tid, n in _tiempos(cur)])
    section("## На потом", [f"- {n} ({lv})" for n, lv in _luego(s, cur)])
    section("## Частые ошибки", [f"- {sub}: {n}" for sub, n in _errores(d)])
    return "\n".join(out) + "\n"


def vocabulario_md(d) -> str:
    out = [WARNING, "", "# Словарь"]
    for p in sorted(d.vocab["palabras"], key=lambda p: textin.dup_key(p["es"])[0]):
        out.append(f"- {p['es']} - {', '.join(p['ru'])}")
        out += [f"  {e}" for e in p.get("ejemplos", [])]
    if len(out) == 3:
        out.append("пока пусто")
    return "\n".join(out) + "\n"


def dashboard_html(ctx, d, cur) -> str:
    e = html.escape
    s, est = d.state, temas.estados(d.state, cur)
    li = lambda tid, n: f'<li class="st-{est[tid]}">{e(n)}<small>{ESTADO_RU[est[tid]]}</small></li>'
    when = ctx.clock().astimezone(ctx.tz).strftime("%d.%m.%Y %H:%M")
    out = [f"<!-- {WARNING} -->", "<!DOCTYPE html>", '<html lang="ru">', "<head>", '<meta charset="utf-8">',
           "<title>Прогресс</title>", f"<style>\n{CSS}\n</style>", "</head>", "<body>",
           f"<p>Обновлено {when}</p>"]
    if s["perfil"].get("nombre"):
        out.append(f"<h1>{e(s['perfil']['nombre'])}</h1>")
    out.append(f"<p>{e(_nivel(ctx, s, cur))} ({NOTA_NIVEL})</p>")
    out.append('<section id="mapa"><h2>Карта тем</h2>')
    for lv, rows in _mapa(s, cur):
        out += [f"<h3>{lv}</h3>", "<ul>", *(li(tid, n) for tid, n in rows), "</ul>"]
    out.append("</section>")
    out += ['<section id="tiempos"><h2>Времена</h2>', "<ul>", *(li(tid, n) for tid, n in _tiempos(cur)),
            "</ul>", "</section>"]
    errs = _errores(d)
    out += ['<section id="errores"><h2>Частые ошибки</h2>',
            *([f"<p>{e(sub)}: {n}</p>" for sub, n in errs] or ["<p>пока пусто</p>"]), "</section>"]
    out += [f'<section id="palabras"><h2>Словарь</h2><p>Слов в словаре: {len(d.vocab["palabras"])}</p></section>',
            "</body>", "</html>"]
    return "\n".join(out) + "\n"


def render_all(ctx, d) -> None:
    cur = curriculum.load(ctx.curriculum_path)
    fallo = None
    for name, text in (("progreso.md", lambda: progreso_md(ctx, d, cur)), ("vocabulario.md", lambda: vocabulario_md(d)),
                       ("dashboard.html", lambda: dashboard_html(ctx, d, cur))):
        try:  # сбой одного файла не оставляет старыми остальные
            store.write_atomic(ctx.root / name, text())
        except OSError as e:
            fallo = fallo or e
    if fallo:
        raise fallo


def abrir(path: Path) -> bool:
    return subprocess.run(["open", str(path)], capture_output=True).returncode == 0


def cmd_panel(ctx, args, _stdin):
    with store.locked(ctx):
        render_all(ctx, store.load(ctx))
    ok = abrir(ctx.root / "dashboard.html")
    print("Панель открыта." if ok else "Не получилось открыть панель: открой dashboard.html в папке репетитора.",
          file=ctx.out)
    return 0


def _bloque(ctx, d) -> None:
    bloque.ensure_for(ctx)


store.after_commit.extend([render_all, _bloque])
cli.register("panel", lambda sub: sub.add_parser("panel").set_defaults(_func=cmd_panel))
