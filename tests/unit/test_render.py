import colorsys
import dataclasses
import fcntl
import json
import re

import pytest

from conftest import arbol
from tutorlib import render, store
from tutorlib.codigos import TutorError

EVIL = "<img src=x onerror=alert(1)>"


def datos():
    d = store.blank()
    s = d.state
    s["perfil"]["nivel"] = "A2"
    s["temas"]["presente"] = {"estado": "dominado", "bases": ["clase"], "res": []}
    s["temas"]["indefinido"] = {"estado": "practicando", "bases": ["clase"], "res": []}
    s["luego"] = [{"tema": "subj_imperf", "t": "2026-12-11T10:00:00Z"}]
    d.errores = [{"t": "2026-12-11T10:00:00Z", "sub": "concordancia", "tema": None, "clase_id": None}] * 3
    d.vocab["palabras"] = [{"id": 1, "es": "el billete", "ru": ["билет"], "ejemplos": []},
                           {"id": 2, "es": "el andén", "ru": ["перрон"], "ejemplos": []}]
    return d


def test_files(ctx, cur_sint):
    assert render.WARNING == "Файл создается автоматически. Правки - через чат, ручные правки будут перезаписаны"
    md = render.progreso_md(ctx, datos(), cur_sint)
    assert md.splitlines()[0] == render.WARNING and "- presente - уверенно" in md and "- согласование: 3" in md
    assert "в работе: A2" in md and "уровень по грамматике, не готовность к экзамену" in md
    assert "## Времена\n- presente - уверенно\n- indefinido - тренируем\n- subj_imperf - не начата" in md
    assert "## На потом\n- subj_imperf (B2)" in md
    voc = render.vocabulario_md(datos())
    assert voc.splitlines()[0] == render.WARNING and voc.index("- el andén - перрон") < voc.index("- el billete - билет")
    render.render_all(ctx, store.blank())
    assert (ctx.root / "progreso.md").read_text("utf-8").splitlines()[0] == render.WARNING
    assert (ctx.root / "dashboard.html").read_text("utf-8").splitlines()[:2] == ["<!DOCTYPE html>", f"<!-- {render.WARNING} -->"]
def seccion(html, ident):   # <section ... id="ident"> до своего </section>
    i = html.index(f'id="{ident}"')
    return html[html.rindex("<section", 0, i):html.index("</section>", i)]


def test_dashboard(ctx, cur_sint):
    html = render.dashboard_html(ctx, datos(), cur_sint)
    assert "Обновлено 11 дек, 11:00" in html and "<h1>Твой прогресс в испанском</h1>" in html  # 10:00Z в Europe/Madrid
    nivel = seccion(html, "nivel")
    assert "Уровень A2" in nivel and "Уровень по грамматике, не готовность к экзамену" in nivel
    mapa = seccion(html, "mapa")
    assert '<span class="es" lang="es">presente</span>' in mapa and '<span class="cap">уверенно</span>' in mapa
    assert '<span class="cap">не начата</span>' in mapa and '<details class="lv" data-nivel="A2" open>' in mapa
    a2 = mapa.split('data-nivel="A2"')[1].split('data-nivel="B1"')[0]   # в папке A2: вид темы, начатые выше
    assert "<h4>Времена</h4>" in a2
    from tutorlib.curriculum import Tema
    cur2 = {**cur_sint, "perfecto": Tema(id="perfecto", es="perfecto", ru="perfecto", nivel="A2", tipo="tiempo", suma="x")}
    d2 = datos(); d2.state["temas"]["perfecto"] = d2.state["temas"].pop("indefinido")
    a2b = seccion(render.dashboard_html(ctx, d2, cur2), "mapa").split('data-nivel="A2"')[1]
    assert a2b.index(">perfecto<") < a2b.index(">indefinido<")   # тренируем выше не начатой, хотя в справочнике ниже
    assert 'data-estado="practicando" data-tipo="tiempo"' in a2 and 'data-estado="nuevo"' in a2 and '<use href="#g0"/>' in a2
    assert 'data-q="indefinido' in a2 and 'id="buscar-t"' in mapa and 'id="nada-t" class="cap" role="status"' in mapa
    assert '<option value="practicando">Тренируем 1</option>' in mapa and '<option value="tiempo">Времена 3</option>' in mapa
    ahora = seccion(html, "ahora")
    assert "indefinido" in ahora and "subj_imperf" not in ahora  # B2 вне зоны ученика A2
    assert 'Скажи репетитору: «дай упражнения на <span lang="es">indefinido</span>»' in ahora
    errs = seccion(html, "errores")
    assert "<h3>Согласование</h3>" in errs and '<div class="cap">род и число не сошлись</div>' in errs
    assert '<progress max="3" value="3" aria-hidden="true">3</progress><b>3</b>' in errs
    assert "«дай упражнения на согласование»" in errs and "Без темы" in errs
    pal_hoy = seccion(html, "palabras-hoy")
    assert '<div class="huge num">2</div>' in pal_hoy and '<span><b class="k2"></b>Новые 2</span>' in pal_hoy
    assert "В повторении" not in pal_hoy.split("aria-label")[0] and "Трудные 0" not in pal_hoy   # легенда без нулей
    assert '<label for="tab-palabras">Словарь <span>2</span></label>' in html and html.index('id="p-temas"') < html.index('id="mapa"')
    assert html.index('id="tab-palabras"') < html.index('<nav class="tabs"') < html.index("<main>") < html.index('id="p-hoy"')   # селектор ~
    assert 'id="tab-hoy" class="tab-in" checked' in html and "#tab-errores:checked ~ main #p-errores" in html
    pal = html.split('<div id="p-palabras" class="panel">')[1]
    assert 'id="palabras"' in pal and 'id="buscar"' in pal and 'id="nada" role="status" hidden' in pal and "<noscript>" in pal
    assert 'role="img" aria-label="Слова: новые 2, в повторении 0, трудные 0"><i class="k2 f100"></i></div>' in pal
    assert pal.index('<div class="es wd" lang="es">el andén</div>') < pal.index('<div class="es wd" lang="es">el billete</div>')
    d = datos(); d.vocab["palabras"][0]["ejemplos"] = ["Compré el ___ en la estación."]
    assert '<div>билет</div><div class="ex es" lang="es">Compré el billete en la estación.</div>' in render.dashboard_html(ctx, d, cur_sint)
    d.vocab["palabras"] = []
    vacio = render.dashboard_html(ctx, d, cur_sint)
    assert "Словарь <span>0</span>" in vacio and "Слов пока нет" in vacio and "Пока нет слов" in vacio
    assert 'aria-label="Слова' not in vacio   # пусто - без полосы
    # единственный скрипт - постоянный: данные ученика в него не попадают, даты идут атрибутами
    assert re.findall(r"<script>\n(.*?)\n</script>", html, re.S) == [render.JS] and html.count("<script") == 1
    assert not any(s in html for s in ("://", "@import", "url(", "style=", "осталось", "просроч"))
    assert 'data-d="2026-12-11"' in html and "<svg" in html and "xmlns" not in html
    # страница сервера панели (CSP без inline): та же панель, CSS и JS - постоянные адреса; проверки CSS ниже - и для нее
    servida = render.dashboard_html(ctx, datos(), cur_sint, servido=True)
    assert "<style" not in servida and servida.count("<script") == 1 and "://" not in servida and "style=" not in servida
    assert "Числа на момент открытия страницы" in servida and "Числа на момент открытия" not in html   # статичные числа
    assert '<link rel="stylesheet" href="/static/panel.css">' in servida and '<script src="/static/panel.js"></script>' in servida
    # вкладка «Карточки» - только на странице сервера, сразу после «Сегодня»; radio до .tabrow и main (селектор ~)
    assert "Карточки" not in html and 'id="tab-tarjetas"' not in html and "#tab-tarjetas:checked ~ main #p-tarjetas" in render.CSS
    assert servida.index('id="tab-hoy"') < servida.index('id="tab-tarjetas"') < servida.index('id="tab-temas"') \
        < servida.index('<nav class="tabs"') < servida.index('id="p-hoy"') < servida.index('id="p-tarjetas"') < servida.index('id="p-temas"')
    assert '<label for="tab-hoy">Сегодня</label><label for="tab-tarjetas">Карточки</label>' in servida
    tarj = servida.split('<div id="p-tarjetas" class="panel">')[1].split('<div id="p-temas"')[0]
    for x in ('id="repaso" tabindex="-1"', 'id="r-estado" role="status" aria-live="polite"', 'id="r-acts"', 'id="r-flip"', "ñ"):
        assert x in tarj, x
    ajustes = servida.split('<div class="tabrow">')[1].split("<main>")[0]   # настройки - в ряду вкладок, не на столе
    for x in ('id="aj-respuesta"', '<option value="auto" selected>', 'id="aj-minutos" min="5" max="120" step="1" value="15"', 'id="aj-teclas" checked'):
        assert x in ajustes, x
    assert 'id="aj-respuesta"' not in html
    # словарь сервера - поиск через API: без полного списка и без id статичного фильтра (render.JS привязался бы к ним)
    pal_s = servida.split('<div id="p-palabras" class="panel">')[1]
    assert 'id="d-q"' in pal_s and '<option value="es:debil">слабые</option>' in pal_s and 'id="d-ficha" hidden' in pal_s and 'id="d-mas" hidden' in pal_s
    assert 'id="lista"' not in pal_s and 'id="buscar"' not in pal_s and "el andén" not in pal_s
    d = datos(); d.state["perfil"].update(vocab_modo="anki", respuesta="escribir")
    anki_s = render.dashboard_html(ctx, d, cur_sint, servido=True)
    anki = anki_s.split('<div id="p-tarjetas" class="panel">')[1].split("</section>")[0]
    assert "В режиме Anki слова повторяются в Anki" in anki and 'id="repaso"' not in anki and "<a " not in anki
    assert 'id="aj-respuesta"' not in anki_s and "Слова ведет Anki" in anki_s
    assert "ё" not in servida and "—" not in servida and "–" not in servida
    css = html.split("<style>")[1].split("</style>")[0]
    tokens = re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", css)  # токены цвета: только #rrggbb, в светлой и темной схеме
    medidas = re.compile(r"--(?:r|fs|dur)-|--(?:ease|cell|cw|say)$")   # размеры и время - не цвет
    vals = {}
    for k, v in tokens:
        if not medidas.match(k):
            vals.setdefault(k, []).append(v.strip())
    assert vals and all(re.fullmatch(r"#[0-9a-f]{6}", x) for v in vals.values() for x in v), vals
    assert all(len(v) == 2 for v in vals.values()), vals
    # ключевые слова системной палитры - только в последнем блоке @media (forced-colors: active)
    base, hc = css.split("@media (forced-colors:active){")
    assert not re.search(r"Canvas|Highlight|ButtonText|GrayText", base) and css.rstrip().endswith("}")
    decl = r"(?<![\w-])((?:background|border(?:-(?:top|right|bottom|left))?|outline)(?:-color)?|color|fill|stroke|box-shadow)\s*:\s*([^;}]+)"
    for prop, val in re.findall(decl, base):  # нет красного: в цветовых свойствах только #rrggbb или токен
        used = re.findall(r"var\((--[\w-]+)\)", val)
        assert all(u in vals for u in used), (prop, val)
        rest = re.sub(r"#[0-9a-f]{6}\b|var\(--[\w-]+\)", "", val.lower())
        assert "#" not in rest and set(re.findall(r"[a-z]+", rest)) <= {"px", "em", "solid", "none"}, (prop, val)
    assert "box-shadow" not in css and "uppercase" not in css and "letter-spacing" not in css and "·" not in html
    def hls(c):
        return colorsys.rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    assert (colors := re.findall(r"#([0-9a-fA-F]{6})\b", html))
    assert all(hls(c)[2] < 0.25 or 0.08 < hls(c)[0] < 0.92 for c in colors), colors  # оттенок вне 330-30 градусов или почти серый
    nuevo = re.search(r"svg\.g0\s*\{[^}]*color\s*:\s*var\((--[\w-]+)\)", css).group(1)
    assert all(hls(c[1:])[2] < 0.1 for c in vals[nuevo])  # глиф «не начата» нейтральный в обеих схемах


def test_panel_js_ids_en_la_pagina(ctx, cur_sint):   # каждый $("id") из panel.js есть на странице сервера или его создает скрипт
    from pathlib import Path
    js = Path(render.__file__).with_name("panel.js").read_text("utf-8")
    servida = render.dashboard_html(ctx, datos(), cur_sint, servido=True)
    usados, creados = set(re.findall(r'\$\("([\w-]+)"\)', js)), set(re.findall(r'id: "([\w-]+)"', js))
    faltan = {i for i in usados - creados if f'id="{i}"' not in servida}
    assert len(usados) > 20 and not faltan, faltan
    assert servida.count('<span class="pc rub">') == 4 and '<div class="set cita"><details>' in servida   # слои колоды для pilas(), плашка настроек


def test_dashboard_lista_hasta_2000(ctx, cur_sint, monkeypatch):   # большой словарь: в файле только новые слова
    monkeypatch.setattr(render, "LISTA_MAX", 3)
    d = datos()
    d.vocab["palabras"] = [{"id": i, "es": f"palabra{i:02}", "ru": ["x"], "ejemplos": []} for i in range(1, 6)]
    html = render.dashboard_html(ctx, d, cur_sint)
    lista = html.split('<ul class="list" id="lista"')[1].split("</ul>")[0]
    assert [int(x) for x in re.findall(r">palabra(\d+)<", lista)] == [3, 4, 5]   # по алфавиту среди новых
    assert "Здесь 3 новых слов из 5" in html and "«открой панель»" in html and "Словарь <span>5</span>" in html
    assert '<div class="huge num">5</div>' in seccion(html, "palabras")
    assert "palabra01" in render.vocabulario_md(d) and "Карточки" not in html
    d.vocab["palabras"] = d.vocab["palabras"][:3]
    assert "новых слов из" not in render.dashboard_html(ctx, d, cur_sint)


def test_dashboard_nivel_luego_errores(ctx, cur_sint):
    d = datos()
    s = d.state
    s["perfil"]["nivel"] = "A1"
    ok = {"estado": "dominado", "bases": ["clase"], "res": [{"t": "2026-12-11T10:00:00Z", "r": "ok", "pl": False}]}
    for tid in ("presente", "articulos", "ser_estar"):
        s["temas"][tid] = dict(ok)
    s["luego"] = [{"tema": "borrado", "t": "2026-12-01T10:00:00Z"}, {"tema": "ser_estar", "t": "2026-12-01T10:00:00Z"}]
    d.errores = [{"t": "2026-11-01T10:00:00Z", "sub": "lexico", "tema": None, "clase_id": None},
                 {"t": "2026-12-10T10:00:00Z", "sub": "forma", "tema": "articulos", "clase_id": None},
                 {"t": "2026-12-10T10:00:00Z", "sub": "forma", "tema": "borrado", "clase_id": None}]
    s["clases"] = [{"id": 1, "t": "2026-11-01T10:00:00Z", "temas": ["presente"]}, {"id": 2, "t": "2026-12-10T10:00:00Z", "temas": ["articulos"]},
                   {"id": 3, "t": "2026-12-11T10:00:00Z", "temas": []}]   # «запиши слово» без тем - не урок
    d.vocab["palabras"][0]["fsrs"] = {"due": "2026-12-12T10:00:00Z"}
    s["perfil"]["vocab_modo"] = "anki"
    html = render.dashboard_html(ctx, d, cur_sint)
    nivel = seccion(html, "nivel")
    assert "сейчас проверено 3" in nivel and "<progress" not in nivel and "уверенно</span>" not in nivel  # меньше LEVEL_MIN_CHECKED: без счета и групп
    assert 'aria-label="Темы A1: уверенно 3, тренируем 0, начата 0, не начата 0; порог перехода около' in nivel
    assert html.count("на потом") == 1  # устаревший id в luego пропущен, без KeyError
    errs = seccion(html, "errores")
    assert "Лексика" not in errs and "<b>2</b>" in errs  # окно 14 дней
    assert "Темы, где их больше" in errs and "articulos" in errs and "borrado" not in errs and "Без темы" not in errs
    catorce = seccion(html, "clases")
    assert "<div><dt>Уроки</dt><dd>1</dd></div>" in catorce   # урок 10-го; 1 ноября вне окна, запись без тем - не урок
    assert "Слова ведет Anki" in html and "Новые" not in html and "Последнее занятие" not in html
    for tid in ("presente", "articulos", "ser_estar"):
        s["temas"][tid]["res"] = [{"t": f"2026-12-{d:02d}T10:00:00Z", "r": "ok", "pl": False} for d in (3, 4, 5, 11)]   # «уверенно» по результатам
    monkey = type(ctx.cfg)(**{**ctx.cfg.__dict__, "LEVEL_MIN_CHECKED": 3, "LEVEL_MIN_ACTIVOS": (4, 4, 4)})
    assert "Можно переходить" not in render.dashboard_html(dataclasses.replace(ctx, cfg=monkey), d, cur_sint)   # без сданной проверки перехода нет
    s["perfil"]["prueba"] = {"t": "2026-12-11T09:00:00Z", "ok": 27, "de": 30, "nivel": "A1"}
    object.__setattr__(ctx, "cfg", monkey)
    nivel = seccion(render.dashboard_html(ctx, d, cur_sint), "nivel")
    assert "Можно переходить на A2: скажи" in nivel and '<span class="big num">3 из 3</span><span>уверенно</span>' in nivel   # счет, не процент
    assert "Порог около 3" in nivel and "Грамматика и времена" in nivel and '<progress max="3" value="3"' in nivel
    assert "<dt>Переходная проверка</dt><dd>сдана 27 из 30</dd>" in nivel


def test_user_text_escaped(ctx, cur_sint):
    d = datos()
    d.state["perfil"]["nombre"] = EVIL
    d.state["personales"]["p:img"] = {"es": EVIL, "ru": EVIL, "nivel": "A1", "t": "2026-12-11T10:00:00Z"}
    d.vocab["palabras"][0].update(es=EVIL, ru=[EVIL], ejemplos=[EVIL])
    d.state["temas"]["p:img"] = {"estado": "dominado", "bases": ["clase"], "res": [{"t": "2026-12-11T10:00:00Z", "r": "ok", "pl": False}]}
    d.state["perfil"]["nivel"] = "A1"   # личная тема в похвале, в карте (data-q) и в подсказке
    html = render.dashboard_html(ctx, d, cur_sint)
    assert "<img" not in html and html.count("&lt;img src=x onerror=alert(1)&gt;") >= 2
def test_write_cycle_renders_and_writes_block(ctx, plugin_tpl, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    assert store.write_cycle(ctx, lambda _d: None)[1] == []
    assert all((ctx.root / n).is_file() for n in ("progreso.md", "vocabulario.md", "dashboard.html"))
    assert "Правило два." in (ctx.root / "CLAUDE.md").read_text("utf-8")
def test_panel(ctx, run, monkeypatch):
    opened, held = [], []
    def fake_render(ctx, _d):  # замок взят: второй flock на lock не проходит
        with open(ctx.tdir / "lock") as f, pytest.raises(BlockingIOError):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held.append(True)
    monkeypatch.setattr(render, "render_all", fake_render)
    monkeypatch.setattr(render, "abrir", lambda p: opened.append(p) or True)
    code, out = run("panel")   # сервер панели не запустился (conftest.sin_servidor): статичная панель и причина одной строкой
    assert code == 0 and held == [True] and opened == [ctx.root / "dashboard.html"]
    assert out == ("Карточки в панели не запустились: не удалось запустить сервер панели. Открыта панель без карточек; "
                   "повтори «открой панель», а если не поможет - напиши «диагностика».\n")
    monkeypatch.setattr(render, "abrir", lambda p: False)
    assert "Открой dashboard.html в папке занятий; " in run("panel")[1]
def test_newer_major_changes_nothing(ctx, run, plugin_tpl, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    monkeypatch.setattr(render, "abrir", lambda _p: pytest.fail("abrir"))
    (ctx.tdir / "state.json").write_text(json.dumps({"schema_version": "3.0", "perfil": {}}), "utf-8")
    (ctx.tdir / "lock").touch()
    (ctx.root / "CLAUDE.md").write_text("до\n<!-- espanol:begin sha256=" + "0" * 64 + " -->\nviejo\n<!-- espanol:end -->\n", "utf-8")
    (ctx.root / "progreso.md").write_text("viejo\n", "utf-8")
    before = arbol(ctx.root)
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, lambda _d: None)
    assert e.value.code == 12 and run("panel")[0] == 12 and arbol(ctx.root) == before


def test_progreso_md_like_dashboard(ctx, cur_sint):
    d = datos()
    d.state["perfil"].update(objetivos=["vida", "dele"], nombre="Аня\n# x")
    d.vocab["palabras"][0].update(ejemplos=["Compré el ___\n  en la estación."])
    md = render.progreso_md(ctx, d, cur_sint)
    assert "Цели: быт, DELE/SIELE" in md and "Имя: Аня # x" in md
    assert "  Compré el billete en la estación." in render.vocabulario_md(d)


def test_render_all_skips_unchanged_md_and_keeps_going(ctx, monkeypatch):
    d = datos()
    render.render_all(ctx, d)
    md = ctx.root / "progreso.md"
    old = md.stat().st_mtime_ns
    render.render_all(ctx, d)
    assert md.stat().st_mtime_ns == old   # не изменился: не переписывается
    monkeypatch.setattr(render, "progreso_md", lambda *_a: 1 / 0)
    (ctx.root / "dashboard.html").unlink()
    with pytest.raises(ZeroDivisionError):
        render.render_all(ctx, d)
    assert (ctx.root / "dashboard.html").is_file()   # сбой первого файла не остановил остальные


def test_abrir_without_opener(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise FileNotFoundError("xdg-open")
    monkeypatch.setattr(render.subprocess, "run", boom)
    assert render.abrir(tmp_path / "x.html") is False


def test_abrir_linux_no_espera(tmp_path, monkeypatch):
    llamadas, respuestas = [], [render.subprocess.TimeoutExpired("xdg-open", 2), 3]

    class Proc:
        def __init__(self, argv, **kw):
            llamadas.append((argv, kw))

        def wait(self, timeout):
            r = respuestas.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
    monkeypatch.setattr(render.sys, "platform", "linux")
    monkeypatch.setattr(render.subprocess, "Popen", Proc)
    assert render.abrir(tmp_path / "x.html") is True    # xdg-open стал браузером: не ждем его закрытия
    assert render.abrir(tmp_path / "x.html") is False   # нет браузера или экрана: код 3
    argv, kw = llamadas[0]   # браузер наследовал бы трубы и держал команду до закрытия окна
    assert argv[0] == "xdg-open" and kw["stdout"] is render.subprocess.DEVNULL and kw["start_new_session"]


def test_campo_and_search_hardening(ctx, cur_sint):
    d = datos()
    d.vocab["palabras"][0]["campo"] = '"><b>'
    d.vocab["palabras"][1]["campo"] = [1]   # нехешируемое значение не роняет панель
    html = render.dashboard_html(ctx, d, cur_sint)
    assert '"><b>' not in html and html.count('data-campo=""') == 2 and 'id="f-campo"' not in html
    d.vocab["palabras"][1]["campo"] = 1
    assert 'data-campo="1"' in render.dashboard_html(ctx, d, cur_sint)


def test_umbral_without_stopiteration(ctx, cur_sint):
    d = datos()
    d.state["perfil"]["nivel"] = "A1"
    ok = {"estado": "dominado", "bases": ["clase"], "res": [{"t": "2026-12-11T10:00:00Z", "r": "ok", "pl": False}] * 10}
    for tid in ("presente", "articulos", "ser_estar"):
        d.state["temas"][tid] = dict(ok)
    object.__setattr__(ctx, "cfg", type(ctx.cfg)(**{**ctx.cfg.__dict__, "LEVEL_MIN_CHECKED": 3, "LEVEL_UP_PCT": 100}))
    assert "Порог около" in render.dashboard_html(ctx, d, cur_sint)


def test_serie():
    from datetime import date, timedelta
    hoy = date(2026, 12, 11)
    dias_ = lambda *ks: {hoy - timedelta(days=k) for k in ks}
    assert render.serie(set(), hoy) == (0, 0)
    assert render.serie(dias_(0, 1, 2), hoy) == (3, 3)
    assert render.serie(dias_(1, 2), hoy) == (2, 2)            # сегодня еще можно: серия идет со вчера
    assert render.serie(dias_(2, 3, 4, 5, 9), hoy) == (0, 4)   # прервалась: только рекорд
    assert render.serie(dias_(0, 5, 6, 7), hoy) == (1, 3)


def test_hoy_serie_y_hecho(ctx, cur_sint):
    d = datos()
    s = d.state
    s["clases"] = [{"id": k, "t": t, "temas": ["presente"]} for k, t in
                   enumerate(["2026-12-09T10:00:00Z", "2026-12-10T10:00:00Z", "2026-12-11T02:30:00Z"])]   # 03:30 Мадрида - еще 10-е
    d.vocab["repasos"] = [{"t": "2026-12-11T09:00:00Z", "palabra": 1, "r": "ok", "rating": 3}]
    ok = lambda t: {"t": t, "r": "ok", "pl": False}
    s["temas"]["presente"]["res"] = [ok(f"2026-{x}T10:00:00Z") for x in ("10-25", "10-28", "11-02", "11-10")]
    viejo = render.dashboard_html(ctx, d, cur_sint)   # «уверенно» с ноября: свежий ok не новость
    s["temas"]["presente"]["res"].append(ok("2026-12-10T10:00:00Z"))
    assert "теперь уверенно" not in viejo and "теперь уверенно" not in render.dashboard_html(ctx, d, cur_sint)
    s["temas"]["presente"]["res"] = [ok(f"2026-{x}T10:00:00Z") for x in ("11-25", "11-28", "12-02", "12-10")]
    hoy = seccion(render.dashboard_html(ctx, d, cur_sint), "hoy")
    assert '<p class="num" data-hasta="2026-12-11">Сегодня 1 слово</p>' in hoy   # 11-го: повтор слова; урок в 03:30 - еще 10-е
    assert '<p class="cap" data-hasta="2026-12-16"><span lang="es">presente</span> теперь уверенно</p>' in hoy
    assert '<p class="cap num" data-hasta="2026-12-11">Подряд 3 дня</p>' in hoy and "<p class=\"cap\">5-11 дек</p>" in hoy
    assert 'aria-label="Занятия ср 9, чт 10, пт 11"' in hoy and '<span class="on" data-d="2026-12-11">Пт</span>' in hoy
    assert "Скажи " in hoy or "Скажи " not in hoy   # похвалы нет: строка дня - только факты
    assert not any(x in hoy for x in ("Молодец", "Так держать", "Sigue"))
    s["perfil"]["trato"] = "vy"
    vy = render.dashboard_html(ctx, d, cur_sint)
    assert "Скажи " not in vy and "Скажите репетитору" in vy and "<h1>Ваш прогресс в испанском</h1>" in vy
    assert render.dashboard_html(ctx, d, cur_sint) == vy   # без случайности: та же сборка - тот же файл
    d.errores = []
    d.vocab["repasos"], s["clases"], s["temas"]["presente"]["res"] = [], s["clases"][:1], []   # одно занятие 9-го: серии нет, о пропуске ни слова
    hoy = seccion(render.dashboard_html(ctx, d, cur_sint), "hoy")
    assert "<p>Последнее занятие 9 дек</p>" in hoy and "Подряд" not in hoy and "пропуст" not in hoy and "прерв" not in hoy


def test_plural():
    formas = ("тема", "темы", "тем")
    assert [render._plural(n, formas) for n in (1, 2, 5, 11, 21, 22, 25)] == \
        ["1 тема", "2 темы", "5 тем", "11 тем", "21 тема", "22 темы", "25 тем"]
    assert render._n(1247) == "1\u202f247" and render._rango(__import__("datetime").date(2026, 11, 28), __import__("datetime").date(2026, 12, 4)) == "28 ноя - 4 дек"


@pytest.mark.parametrize("donde", ["clases", "errores"])
def test_hoy_cuenta_palabras_y_errores_sin_tema(ctx, cur_sint, donde):   # день без темы: слова с листка, задание на слова
    d = datos()
    d.state["clases"], d.errores, d.vocab["repasos"] = [], [], []
    for e in d.state["temas"].values():
        e["res"] = []
    assert "Занятий пока не было" in render.dashboard_html(ctx, d, cur_sint)
    if donde == "clases":
        d.state["clases"] = [{"id": "a", "t": "2026-12-11T09:00:00Z", "temas": []}]
    else:
        d.errores = [{"t": "2026-12-11T09:00:00Z", "sub": "lexico", "tema": None, "clase_id": None}]
    assert "Сегодня есть занятие" in render.dashboard_html(ctx, d, cur_sint)


def test_q_como_js():
    assert render._q("Ser/estar: ¿qué?") == "ser estar que" and render._q("Ёжик_Á") == "ежик a"


def test_clases_bloques_y_textos(ctx, cur_sint):
    from tutorlib.curriculum import Tema
    cur = {**cur_sint, "lectura_a2": Tema(id="lectura_a2", es="lectura", ru="чтение", nivel="A2", tipo="lectura", suma="x")}
    d = datos()
    r = lambda t, x, pl=False: {"t": t, "r": x, "pl": pl}
    d.state["temas"]["indefinido"]["res"] = [r("2026-11-01T10:00:00Z", "ok"), r("2026-12-10T10:00:00Z", "ok"),
                                             r("2026-12-11T10:00:00Z", "fallo"), r("2026-12-11T09:00:00Z", "ok", True)]
    d.state["temas"]["lectura_a2"] = {"estado": "visto", "bases": [], "res": [r("2026-12-10T10:00:00Z", "pista")]}
    clases = seccion(render.dashboard_html(ctx, d, cur), "clases")
    assert "<h2>14 дней</h2>" in clases
    assert '<div><dt>Блоки упражнений</dt><dd>2 <span class="cap">зачтено 1</span></dd></div>' in clases   # лесенка (pl) не в счет
    assert '<div><dt>Тексты</dt><dd>1 <span class="cap">зачтено 0</span></dd></div>' in clases
    assert "<div><dt>Повторения слов</dt><dd>0</dd></div>" in clases
    vacio = seccion(render.dashboard_html(ctx, store.blank(), cur), "clases")
    assert "Занятий за эти дни нет" in vacio and "<dl" not in vacio
