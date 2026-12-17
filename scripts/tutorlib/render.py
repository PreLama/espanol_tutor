"""Файлы прогресса для ученика и панель (дизайн 5.7, 6.1)."""
import html
import os
import subprocess
import sys
import unicodedata
import zlib
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from tutorlib import bloque, cli, curriculum, dias, errores, lexico, memoria, store, temas, textin

WARNING = "Файл создается автоматически. Правки - через чат, ручные правки будут перезаписаны"
# те же слова, что у скилла progreso: «уверенно», «тренируем», «начаты»
ESTADO_RU = {"nuevo": "не начата", "visto": "начата", "practicando": "тренируем", "dominado": "уверенно"}
SUB_RU = {"forma": "форма слова", "uso": "употребление", "eleccion_tiempo": "выбор времени",
          "concordancia": "согласование", "regimen": "управление", "lexico": "лексика", "calco": "калька",
          "ortografia": "орфография"}
# что значит подтип и типичная ошибка русскоязычного: (пояснение, верно, ошибка)
SUB_INFO = {"forma": ("неверная форма слова", "yo sé", "yo sabo"),
            "uso": ("форма верная, но не к месту", "soy profesor", "estoy profesor"),
            "eleccion_tiempo": ("не то время", "ayer fui", "ayer he ido"),
            "concordancia": ("род и число не сошлись", "las casas blancas", "las casas blanco"),
            "regimen": ("не тот предлог при глаголе", "pienso en ti", "pienso de ti"),
            "lexico": ("похожее, но не то слово", "voy a la tienda", "voy al magazín"),
            "calco": ("дословно с русского", "tengo frío", "es frío para mí"),
            "ortografia": ("написание", "a ver", "aver")}
# «дай упражнения на ...»: винительный падеж
SUB_EN = {"forma": "формы слов", "uso": "употребление", "eleccion_tiempo": "выбор времени", "concordancia": "согласование",
          "regimen": "предлоги при глаголах", "lexico": "лексику", "calco": "кальки с русского", "ortografia": "орфографию"}
OBJ_RU = {"vida": "быт", "dele": "DELE/SIELE", "trabajo": "работа", "viajes": "путешествия"}
NOTA_NIVEL = "уровень по грамматике, не готовность к экзамену"
TIPO_RU = {"tiempo": "времена", "gramatica": "грамматика", "contraste": "контрасты", "funcion": "функции",
           "lectura": "чтение", "propia": "свои темы"}
GRUPOS = {"грамматика и времена": ("tiempo", "gramatica", "contraste"), "функции": ("funcion",), "чтение": ("lectura",)}
TABS = (("hoy", "Сегодня"), ("temas", "Темы"), ("errores", "Ошибки"), ("palabras", "Словарь"))
TABS_SERVIDO = (TABS[0], ("tarjetas", "Карточки"), *TABS[1:])   # страница сервера панели: повтор карточек
LISTA_MAX = 2000   # слов в списке статичной панели; весь словарь - поиском в панели сервера
MESES = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
         "ноября", "декабря")
HITOS = (25, 50, 100, 250, 500, 1000)   # вехи словаря для похвалы
# похвала за занятие сегодня; вариант выбирается от даты, чтобы файл не менялся без причины
ELOGIO = {"ty": ("Молодец, продолжай в том же духе", "Хорошая работа. ¡Sigue así!", "Так держать",
                 "Каждый день понемногу - и результат виден"),
          "vy": ("Молодец, продолжайте в том же духе", "Хорошая работа. ¡Siga así!", "Так держать",
                 "Каждый день понемногу - и результат виден")}
_TAB_CSS = "\n".join(
    f'#tab-{k}:checked ~ .tabs [for="tab-{k}"] {{ color: var(--txt); border-bottom-color: var(--accent); }}\n'
    f'#tab-{k}:focus-visible ~ .tabs [for="tab-{k}"] {{ outline: 2px solid var(--accent); outline-offset: -2px; }}\n'
    f"#tab-{k}:checked ~ #p-{k} {{ display: block; }}" for k, _ in TABS_SERVIDO)
CSS = """:root { color-scheme: dark;
  --s0: #0c0c0f; --s1: #15151a; --s2: #1c1c22; --group: #101014; --line: #26262c; --line-strong: #3b3b43; --ctl: #6a6a74;
  --txt: #e8e8ea; --soft: #c9c9cb; --mut: #9a9aa2; --faint: #80808a; --seg: #3b3b47;
  --accent: #6b8afd; --good: #4ade80; --warm: #f0a030; --on-fill: #0c0c0f; --nuevo: #17171a; }
@media (prefers-color-scheme: light) { :root { color-scheme: light;
  --s0: #d4d4d6; --s1: #ececee; --s2: #e2e2e5; --group: #e2e2e5; --line: #c8c8cd; --line-strong: #a3a3ab; --ctl: #7c7c86;
  --txt: #18181b; --soft: #3a3a40; --mut: #5b5b63; --faint: #626269; --seg: #babac2;
  --accent: #274fdd; --good: #286a3f; --warm: #9a5600; --on-fill: #ffffff; --nuevo: #f7f7f7; } }
* { box-sizing: border-box; }
body { margin: 0; padding: 24px 16px; background: var(--s0); color: var(--txt);
  font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
main { position: relative; max-width: 960px; margin: 0 auto; background: var(--s1); border: 1px solid var(--line); border-radius: 8px;
  overflow: hidden; }
header { padding: 16px; border-bottom: 1px solid var(--line); }
h1 { margin: 0 0 4px; font-size: 22px; font-weight: 600; line-height: 1.2; }
.meta { margin: 0; color: var(--mut); font-size: 13px; }
.intro { margin: 12px 0 0; padding: 12px 16px; border-radius: 4px; background: var(--s2); }
h2, h3, summary { margin: 0; padding: 0 16px; min-height: 38px; display: flex; align-items: center; gap: 12px;
  background: var(--group); border-bottom: 1px solid var(--line); color: var(--mut);
  font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .4px; text-transform: uppercase; }
summary { cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary::before { content: "+"; width: 8px; }
details[open] > summary::before { content: "-"; }
summary .n { margin-left: auto; text-transform: none; letter-spacing: 0; }
details details > summary { padding-left: 32px; background: var(--s1); }
.row { display: grid; grid-template-columns: minmax(180px, 34%) 1fr auto; gap: 0 16px; align-items: center;
  min-height: 36px; padding: 6px 16px; border-bottom: 1px solid var(--line); font-size: 15px; }
.row .k { color: var(--soft); }
.row .ru { color: var(--mut); }
.row.nuevo .k { color: var(--mut); }
@media (max-width: 560px) { .row { grid-template-columns: 1fr auto; } .row .ru { grid-row: 2; grid-column: 1; } }
.row .v { white-space: nowrap; font: 14px ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; text-align: right; }
.hint { margin: 0; padding: 12px 16px; border-bottom: 1px solid var(--line); color: var(--mut); font-size: 15px; }
.msg { margin: 0; padding: 14px 16px; font-size: 17px; border-bottom: 1px solid var(--line); }
.bar { padding: 12px 16px; border-bottom: 1px solid var(--line); }
progress { -webkit-appearance: none; appearance: none; display: block; width: 100%; height: 6px; border: none;
  border-radius: 2px; background: var(--seg); }
progress::-webkit-progress-bar { background: var(--seg); border-radius: 2px; }
progress::-webkit-progress-value { background: var(--accent); border-radius: 2px; }
progress::-moz-progress-bar { background: var(--accent); }
progress.mini { display: inline-block; width: 80px; vertical-align: middle; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; padding: 12px 16px; border-bottom: 1px solid var(--line);
  margin: 0; list-style: none; }
.chip { display: inline-flex; align-items: center; min-height: 22px; padding: 0 8px; border-radius: 2px; white-space: nowrap;
  font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .4px; text-transform: uppercase;
  border: 1px solid var(--line-strong); }
.chips .chip { text-transform: none; letter-spacing: 0; font-size: 13px; }
.st-nuevo { background: var(--nuevo); color: var(--mut); }
.st-visto { background: var(--s2); color: var(--soft); }
.st-practicando { background: var(--accent); color: var(--on-fill); border-color: var(--accent); }
.st-dominado { background: var(--good); color: var(--on-fill); border-color: var(--good); }
.pie { display: flex; align-items: center; gap: 20px; margin: 0; padding: 12px 16px; border-bottom: 1px solid var(--line); }
.pie svg { width: 112px; height: 112px; flex: none; }
.pie circle { fill: none; stroke-width: 6; }
.pie text { fill: var(--txt); font: 7px ui-monospace, SFMono-Regular, Menlo, monospace; }
.pie ul { margin: 0; padding: 0; list-style: none; font-size: 15px; line-height: 1.7; color: var(--soft); }
.sw { display: inline-block; width: 12px; height: 12px; margin-right: 6px; border-radius: 2px; vertical-align: -1px; }
circle.g-pista { stroke: var(--seg); }
circle.g-dominado { stroke: var(--good); }
circle.g-practicando { stroke: var(--accent); }
circle.g-visto { stroke: var(--mut); }
circle.g-nuevo { stroke: var(--seg); }
circle.g-dificil { stroke: var(--warm); }
.sw.g-dominado { background: var(--good); }
.sw.g-practicando { background: var(--accent); }
.sw.g-visto { background: var(--mut); }
.sw.g-nuevo { background: var(--seg); }
.sw.g-dificil { background: var(--warm); }
.tab-in { position: absolute; opacity: 0; pointer-events: none; }
.tabs { display: flex; flex-wrap: wrap; border-bottom: 1px solid var(--line); }
.tabs label { padding: 12px 16px; font-size: 16px; cursor: pointer; color: var(--mut); border-bottom: 2px solid var(--s1); }
.panel { display: none; }
""" + _TAB_CSS + """
summary:focus-visible, .buscar:focus-visible, .filtros select:focus-visible, .filtros input:focus-visible {
  outline: 2px solid var(--accent); outline-offset: -2px; }
.buscar { display: block; width: calc(100% - 32px); margin: 12px 16px; padding: 8px 12px; border-radius: 4px;
  border: 1px solid var(--ctl); background: var(--s2); color: var(--txt); font: inherit; }
.row[hidden], details[hidden] { display: none; }
.filtros { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 16px 12px; border-bottom: 1px solid var(--line);
  color: var(--mut); font-size: 15px; align-items: center; }
.filtros select { padding: 6px; border-radius: 4px; border: 1px solid var(--ctl); background: var(--s2);
  color: var(--txt); font: inherit; max-width: 100%; }
.row .v .tags { color: var(--faint); font: 13px ui-monospace, SFMono-Regular, Menlo, monospace; white-space: normal; }
.btn { min-height: 36px; padding: 6px 12px; border-radius: 4px; border: 1px solid var(--ctl); background: var(--s2);
  color: var(--txt); font: inherit; cursor: pointer; }
.btn:disabled { color: var(--faint); border-color: var(--line-strong); cursor: default; }
.btn.prop, .chips .chip[aria-pressed="true"] { background: var(--accent); color: var(--on-fill); border-color: var(--accent); }
.chips button.chip { background: var(--s2); color: var(--txt); cursor: pointer; }
.btn kbd { margin-left: 8px; color: var(--mut); font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; }
.btn.prop kbd { color: var(--on-fill); }
.sin-teclas kbd { display: none; }
.btn:focus-visible, .chips button:focus-visible, .row a:focus-visible, #repaso:focus-visible, .ed:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px; }
#d-ficha h3:focus { outline: 2px solid var(--accent); outline-offset: -2px; }
.acciones { display: flex; flex-wrap: wrap; gap: 8px; padding: 12px 16px; border-bottom: 1px solid var(--line); }
.acciones[hidden], .chips[hidden], #d-lista[hidden], #d-ficha[hidden], .btn[hidden] { display: none; }
.cara { margin: 0; padding: 16px; border-bottom: 1px solid var(--line); }
.cara .w { margin: 8px 0 0; font-size: 22px; font-weight: 600; line-height: 1.2; }
.cara .ej { margin: 8px 0 0; color: var(--soft); font-size: 15px; }
.row a { color: var(--txt); }
.ed { width: 100%; padding: 6px 8px; border-radius: 4px; border: 1px solid var(--ctl); background: var(--s2); color: var(--txt);
  font: inherit; }
.ed[aria-invalid="true"] { border-color: var(--warm); }
.filtros.ajustes { padding-top: 12px; }
#r-estado:empty, #aj-estado:empty, #d-ficha-estado:empty { padding: 0; border-bottom: none; }
.filtros input[type="number"] { width: 80px; padding: 6px; border-radius: 4px; border: 1px solid var(--ctl); background: var(--s2);
  color: var(--txt); font: inherit; }
@media print { .tab-in, .tabs, .buscar, .filtros { display: none; } .panel { display: block; } }"""
# единственный скрипт: вкладки и поиск. Данных ученика в нем нет, строки уже экранированы.
# norm совпадает с _q на Python: без ударений, U+0451 = е, знаки препинания - пробел
JS = """const norm = (t) => t.normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase()
  .replace(/[\\p{P}\\p{S}_]+/gu, " ").replace(/\\s+/g, " ").trim();
for (const r of document.querySelectorAll(".tab-in")) r.addEventListener("change", () => {
  try { history.replaceState(null, "", "#" + r.id); } catch (e) {}
});
function abrir() {
  const x = document.getElementById(location.hash.slice(1));
  if (x && x.classList.contains("tab-in")) x.checked = true;
}
abrir();
window.addEventListener("hashchange", abrir);
// фильтр списка: data-k у поля - ключ строки, data-m - eq, has (через пробел) или check
function filtro(lista, buscar, nada) {
  const raiz = document.getElementById(lista), campo = document.getElementById(buscar);
  if (!raiz || !campo) return;
  const filas = [...raiz.querySelectorAll(".row")], grupos = [...raiz.querySelectorAll("details")];
  const antes = grupos.map((g) => g.open), sels = [...document.querySelectorAll(`[data-lista="${lista}"]`)];
  for (const r of filas) if (!r.dataset.q) r.dataset.q = norm([".k", ".ru", ".tags"].map((c) => (r.querySelector(c) || {}).textContent || "").join(" "));
  function aplicar() {
    const q = norm(campo.value), on = q || sels.some((s) => s.type === "checkbox" ? s.checked : s.value);
    let n = 0;
    for (const r of filas) {
      r.hidden = !(r.dataset.q.includes(q) && sels.every((s) => {
        const v = r.dataset[s.dataset.k] || "";
        return s.dataset.m === "check" ? !s.checked || v === "1" : !s.value || (s.dataset.m === "has" ? v.split(" ").includes(s.value) : v === s.value);
      }));
      n += !r.hidden;
    }
    grupos.forEach((g, i) => { g.hidden = on && !g.querySelector(".row:not([hidden])"); g.open = on ? !g.hidden : antes[i]; });
    const x = document.getElementById(nada);
    x.hidden = !on; x.textContent = n ? "Найдено: " + n : "Ничего не найдено";
  }
  for (const s of [campo, ...sels]) s.addEventListener(s === campo ? "input" : "change", aplicar);
}
filtro("lista", "buscar", "nada");
filtro("lista-temas", "buscar-t", "nada-t");"""



def _md(x) -> str:
    """Одна строка markdown: переводы строк и повторные пробелы схлопываются."""
    return " ".join(str(x).split())


def _campo(w) -> int | None:
    c = w.get("campo")
    return c if type(c) is int and c in lexico.CAMPOS else None


def _ejemplo(ej: str, p: dict) -> str:
    # у формы глагола в пропуске стоит сама форма, а не словарная форма в скобках
    return ej.replace("___", p["es"]) if p.get("forma") else textin.completar(ej, p["es"])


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
    out.append(f"Уровень: {temas.nivel_texto(temas.nivel_info(s, cur, ctx.cfg, ctx.clock(), ctx.tz))} ({NOTA_NIVEL})")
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
        out += [f"  {_md(_ejemplo(e, p))}" for e in p.get("ejemplos", [])]
    if len(out) == 3:
        out.append("пока пусто")
    return "\n".join(out) + "\n"


def _rows(items) -> list[str]:
    """Строки ключ-значение; ключ и значение уже экранированы."""
    return [f'<div class="row"><span class="k">{k}</span><span class="ru">{ru}</span><span class="v">{v}</span></div>'
            for k, ru, v in items]


def _chip(estado) -> str:
    return f'<span class="chip st-{estado}">{ESTADO_RU[estado]}</span>'


def _dia(ctx, t) -> date:
    return dias.local_day(dias.parse_iso(t), ctx.tz, ctx.cfg.DAY_START_H)


def _desde(ctx, t, corte) -> bool:
    return _dia(ctx, t) > corte


def _q(s: str) -> str:
    """Ключ поиска как norm в JS: без ударений, U+0451 = е, знаки препинания и _ - пробел."""
    s = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()
    return " ".join("".join(" " if c == "_" or unicodedata.category(c)[0] in "PS" else c for c in s).split())


def _plural(n: int, formas: tuple[str, str, str]) -> str:
    k = 2 if 11 <= n % 100 <= 14 else 0 if n % 10 == 1 else 1 if 2 <= n % 10 <= 4 else 2
    return f"{n} {formas[k]}"


def _fecha(x: date) -> str:
    return f"{x.day} {MESES[x.month - 1]}"


def _dona(partes, etiqueta: str, centro: str) -> list[str]:
    """Кольцо из частей (класс, подпись, число) с легендой; пустые данные - без кольца."""
    total = sum(n for _, _, n in partes)
    if not total:
        return []
    vivas = [x for x in partes if x[2]]
    seg, hecho = ['<circle class="g-pista" cx="21" cy="21" r="15.915"/>'], 0.0
    for cls, _, n in vivas:
        cuota = 100 * n / total
        trazo = max(cuota - 1, 0.3) if len(vivas) > 1 else cuota   # зазор цвета фона: соседние цвета близки по яркости
        seg.append(f'<circle class="{cls}" cx="21" cy="21" r="15.915" stroke-dasharray="{trazo:.2f} {100 - trazo:.2f}"'
                   f' stroke-dashoffset="{25 - hecho:.2f}"/>')
        hecho += cuota
    leyenda = ", ".join(f"{texto} {n}" for _, texto, n in partes)
    return ['<figure class="pie">', f'<svg viewBox="0 0 42 42" role="img" aria-label="{html.escape(f"{etiqueta}: {leyenda}")}">',
            *seg, f'<text x="21" y="23.5" text-anchor="middle">{html.escape(centro)}</text>', "</svg>",
            '<ul aria-hidden="true">', *(f'<li><span class="sw {cls}"></span>{html.escape(texto)}: {n}</li>' for cls, texto, n in partes),
            "</ul>", "</figure>"]


def _dias_activos(ctx, d) -> set[date]:
    """Дни занятий: урок или слова, блок заданий, ошибки (у задания на слова темы нет), повтор слов в чате. Повторы в самом Anki не видны."""
    ts = [x["t"] for x in (*d.state["clases"], *d.errores)]
    ts += [r["t"] for e in d.state["temas"].values() for r in e.get("res") or []]
    # оценки и слова из упражнений; отмены, границы reinicio и погашенные оценки - не занятие
    ts += [r["t"] for r in memoria.vivas(d.vocab["repasos"], reinicio=False) if r.get("r") in memoria.RATING or r.get("src") == "ejercicio"]
    return {_dia(ctx, t) for t in ts}


def serie(activos: set[date], hoy: date) -> tuple[int, int]:
    """Дней подряд до сегодня (сегодня еще можно позаниматься, поэтому серия идет и со вчера) и рекорд."""
    x = hoy if hoy in activos else hoy - timedelta(days=1)
    n = 0
    while x in activos:
        n, x = n + 1, x - timedelta(days=1)
    record, run, prev = 0, 0, None
    for x in sorted(activos):
        run = run + 1 if prev and x - prev == timedelta(days=1) else 1
        record, prev = max(record, run), x
    return n, record


class _Vista:
    """Общее для вкладок панели: данные, статусы тем и экранирование."""

    def __init__(self, ctx, d, cur):
        self.ctx, self.d, self.cur, self.cfg = ctx, d, cur, ctx.cfg
        self.s, self.p = d.state, d.state["perfil"]
        self.est = temas.estados(d.state, cur)
        self.hoy = dias.today(ctx)
        self.vy = self.p.get("trato") == "vy"

    def nombre(self, tid):
        return self.cur[tid].es if tid in self.cur else self.s["personales"][tid]["es"]

    def ru(self, tid):
        return self.cur[tid].ru if tid in self.cur else (self.s["personales"][tid].get("ru") or "")

    def existe(self, tid):
        return tid in self.cur or tid in self.s["personales"]

    @staticmethod
    def es(x):   # WCAG 3.1.2: экранный диктор читает испанское по-испански
        return f'<span lang="es">{html.escape(x)}</span>'

    def di(self, frase: str) -> str:
        return f'<p class="hint">{"Скажите" if self.vy else "Скажи"} репетитору: «{html.escape(frase)}»</p>'

    def semana(self, t: str, atras: int = 0) -> bool:
        """День t в неделе, которая кончается сегодня (atras=1 - в предыдущей)."""
        fin = self.hoy - timedelta(days=7 * atras)
        return fin - timedelta(days=6) <= _dia(self.ctx, t) <= fin


def _paso_a_dominado(v: _Vista, e: dict) -> str | None:
    """Момент последнего перехода темы в «уверенно»: история результатов проигрывается заново."""
    estado, cuando = None, None
    for i, r in enumerate(e.get("res") or []):
        nuevo = temas.recompute({**e, "res": e["res"][:i + 1], "estado": estado}, v.cfg, v.ctx.tz)
        if nuevo == "dominado" and estado != "dominado":
            cuando = r["t"]
        estado = nuevo
    return cuando


def _elogio(v: _Vista) -> list[str]:
    """Похвала по событию недели: тема стала «уверенно», ошибок меньше, веха словаря."""
    out = []
    hechas = [(t, tid) for tid, e in v.s["temas"].items()
              if v.est.get(tid) == "dominado" and v.existe(tid) and (t := _paso_a_dominado(v, e)) and v.semana(t)]
    if hechas:
        out.append(f"Тема {v.es(v.nombre(max(hechas)[1]))} теперь в «уверенно»")
    ahora = Counter(x["sub"] for x in v.d.errores if v.semana(x["t"]))
    antes = Counter(x["sub"] for x in v.d.errores if v.semana(x["t"], 1))
    menos = [s for s, k in antes.most_common() if k >= 3 and ahora[s] < k]
    if menos:
        s = menos[0]
        out.append(f"Ошибок «{html.escape(SUB_RU.get(s, s))}» за неделю меньше: было {antes[s]}, стало {ahora[s]}")
    pal = sorted(v.d.vocab["palabras"], key=lambda w: w.get("t") or "")
    hito = next((h for h in reversed(HITOS) if len(pal) >= h), None)
    if hito and pal[hito - 1].get("t") and v.semana(pal[hito - 1]["t"]):
        out.append(f"В словаре уже {hito} слов")
    return out


def _tab_hoy(v: _Vista) -> list[str]:
    ctx, s, p, cfg, hoy = v.ctx, v.s, v.p, v.cfg, v.hoy
    activos = _dias_activos(ctx, v.d)
    n, record = serie(activos, hoy)
    out = [f'<section id="hoy"><h2>Сегодня, {_fecha(hoy)}</h2>']
    frases = _elogio(v)
    if hoy in activos:
        pool = ELOGIO["vy" if v.vy else "ty"]
        frases = ["Сегодня есть занятие", *frases, html.escape(pool[zlib.crc32(hoy.isoformat().encode()) % len(pool)])]
    elif activos:
        frases.insert(0, f"Сегодня занятий еще не было. Последнее - {_fecha(max(activos))}")
    else:
        frases.insert(0, "Занятий пока не было")
    out.append(f'<p class="msg">{". ".join(frases)}</p>')
    filas = [("Дней с занятиями за неделю", "", f"{sum(hoy - timedelta(days=k) in activos for k in range(7))} из 7")]
    if n >= 2:   # серия только пока идет; о прерванной ничего (решение владельца 2026-12-13)
        filas.append(("Подряд", f"рекорд {_plural(record, ('день', 'дня', 'дней'))}" if record > n else "",
                      _plural(n, ("день", "дня", "дней"))))
    out += _rows(filas)
    out.append("</section>")

    # Уровень: кольцо тем уровня по статусам, порог перехода (5.3)
    info = temas.nivel_info(s, v.cur, cfg, ctx.clock(), ctx.tz)
    out += ['<section id="nivel"><h2>Уровень</h2>', *_rows([(html.escape(temas.nivel_texto(info)), NOTA_NIVEL, "")])]
    if p.get("nivel"):
        ids = [t.id for t in curriculum.vivos(v.cur, p["nivel"])]   # как nivel_info: без личных тем
        cnt = Counter(v.est.get(t, "nuevo") for t in ids)
        out += _dona([(f"g-{k}", ESTADO_RU[k], cnt[k]) for k in reversed(temas.ESTADOS)],
                     f"Темы уровня {p['nivel']}", f"{cnt['dominado']}/{len(ids)}")
        if info["pct"] is None:
            out.append(f'<p class="hint">Процент появится, когда будет проверено {cfg.LEVEL_MIN_CHECKED} тем уровня,'
                       f' сейчас проверено {info["checked"]}</p>')
        else:
            out += _rows([("Уверенно", "", f'{info["dom"]} из {info["total"]} тем'),
                          ("Порог перехода", "", f"около {info['umbral']} из {info['total']}, ориентир")])
            if info["dias_min"]:
                out += _rows([("Дней с занятиями на уровне", f"до перехода не меньше {info['dias_min']}", str(info["dias"])),
                              ("Переходная проверка", "", {"si": "можно пройти", "no": "пока рано"}.get(pt := temas.prueba_texto(info), pt))])
            por_grupo = []
            for nombre_g, tipos in GRUPOS.items():
                g = [t.id for t in curriculum.vivos(v.cur, info["nivel"]) if t.tipo in tipos]
                if g:
                    por_grupo.append((nombre_g.capitalize(), "", f'уверенно {sum(v.est[t] == "dominado" for t in g)} из {len(g)}'))
            out += _rows(por_grupo)
            if info["sobre_umbral"]:
                sig = temas.LEVELS[temas.LEVELS.index(info["nivel"]) + 1]
                out.append(f'<p class="hint">Можно переходить на {sig}: {"скажите" if v.vy else "скажи"} об этом в чате</p>')
    out.append("</section>")

    # Дальше: темы в практике и отложенные темы, которые уже в зоне
    practica = [tid for tid, x in v.est.items() if x == "practicando" and v.existe(tid)]
    listos = []
    for x in s["luego"]:
        tid = curriculum.resolve(v.cur, x["tema"])
        if tid and tid not in listos and temas.zona(s, v.cur, tid, p.get("nivel"))[0]:
            listos.append(tid)
    out.append('<section id="ahora"><h2>Дальше</h2>')
    out += _rows([(v.es(v.nombre(t)), html.escape(v.ru(t)), _chip("practicando")) for t in practica])
    out += _rows([(v.es(v.nombre(t)), html.escape(v.ru(t)), '<span class="chip">можно начать</span>') for t in listos])
    if practica or listos:
        out.append(v.di(f"дай упражнения на {v.nombre((practica or listos)[0])}"))
    else:
        out.append('<p class="hint">Тем в практике пока нет</p>')
    out.append("</section>")

    # Занятия за ERRORS_DAYS дней: числа; серия - выше, только пока идет
    ndias = cfg.ERRORS_DAYS
    corte = hoy - timedelta(days=ndias)
    clases = [c for c in s["clases"] if c.get("temas")]   # «запиши слово» и «юнит 5» - не уроки
    ult = _dia(ctx, clases[-1]["t"]).strftime("%d.%m.%Y") if clases else "-"
    # блок упражнений и вопросы к тексту - один resultado; задания лесенки (pl) - проверка уровня, не практика
    bloques = {False: [], True: []}
    for tid, e in s["temas"].items():
        lectura = tid in v.cur and v.cur[tid].tipo == "lectura"
        bloques[lectura] += [r for r in e.get("res") or [] if not r.get("pl")]
    filas = []
    for lectura, nombre in ((False, "Блоков упражнений"), (True, "Текстов")):
        res = bloques[lectura]
        recientes = [r for r in res if _desde(ctx, r["t"], corte)]
        filas += [(f"{nombre} за {ndias} дней", f'зачтено {sum(r["r"] == "ok" for r in recientes)}' if recientes else "",
                   len(recientes)), (f"{nombre} всего", "", len(res))]
    out += ['<section id="clases"><h2>Занятия</h2>', *_rows([
        (f"Уроков за {ndias} дней", "", sum(_desde(ctx, c["t"], corte) for c in clases)),
        ("Всего уроков", "", len(clases)), ("Последний урок", "", ult), *filas,
        (f"Повторений слов за {ndias} дней", "", sum(_desde(ctx, r["t"], corte) for r in memoria.vivas(v.d.vocab["repasos"], reinicio=False)
                                                    if r.get("r") in memoria.RATING))]),   # без упражнений и отмен
        "</section>"]
    return out


def _tab_temas(v: _Vista, mapa) -> list[str]:
    """Папки: уровень, внутри вид темы. Открыт уровень ученика и папки с начатыми темами; начатые выше."""
    luego = {curriculum.resolve(v.cur, x["tema"]) for x in v.s["luego"]}
    orden = {"practicando": 0, "visto": 1, "nuevo": 2, "dominado": 3}
    tipos_vistos = set()
    out = ['<section id="mapa"><h2>Все темы по уровням</h2>',
           '<input type="search" id="buscar-t" class="buscar" placeholder="Найти тему по-испански или по-русски"'
           ' aria-label="Поиск по темам" autocomplete="off">']
    cuerpo = []
    propios = next((rows for lv, rows in mapa if lv == (v.p.get("nivel") or "A1")), [])
    ejemplo = next((nom for est in ("practicando", "visto", "nuevo") for tid, nom in propios if v.est[tid] == est),
                   "presente")   # подсказка - тема, которую ученик сейчас проходит
    for lv, rows in mapa:
        cnt = Counter(v.est[tid] for tid, _ in rows)
        resumen = ", ".join(f"{ESTADO_RU[k]} {cnt[k]}" for k in reversed(temas.ESTADOS))
        abierto = " open" if lv == (v.p.get("nivel") or "A1") else ""
        cuerpo += [f"<details{abierto}><summary>{lv} <span class=\"n\">{resumen}</span>"
                   f'<progress class="mini" max="{len(rows)}" value="{cnt["dominado"]}" aria-hidden="true"></progress></summary>']
        por_tipo = {}
        for tid, nom in rows:
            por_tipo.setdefault(v.cur[tid].tipo if tid in v.cur else "propia", []).append((tid, nom))
        for tipo in [*(t for t in TIPO_RU if t in por_tipo), *(t for t in por_tipo if t not in TIPO_RU)]:
            filas = sorted(por_tipo[tipo], key=lambda x: orden[v.est[x[0]]])   # sorted устойчив: порядок справочника внутри статуса
            tipos_vistos.add(tipo)
            empezado = " open" if abierto and any(v.est[t] in ("visto", "practicando") for t, _ in filas) else ""
            hechas = sum(v.est[t] == "dominado" for t, _ in filas)
            cuerpo.append(f'<details{empezado}><summary>{html.escape(TIPO_RU.get(tipo, tipo))} '
                          f'<span class="n">уверенно {hechas} из {len(filas)}</span></summary>')
            for tid, nom in filas:
                x = v.cur.get(tid)
                q = _q(" ".join([tid, nom, v.ru(tid), *(x.alias if x else ())]))
                chips = _chip(v.est[tid]) + (' <span class="chip">на потом</span>' if tid in luego else "")
                cls = "row nuevo" if v.est[tid] == "nuevo" else "row"
                cuerpo.append(f'<div class="{cls}" data-q="{html.escape(q)}" data-estado="{v.est[tid]}" data-tipo="{html.escape(tipo)}"'
                              f' data-nivel="{lv}">'
                              f'<span class="k">{v.es(nom)}</span><span class="ru">{html.escape(v.ru(tid))}</span>'
                              f'<span class="v">{chips}</span></div>')
            cuerpo.append("</details>")
        cuerpo.append("</details>")
    out += ['<div class="filtros">',
            '<select data-lista="lista-temas" data-k="nivel" aria-label="Уровень"><option value="">Все уровни</option>'
            + "".join(f'<option value="{lv}">{lv}</option>' for lv, _ in mapa) + "</select>",
            '<select data-lista="lista-temas" data-k="estado" aria-label="Статус"><option value="">Все статусы</option>'
            + "".join(f'<option value="{k}">{ESTADO_RU[k]}</option>' for k in reversed(temas.ESTADOS)) + "</select>",
            '<select data-lista="lista-temas" data-k="tipo" aria-label="Вид темы"><option value="">Все виды</option>'
            + "".join(f'<option value="{html.escape(t)}">{html.escape(TIPO_RU.get(t, t))}</option>'
                      for t in [*(t for t in TIPO_RU if t in tipos_vistos), *sorted(tipos_vistos - set(TIPO_RU))]) + "</select>",
            "</div>",
            '<noscript><p class="hint">Поиск и фильтры работают только при включенном JavaScript</p></noscript>',
            '<p class="hint" id="nada-t" role="status" hidden></p>', '<div id="lista-temas">', *cuerpo, "</div>",
            v.di(f"объясни {ejemplo}"), "</section>"]
    return out


def _tab_errores(v: _Vista) -> list[str]:
    ctx, cfg = v.ctx, v.cfg
    ndias = cfg.ERRORS_DAYS
    corte = v.hoy - timedelta(days=ndias)
    recientes = [x for x in v.d.errores if _desde(ctx, x["t"], corte)]
    out = [f'<section id="errores"><h2>Над чем поработать: {ndias} дней</h2>']
    if not recientes:
        return out + ['<p class="hint">Ошибок за это время не записано</p>', "</section>"]
    ahora = Counter(x["sub"] for x in recientes if v.semana(x["t"]))
    antes = Counter(x["sub"] for x in recientes if v.semana(x["t"], 1))
    menos = [(s, antes[s], ahora[s]) for s in antes if ahora[s] < antes[s]]
    if menos:
        out.append('<p class="msg">Меньше, чем неделей раньше: '
                   + ", ".join(f"{html.escape(SUB_RU.get(s, s))}: было {a}, стало {b}" for s, a, b in menos) + "</p>")
    subs = Counter(x["sub"] for x in recientes).most_common()
    tope = subs[0][1]
    out += ["<h3>По видам ошибок</h3>"]
    for sub, k in subs:
        que, bien, mal = SUB_INFO.get(sub, ("", "", ""))
        ru = html.escape(que) + (f' <br>{v.es(bien)}, а не {v.es(mal)}' if bien else "")
        out += _rows([(html.escape(SUB_RU.get(sub, sub)), ru,
                       f'<progress class="mini" max="{tope}" value="{k}" aria-hidden="true"></progress> {k}')])
    out.append(v.di(f"дай упражнения на {SUB_EN.get(subs[0][0], subs[0][0])}"))
    por_tema = {}
    for x in recientes:
        if x.get("tema"):
            por_tema.setdefault(curriculum.canonical(v.cur, x["tema"]), Counter())[x["sub"]] += 1
    top = sorted(((t, c) for t, c in por_tema.items() if v.existe(t)), key=lambda x: -sum(x[1].values()))[:5]
    if top:
        out += ["<h3>Темы, где их больше</h3>", *_rows([
            (v.es(v.nombre(t)), html.escape(", ".join(f"{SUB_RU.get(s, s)} {k}" for s, k in c.most_common())), sum(c.values()))
            for t, c in top])]
    sin = sum(1 for x in recientes if not x.get("tema"))
    if sin:
        out += _rows([("Без темы", "записаны вне блока по теме", sin)])
    if ahora or antes:
        out += ["<h3>Эта неделя и прошлая</h3>", *_rows([
            (html.escape(SUB_RU.get(s, s)), f"неделей раньше {antes[s]}", ahora[s])
            for s in sorted(set(ahora) | set(antes), key=lambda s: -ahora[s] - antes[s])])]
    out.append("</section>")
    return out


RESPUESTA_RU = {"auto": "кнопки на ES-RU, ввод на RU-ES", "botones": "только кнопки", "escribir": "ввод ответа"}
RAPIDOS = (("es:debil", "слабые"), ("es:sanguijuela", "пиявки"), ("es:nueva", "новые"), ("es:hoy", "к повтору сегодня"),
           ("es:pausa", "на паузе"))


def _tab_tarjetas(v: _Vista) -> list[str]:
    """Повтор в панели сервера: оболочка, карточки рисует panel.js по /api/cola."""
    out = ['<section id="tarjetas"><h2>Карточки</h2>']
    if store.is_anki(v.p):
        return out + ['<p class="hint">В режиме Anki слова повторяются в Anki</p>', "</section>"]
    modo = v.p.get("respuesta") or "auto"
    minutos = v.p.get("minutos_dia") or store.PERFIL["minutos_dia"]
    out += ['<div id="repaso" tabindex="-1" aria-label="Повтор карточек">',
            '<p class="hint" id="r-cuenta">Карточки загружаются</p>', '<div id="r-carta"></div>',
            '<p class="hint" id="r-estado" role="status" aria-live="polite"></p>',
            '<div class="acciones" id="r-botones" hidden></div>', "</div>",
            '<noscript><p class="hint">Карточки работают только при включенном JavaScript</p></noscript>',
            '<details id="ajustes"><summary>Настройки повтора</summary><div class="filtros ajustes">',
            '<label>Ответ <select id="aj-respuesta">'
            + "".join(f'<option value="{k}"{" selected" if k == modo else ""}>{t}</option>' for k, t in RESPUESTA_RU.items())
            + "</select></label>",
            f'<label>Минут в день <input type="number" id="aj-minutos" min="5" max="120" step="1" value="{int(minutos)}"></label>',
            '<button type="button" class="btn" id="aj-guardar">Сохранить</button></div>',
            '<div class="filtros"><label><input type="checkbox" id="aj-teclas" checked> Быстрые клавиши: пробел, 1-4, Z</label></div>',
            '<p class="hint" id="aj-estado" role="status"></p></details>', "</section>"]
    return out


def _palabras_servido() -> list[str]:
    """Словарь в панели сервера: поиск и карточка слова через API, список рисует panel.js."""
    return ['<div id="d-lista">',
            '<input type="search" id="d-q" class="buscar" placeholder="Найти слово, перевод или пример"'
            ' aria-label="Поиск по словарю" aria-describedby="d-ayuda" autocomplete="off" spellcheck="false">',
            '<p class="hint" id="d-ayuda">Можно уточнить: tag:verbo, et:marcha3, campo:5, nivel:a2, es:debil, tarjeta:prod,'
            ' orden:debil</p>',
            '<div class="chips" role="group" aria-label="Быстрые фильтры">'
            + "".join(f'<button type="button" class="chip" data-f="{f}" aria-pressed="false">{t}</button>' for f, t in RAPIDOS)
            + "</div>",
            '<p class="hint" id="d-estado" role="status"></p>', '<div id="d-filas"></div>',
            '<div class="acciones"><button type="button" class="btn" id="d-mas" hidden>Показать еще</button></div>', "</div>",
            '<div id="d-ficha" hidden></div>',
            '<noscript><p class="hint">Поиск по словарю работает только при включенном JavaScript</p></noscript>']


def _tab_palabras(v: _Vista, pal, servido: bool = False) -> list[str]:
    e, es, cfg = html.escape, v.es, v.cfg
    dif = {w["id"] for w in lexico.dificiles(v.d, cfg.LAPSOS_DIFICIL)}
    filas = [("Слов в словаре", "", len(pal))]
    grafico = []
    if store.is_anki(v.p):
        filas.append(("Повторение", "", "в Anki"))
    else:
        nuevas = sum(1 for w in pal if memoria.nueva(w))
        filas += [("Новых", "", nuevas), ("В повторении", "", len(pal) - nuevas)]
        duras = sum(1 for w in pal if not memoria.nueva(w) and w["id"] in dif)
        grafico = _dona([("g-nuevo", "новые", nuevas), ("g-practicando", "в повторении", len(pal) - nuevas - duras),
                         ("g-dificil", "трудные", duras)], "Слова", str(len(pal)))
    if dif:
        filas.append(("Трудных", "забываются чаще, чем ожидалось", len(dif)))
    out = ['<section id="palabras"><h2>Словарь</h2>', *grafico, *_rows(filas)]
    if servido:   # числа статичны: после ответов в сессии они устаревают
        out.append('<p class="hint">Числа на момент открытия страницы</p>')
    if pal and servido:
        out += _palabras_servido()
    elif pal:
        todas = len(pal)
        if todas > LISTA_MAX:   # новые слова: большой словарь не тормозит файл панели
            nuevas_ids = set(sorted((w["id"] for w in pal), reverse=True)[:LISTA_MAX])
            pal = [w for w in pal if w["id"] in nuevas_ids]
        lista = []
        for w in pal:
            ej = w.get("ejemplos") or []
            ej = f' <br><span lang="es">{e(_ejemplo(ej[0], w))}</span>' if ej else ""
            tw = [t for t in w.get("tags") or [] if t in lexico.CERRADAS]
            val = ('<span class="chip">трудное</span> ' if w["id"] in dif else "") + \
                  (f'<span class="tags">{e(" ".join(tw))}</span>' if tw else "")
            lista.append(f'<div class="row" data-campo="{_campo(w) or ""}" data-tags="{e(" ".join(tw))}"'
                         f' data-dificil="{int(w["id"] in dif)}"><span class="k">{es(w["es"])}</span>'
                         f'<span class="ru">{e(", ".join(w["ru"]))}{ej}</span><span class="v">{val}</span></div>')
        campos = sorted({c for w in pal if (c := _campo(w))})
        tags = [t for t in lexico.CERRADAS if any(t in (w.get("tags") or []) for w in pal)]
        filtros = []
        if campos:
            filtros.append('<select id="f-campo" data-lista="lista" data-k="campo" aria-label="Тема"><option value="">Все темы</option>'
                           + "".join(f'<option value="{e(str(c))}" lang="es">{e(lexico.nombre(c))}</option>' for c in campos)
                           + "</select>")
        if tags:
            filtros.append('<select id="f-tag" data-lista="lista" data-k="tags" data-m="has" aria-label="Тег"><option value="">Все теги</option>'
                           + "".join(f'<option value="{e(t)}">{e(t)}</option>' for t in tags) + "</select>")
        if dif:
            filtros.append('<label><input type="checkbox" id="f-dificil" data-lista="lista" data-k="dificil" data-m="check">'
                           " только трудные</label>")
        out += ['<input type="search" id="buscar" class="buscar" placeholder="Найти слово, перевод или пример"'
                ' aria-label="Поиск по словарю" autocomplete="off">',
                '<noscript><p class="hint">Поиск и фильтры работают только при включенном JavaScript</p></noscript>',
                *([f'<div class="filtros">{"".join(filtros)}</div>'] if filtros else []),
                '<p class="hint" id="nada" role="status" hidden></p>', '<div id="lista">', *lista, "</div>"]
        if todas > LISTA_MAX:
            out.append(f'<p class="hint">Здесь {LISTA_MAX} новых слов из {todas}. Весь словарь с поиском - в панели,'
                       f' которую открывает репетитор: {"скажите" if v.vy else "скажи"} ему «открой панель»</p>')
        if dif:
            out.append(v.di("повторим трудные слова"))
    else:
        out.append('<p class="hint">Слов пока нет: они появятся после уроков или по просьбе «запиши слово»</p>')
    out.append("</section>")
    return out


def dashboard_html(ctx, d, cur, mapa=None, pal=None, servido: bool = False) -> str:
    """servido - страница сервера панели: CSS и JS отдельными адресами (CSP без inline), в файле - внутри страницы."""
    e = html.escape
    v = _Vista(ctx, d, cur)
    p = v.p
    when = ctx.clock().astimezone(ctx.tz).strftime("%d.%m.%Y %H:%M")
    pal = pal or _orden(d)
    out = ["<!DOCTYPE html>", f"<!-- {WARNING} -->", '<html lang="ru">', "<head>", '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           '<meta name="color-scheme" content="dark light">',
           f"<title>{e(p.get('nombre') or 'Прогресс')}</title>",
           '<link rel="stylesheet" href="/static/panel.css">' if servido else f"<style>\n{CSS}\n</style>", "</head>", "<body>", "<main>", "<header>",
           f"<h1>{e(p.get('nombre') or 'Прогресс')}</h1>", f'<p class="meta">Обновлено {when}</p>']
    if p.get("objetivos"):
        out.append(f'<p class="meta">Цели: {e(", ".join(OBJ_RU.get(o, o) for o in p["objetivos"]))}</p>')
    if not _dias_activos(ctx, d):
        out.append(f'<p class="intro">Здесь будет {"ваш" if v.vy else "твой"} прогресс: что повторить сегодня, темы по уровням, '
                   f'частые ошибки и словарь. Пока занятий не было - {"скажите" if v.vy else "скажи"} репетитору «hola».</p>')
    out.append("</header>")
    # radio стоят до .tabs и панелей: на этом держится селектор ~
    tabs = TABS_SERVIDO if servido else TABS
    out += [f'<input type="radio" name="tab" id="tab-{k}" class="tab-in"{" checked" if i == 0 else ""}>' for i, (k, _) in enumerate(tabs)]
    nombres = {k: t for k, t in tabs} | {"palabras": f"Словарь {len(d.vocab['palabras'])}"}
    out.append('<nav class="tabs">' + "".join(f'<label for="tab-{k}">{nombres[k]}</label>' for k, _ in tabs) + "</nav>")
    paneles = {"hoy": lambda: _tab_hoy(v), "tarjetas": lambda: _tab_tarjetas(v),
               "temas": lambda: _tab_temas(v, mapa or _mapa(d.state, cur)), "errores": lambda: _tab_errores(v),
               "palabras": lambda: _tab_palabras(v, pal, servido)}
    for k, _ in tabs:
        out += [f'<div id="p-{k}" class="panel">', *paneles[k](), "</div>"]
    out += ['<script src="/static/panel.js"></script>' if servido else f"<script>\n{JS}\n</script>", "</main>", "</body>", "</html>"]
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
        if sys.platform == "win32":
            os.startfile(path)
            return True
        if sys.platform == "darwin":
            return subprocess.run(["open", str(path)], capture_output=True).returncode == 0
        # xdg-open бывает родителем браузера: ожидание его вывода висело бы до закрытия окна
        p = subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        try:   # быстрый выход - ответ xdg-open (нет браузера, нет экрана); дольше - он и есть открытая программа
            return p.wait(timeout=2) == 0
        except subprocess.TimeoutExpired:
            return True
    except OSError:
        return False


def cmd_panel(ctx, args, _stdin):
    """Панель с карточками через локальный сервер; сервер не поднялся - статичная панель и строка с причиной."""
    from tutorlib import servidor   # здесь: servidor импортирует render
    destino = servidor.validar_ir(getattr(args, "ir", None))
    store.load(ctx)   # отказ 11/12 до замка запуска и servidor.json: при отказе ничего не создано
    try:
        url = servidor.url_panel(ctx, destino)
    except servidor.Fallo as e:
        with store.locked(ctx):
            render_all(ctx, store.load(ctx))
        ok = abrir(ctx.root / "dashboard.html")
        print(f"Карточки в панели не запустились: {e.line}. "
              + ("Открыта панель без карточек; " if ok else "Открой dashboard.html в папке занятий; ")
              + "повтори «открой панель», а если не поможет - напиши «диагностика».", file=ctx.out)
        return 0
    if servidor.navegador(url):
        print(f"Панель открыта в браузере. Если окно не появилось, открой ссылку: {url}", file=ctx.out)
    else:
        print(f"Браузер не открылся: открой ссылку на панель: {url}", file=ctx.out)
    return 0


def _bloque(ctx, _d) -> None:
    bloque.ensure_for(ctx)


store.after_commit.extend([render_all, _bloque])
def _setup_panel(sub):
    p = sub.add_parser("panel")
    p.add_argument("--ir", default=None)
    p.set_defaults(_func=cmd_panel)


cli.register("panel", _setup_panel)
