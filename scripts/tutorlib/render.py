"""Файлы прогресса для ученика и панель (дизайн 5.7, 6.1)."""
import html
import subprocess
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

from tutorlib import bloque, cli, curriculum, dias, errores, lexico, store, temas, textin

WARNING = "Файл создается автоматически. Правки - через чат, ручные правки будут перезаписаны"
ESTADO_RU = {"nuevo": "еще не было", "visto": "было", "practicando": "в практике", "dominado": "освоено"}
SUB_RU = {"forma": "форма слова", "uso": "употребление", "eleccion_tiempo": "выбор времени",
          "concordancia": "согласование", "regimen": "управление", "lexico": "лексика", "calco": "калька",
          "ortografia": "орфография"}
OBJ_RU = {"vida": "быт", "dele": "DELE/SIELE", "trabajo": "работа", "viajes": "путешествия"}
NOTA_NIVEL = "уровень по грамматике, не готовность к экзамену"
CSS = """:root { color-scheme: dark;
  --s0: #0c0c0f; --s1: #15151a; --s2: #1c1c22; --group: #101014; --line: #26262c; --line-strong: #3b3b43; --ctl: #6a6a74;
  --txt: #e8e8ea; --soft: #c9c9cb; --mut: #9a9aa2; --faint: #80808a; --seg: #3b3b47;
  --accent: #6b8afd; --good: #4ade80; --on-fill: #0c0c0f; --nuevo: #17171a; }
@media (prefers-color-scheme: light) { :root { color-scheme: light;
  --s0: #d4d4d6; --s1: #ececee; --s2: #e2e2e5; --group: #e2e2e5; --line: #c8c8cd; --line-strong: #a3a3ab; --ctl: #7c7c86;
  --txt: #18181b; --soft: #3a3a40; --mut: #5b5b63; --faint: #626269; --seg: #babac2;
  --accent: #274fdd; --good: #286a3f; --on-fill: #ffffff; --nuevo: #f7f7f7; } }
* { box-sizing: border-box; }
body { margin: 0; padding: 16px; background: var(--s0); color: var(--txt);
  font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
main { position: relative; max-width: 880px; margin: 0 auto; background: var(--s1); border: 1px solid var(--line); border-radius: 8px;
  overflow: hidden; }
header { padding: 12px; border-bottom: 1px solid var(--line); }
h1 { margin: 0 0 2px; font-size: 17px; font-weight: 600; line-height: 1.2; }
.meta { margin: 0; color: var(--mut); font-size: 11px; }
h2, h3, summary { margin: 0; padding: 0 12px; min-height: 30px; display: flex; align-items: center; gap: 12px;
  background: var(--group); border-bottom: 1px solid var(--line); color: var(--mut);
  font: 10px ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .4px; text-transform: uppercase; }
summary { cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary::before { content: "+"; width: 8px; }
details[open] > summary::before { content: "-"; }
summary .n { margin-left: auto; text-transform: none; letter-spacing: 0; }
.row { display: grid; grid-template-columns: minmax(140px, 32%) 1fr auto; gap: 0 12px; align-items: center;
  min-height: 24px; padding: 3px 12px; border-bottom: 1px solid var(--line); font-size: 12px; }
.row .k { color: var(--soft); }
.row .ru { color: var(--mut); }
@media (max-width: 560px) { .row { grid-template-columns: 1fr auto; } .row .ru { grid-row: 2; grid-column: 1; } }
.row .v { white-space: nowrap; font: 11.5px ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; text-align: right; }
.hint { margin: 0; padding: 8px 12px; border-bottom: 1px solid var(--line); color: var(--mut); font-size: 12px; }
.bar { padding: 8px 12px; border-bottom: 1px solid var(--line); }
progress { -webkit-appearance: none; appearance: none; display: block; width: 100%; height: 4px; border: none;
  border-radius: 2px; background: var(--seg); }
progress::-webkit-progress-bar { background: var(--seg); border-radius: 2px; }
progress::-webkit-progress-value { background: var(--accent); border-radius: 2px; }
progress::-moz-progress-bar { background: var(--accent); }
.chips { display: flex; flex-wrap: wrap; gap: 4px; padding: 8px 12px; border-bottom: 1px solid var(--line);
  margin: 0; list-style: none; }
.chip { display: inline-flex; align-items: center; min-height: 18px; padding: 0 6px; border-radius: 2px; white-space: nowrap;
  font: 10px ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .4px; text-transform: uppercase;
  border: 1px solid var(--line-strong); }
.chips .chip { text-transform: none; letter-spacing: 0; font-size: 11px; }
.st-nuevo { background: var(--nuevo); color: var(--mut); }
.st-visto { background: var(--s2); color: var(--soft); }
.st-practicando { background: var(--accent); color: var(--on-fill); border-color: var(--accent); }
.st-dominado { background: var(--good); color: var(--on-fill); border-color: var(--good); }
.tab-in { position: absolute; opacity: 0; pointer-events: none; }
.tabs { display: flex; border-bottom: 1px solid var(--line); }
.tabs label { padding: 8px 12px; cursor: pointer; color: var(--mut); border-bottom: 2px solid var(--s1); }
#tab-progreso:checked ~ .tabs [for="tab-progreso"], #tab-palabras:checked ~ .tabs [for="tab-palabras"] {
  color: var(--txt); border-bottom-color: var(--accent); }
#tab-progreso:focus-visible ~ .tabs [for="tab-progreso"], #tab-palabras:focus-visible ~ .tabs [for="tab-palabras"] {
  outline: 2px solid var(--accent); outline-offset: -2px; }
summary:focus-visible, .buscar:focus-visible, .filtros select:focus-visible, .filtros input:focus-visible {
  outline: 2px solid var(--accent); outline-offset: -2px; }
#tab-progreso:checked ~ #p-palabras, #tab-palabras:checked ~ #p-progreso { display: none; }
.buscar { display: block; width: calc(100% - 24px); margin: 8px 12px; padding: 6px 8px; border-radius: 4px;
  border: 1px solid var(--ctl); background: var(--s2); color: var(--txt); font: inherit; }
.row[hidden] { display: none; }
.filtros { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 12px 8px; border-bottom: 1px solid var(--line);
  color: var(--mut); font-size: 12px; align-items: center; }
.filtros select { padding: 4px; border-radius: 4px; border: 1px solid var(--ctl); background: var(--s2);
  color: var(--txt); font: inherit; max-width: 100%; }
.row .v .tags { color: var(--faint); font: 10.5px ui-monospace, SFMono-Regular, Menlo, monospace; white-space: normal; }"""
# поиск без учета регистра и ударений; данных ученика в скрипте нет, строки уже экранированы
BUSCAR = """const norm = (t) => t.normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase();
const val = (id) => { const x = document.getElementById(id); return x ? (x.type === "checkbox" ? x.checked : x.value) : ""; };
// строка поиска считается один раз; плашка «трудное» в нее не входит
const filas = [...document.querySelectorAll("#lista .row")];
for (const r of filas) r.dataset.q = norm([".k", ".ru", ".tags"].map((c) => (r.querySelector(c) || {}).textContent || "").join(" "));
function aplicar() {
  const q = norm(val("buscar").trim()), campo = val("f-campo"), tag = val("f-tag"), dificil = val("f-dificil");
  let n = 0;
  for (const r of filas) {
    r.hidden = !(r.dataset.q.includes(q) && (!campo || r.dataset.campo === campo)
      && (!tag || r.dataset.tags.split(" ").includes(tag)) && (!dificil || r.dataset.dificil === "1"));
    n += !r.hidden;
  }
  document.getElementById("nada").hidden = n > 0;
}
for (const id of ["buscar", "f-campo", "f-tag", "f-dificil"]) {
  const x = document.getElementById(id);
  if (x) x.addEventListener(x.tagName === "INPUT" && x.type === "search" ? "input" : "change", aplicar);
}"""


GRUPOS = {"грамматика и времена": ("tiempo", "gramatica", "contraste"), "функции": ("funcion",), "чтение": ("lectura",)}


def _md(x) -> str:
    """Одна строка markdown: переводы строк и повторные пробелы схлопываются."""
    return " ".join(str(x).split())


def _campo(w) -> int | None:
    c = w.get("campo")
    return c if type(c) is int and c in lexico.CAMPOS else None


def _orden(d) -> list[dict]:
    return sorted(d.vocab["palabras"], key=lambda p: textin.dup_key(p["es"])[0])


def _mapa(state, cur) -> list[tuple[str, list[tuple[str, str]]]]:
    """Уровни и темы на них: (id, имя) в порядке справочника, личные в конце уровня."""
    out = []
    for lv in temas.LEVELS:
        rows = [(t.id, t.es) for t in curriculum.vivos(cur, lv)]
        rows += [(pid, p["es"]) for pid, p in state["personales"].items() if p.get("nivel") == lv]
        if rows:
            out.append((lv, rows))
    return out


def _tiempos(cur) -> list[tuple[str, str]]:
    return [(t.id, t.es) for lv in temas.LEVELS for t in curriculum.vivos(cur, lv, "tiempo")]


def _luego(state, cur) -> list[tuple[str, str]]:
    out = []
    for x in state["luego"]:
        tid = curriculum.resolve(cur, x["tema"])
        if tid:
            out.append((cur[tid].es, cur[tid].nivel))
    return out


def _errores(d) -> list[tuple[str, int]]:
    return sorted(((SUB_RU.get(s, s), n) for s, n in errores.por_subtipo(d).items()), key=lambda x: -x[1])


def progreso_md(ctx, d, cur, mapa=None) -> str:
    s, est = d.state, temas.estados(d.state, cur)
    p = s["perfil"]
    out = [WARNING, "", "# Прогресс"]
    if p.get("nombre"):
        out.append(f"Имя: {_md(p['nombre'])}")
    out.append(f"Уровень: {temas.nivel_texto(temas.nivel_info(s, cur, ctx.cfg))} ({NOTA_NIVEL})")
    if p.get("objetivos"):
        out.append("Цели: " + ", ".join(OBJ_RU.get(o, _md(o)) for o in p["objetivos"]))

    def section(title, lines):
        out.extend(["", title, *(lines or ["пока пусто"])])

    lineas = []
    for lv, rows in mapa or _mapa(s, cur):
        lineas += [f"### {lv}", *(f"- {_md(nom)} - {ESTADO_RU[est[tid]]}" for tid, nom in rows)]
    section("## Карта тем", lineas)
    section("## Времена", [f"- {_md(nom)} - {ESTADO_RU[est[tid]]}" for tid, nom in _tiempos(cur)])
    section("## На потом", [f"- {_md(nom)} ({lv})" for nom, lv in _luego(s, cur)])
    section("## Частые ошибки", [f"- {sub}: {k}" for sub, k in _errores(d)])
    return "\n".join(out) + "\n"


def vocabulario_md(d, pal=None) -> str:
    out = [WARNING, "", "# Словарь"]
    for p in pal or _orden(d):
        out.append(f"- {_md(p['es'])} - {_md(', '.join(p['ru']))}")
        out += [f"  {_md(textin.completar(e, p['es']))}" for e in p.get("ejemplos", [])]
    if len(out) == 3:
        out.append("пока пусто")
    return "\n".join(out) + "\n"


def _rows(items) -> list[str]:
    """Строки ключ-значение; ключ и значение уже экранированы."""
    return [f'<div class="row"><span class="k">{k}</span><span class="ru">{ru}</span><span class="v">{v}</span></div>'
            for k, ru, v in items]


def _chip(estado) -> str:
    return f'<span class="chip st-{estado}">{ESTADO_RU[estado]}</span>'


def _desde(ctx, t, corte) -> bool:
    return dias.local_day(dias.parse_iso(t), ctx.tz, ctx.cfg.DAY_START_H) > corte


def dashboard_html(ctx, d, cur, mapa=None, pal=None) -> str:
    e = html.escape
    s, est, cfg = d.state, temas.estados(d.state, cur), ctx.cfg
    p = s["perfil"]
    when = ctx.clock().astimezone(ctx.tz).strftime("%d.%m.%Y %H:%M")
    info = temas.nivel_info(s, cur, cfg)

    def nombre(tid):
        return cur[tid].es if tid in cur else s["personales"][tid]["es"]

    def ru(tid):
        return cur[tid].ru if tid in cur else (s["personales"][tid].get("ru") or "")

    def es(x):   # WCAG 3.1.2: экранный диктор читает имена тем по-испански
        return f'<span lang="es">{e(x)}</span>'

    out = ["<!DOCTYPE html>", f"<!-- {WARNING} -->", '<html lang="ru">', "<head>", '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           '<meta name="color-scheme" content="dark light">',
           f"<title>{e(p.get('nombre') or 'Прогресс')}</title>", f"<style>\n{CSS}\n</style>", "</head>", "<body>", "<main>", "<header>",
           f"<h1>{e(p.get('nombre') or 'Прогресс')}</h1>", f'<p class="meta">Обновлено {when}</p>']
    if p.get("objetivos"):
        out.append(f'<p class="meta">Цели: {e(", ".join(OBJ_RU.get(o, o) for o in p["objetivos"]))}</p>')
    out += ["</header>", '<input type="radio" name="tab" id="tab-progreso" class="tab-in" checked>',
            '<input type="radio" name="tab" id="tab-palabras" class="tab-in">',
            '<nav class="tabs"><label for="tab-progreso">Прогресс</label>'
            f'<label for="tab-palabras">Словарь {len(d.vocab["palabras"])}</label></nav>', '<div id="p-progreso">']

    # Уровень: доля тем уровня в практике и освоенных, порог перехода (5.3)
    out += ['<section id="nivel"><h2>Уровень</h2>',
            *_rows([(e(temas.nivel_texto(info)), NOTA_NIVEL, "")])]
    if p.get("nivel"):
        if info["pct"] is None:
            out.append(f'<p class="hint">Процент появится, когда будет проверено {cfg.LEVEL_MIN_CHECKED} тем уровня,'
                       f' сейчас проверено {info["checked"]}.</p>')
        else:
            out += [f'<div class="bar"><progress max="100" value="{info["pct"]}" aria-label="Освоено тем уровня">'
                    f'{info["pct"]}%</progress></div>',
                    *_rows([("Уверенно", "", f'{info["dom"]} из {info["total"]} тем'),
                            ("Порог перехода", "", f"около {info['umbral']} из {info['total']}, ориентир")])]
            por_grupo = []
            for nombre_g, tipos in GRUPOS.items():
                ids = [t.id for t in curriculum.vivos(cur, info["nivel"]) if t.tipo in tipos]
                if ids:
                    por_grupo.append((nombre_g.capitalize(), "",
                                      f'уверенно {sum(est[t] == "dominado" for t in ids)} из {len(ids)}'))
            out += _rows(por_grupo)
            if info["sobre_umbral"]:
                sig = temas.LEVELS[temas.LEVELS.index(info["nivel"]) + 1]
                out.append(f'<p class="hint">Можно переходить на {sig}: скажи об этом в чате.</p>')
    out.append("</section>")

    # Сейчас: темы в практике и отложенные темы, которые уже доступны
    practica = [tid for tid, x in est.items() if x == "practicando" and (tid in cur or tid in s["personales"])]
    listos = []
    for x in s["luego"]:
        tid = curriculum.resolve(cur, x["tema"])
        if tid and tid not in listos and temas.zona(s, cur, tid, p.get("nivel"))[0]:
            listos.append(tid)
    out.append('<section id="ahora"><h2>Сейчас</h2>')
    out += _rows([(es(nombre(t)), e(ru(t)), _chip("practicando")) for t in practica])
    out += _rows([(es(nombre(t)), e(ru(t)), '<span class="chip">можно начать</span>') for t in listos])
    if not practica and not listos:
        out.append('<p class="hint">Тем в практике пока нет.</p>')
    out.append("</section>")

    # Занятия за ERRORS_DAYS дней: только числа, без серий и пропусков (5.7)
    ndias = cfg.ERRORS_DAYS
    corte = dias.today(ctx) - timedelta(days=ndias)
    clases = [c for c in s["clases"] if c.get("temas")]   # «запиши слово» и «юнит 5» - не уроки
    ult = (dias.local_day(dias.parse_iso(clases[-1]["t"]), ctx.tz, cfg.DAY_START_H).strftime("%d.%m.%Y")
           if clases else "-")
    out += ['<section id="clases"><h2>Занятия</h2>', *_rows([
        (f"Уроков за {ndias} дней", "", sum(_desde(ctx, c["t"], corte) for c in clases)),
        ("Всего уроков", "", len(clases)), ("Последний урок", "", ult),
        (f"Повторений слов за {ndias} дней", "", sum(_desde(ctx, r["t"], corte) for r in d.vocab["repasos"]))]),
        "</section>"]

    # Карта тем: уровень ученика раскрыт, остальные свернуты
    out.append('<section id="mapa"><h2>Карта тем</h2>')
    for lv, rows in mapa or _mapa(s, cur):
        cnt = Counter(est[tid] for tid, _ in rows)
        resumen = ", ".join(f"{ESTADO_RU[k]} {cnt[k]}" for k in reversed(temas.ESTADOS) if cnt[k])
        abierto = " open" if lv == (p.get("nivel") or "A1") else ""
        out += [f"<details{abierto}><summary>{lv} <span class=\"n\">{resumen}</span></summary>",
                *_rows([(es(nom), e(ru(tid)), _chip(est[tid])) for tid, nom in rows]), "</details>"]
    out.append("</section>")

    out += ['<section id="tiempos"><h2>Времена</h2>', '<ul class="chips">',
            *(f'<li class="chip st-{est[tid]}" lang="es">{e(nom)}</li>' for tid, nom in _tiempos(cur)), "</ul>", "</section>"]

    # Ошибки за ERRORS_DAYS дней: подтипы и темы, где их больше всего
    recientes = [x for x in d.errores if _desde(ctx, x["t"], corte)]
    subs = Counter(x["sub"] for x in recientes).most_common()
    por_tema = Counter(curriculum.canonical(cur, x["tema"]) for x in recientes if x.get("tema"))
    top = [(t, k) for t, k in por_tema.most_common() if t in cur or t in s["personales"]][:3]
    out.append(f'<section id="errores"><h2>Частые ошибки за {ndias} дней</h2>')
    out += _rows([(e(SUB_RU.get(sub, sub)), "", k) for sub, k in subs]) or ['<p class="hint">пока пусто</p>']
    if top:
        out += ["<h3>Темы, где их больше</h3>", *_rows([(es(nombre(t)), e(ru(t)), k) for t, k in top])]
    out.append("</section>")

    pal = pal or _orden(d)
    dif = {w["id"] for w in lexico.dificiles(d, ctx.cfg.LAPSOS_DIFICIL)}
    filas = [("Слов в словаре", "", len(pal))]
    if store.is_anki(p):
        filas.append(("Повторение", "", "в Anki"))
    else:
        nuevas = sum(1 for w in pal if w.get("fsrs") is None)
        filas += [("Новых", "", nuevas), ("В повторении", "", len(pal) - nuevas)]
    if dif:
        filas.append(("Трудных", f"забывались {cfg.LAPSOS_DIFICIL} раза и больше", len(dif)))
    out += ["</div>", '<div id="p-palabras">', '<section id="palabras"><h2>Словарь</h2>', *_rows(filas)]
    if pal:
        lista = []
        for w in pal:
            ej = w.get("ejemplos") or []
            ej = f' <br><span lang="es">{e(textin.completar(ej[0], w["es"]))}</span>' if ej else ""
            tw = [t for t in w.get("tags") or [] if t in lexico.CERRADAS]
            v = ('<span class="chip">трудное</span> ' if w["id"] in dif else "") + \
                (f'<span class="tags">{e(" ".join(tw))}</span>' if tw else "")
            lista.append(f'<div class="row" data-campo="{_campo(w) or ""}" data-tags="{e(" ".join(tw))}"'
                         f' data-dificil="{int(w["id"] in dif)}"><span class="k">{es(w["es"])}</span>'
                         f'<span class="ru">{e(", ".join(w["ru"]))}{ej}</span><span class="v">{v}</span></div>')
        campos = sorted({c for w in pal if (c := _campo(w))})
        tags = [t for t in lexico.CERRADAS if any(t in (w.get("tags") or []) for w in pal)]
        filtros = []
        if campos:
            filtros.append('<select id="f-campo" aria-label="Тема"><option value="">Все темы</option>'
                           + "".join(f'<option value="{e(str(c))}" lang="es">{e(lexico.nombre(c))}</option>' for c in campos)
                           + "</select>")
        if tags:
            filtros.append('<select id="f-tag" aria-label="Тег"><option value="">Все теги</option>'
                           + "".join(f'<option value="{e(t)}">{e(t)}</option>' for t in tags) + "</select>")
        if dif:
            filtros.append('<label><input type="checkbox" id="f-dificil"> только трудные</label>')
        out += ['<input type="search" id="buscar" class="buscar" placeholder="Найти слово, перевод или пример"'
                ' aria-label="Поиск по словарю" autocomplete="off">',
                '<noscript><p class="hint">Поиск и фильтры работают только при включенном JavaScript.</p></noscript>',
                *([f'<div class="filtros">{"".join(filtros)}</div>'] if filtros else []),
                '<div id="lista">', *lista, "</div>",
                '<p class="hint" id="nada" role="status" hidden>Ничего не найдено</p>', f"<script>\n{BUSCAR}\n</script>"]
    else:
        out.append('<p class="hint">Слов пока нет: они появятся после уроков или по просьбе «запиши слово».</p>')
    out += ["</section>", "</div>", "</main>", "</body>", "</html>"]
    return "\n".join(out) + "\n"


def render_all(ctx, d) -> None:
    cur = curriculum.load(ctx.curriculum_path)
    mapa, pal = _mapa(d.state, cur), _orden(d)
    fallo = None
    for name, hacer in (("progreso.md", lambda: progreso_md(ctx, d, cur, mapa)),
                        ("vocabulario.md", lambda: vocabulario_md(d, pal)),
                        ("dashboard.html", lambda: dashboard_html(ctx, d, cur, mapa, pal))):
        try:  # сбой одного файла не оставляет старыми остальные
            text, dest = hacer(), ctx.root / name
            if not (name.endswith(".md") and dest.is_file() and dest.read_text("utf-8") == text):
                store.write_atomic(dest, text)
        except Exception as exc:
            fallo = fallo or exc
    if fallo:
        raise fallo


def abrir(path: Path) -> bool:
    try:
        return subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)],
                              capture_output=True).returncode == 0
    except OSError:
        return False


def cmd_panel(ctx, _args, _stdin):
    with store.locked(ctx):
        render_all(ctx, store.load(ctx))
    ok = abrir(ctx.root / "dashboard.html")
    print("Панель открыта." if ok else "Не получилось открыть панель: открой dashboard.html в папке репетитора.",
          file=ctx.out)
    return 0


def _bloque(ctx, _d) -> None:
    bloque.ensure_for(ctx)


store.after_commit.extend([render_all, _bloque])
cli.register("panel", lambda sub: sub.add_parser("panel").set_defaults(_func=cmd_panel))
