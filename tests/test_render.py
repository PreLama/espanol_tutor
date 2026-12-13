import colorsys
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
    assert md.splitlines()[0] == render.WARNING and "- presente - освоено" in md and "- согласование: 3" in md
    assert "в работе: A2" in md and "уровень по грамматике, не готовность к экзамену" in md
    assert "## Времена\n- presente - освоено\n- indefinido - в практике\n- subj_imperf - еще не было" in md
    assert "## На потом\n- subj_imperf (B2)" in md
    voc = render.vocabulario_md(datos())
    assert voc.splitlines()[0] == render.WARNING and voc.index("- el andén - перрон") < voc.index("- el billete - билет")
    render.render_all(ctx, store.blank())
    assert (ctx.root / "progreso.md").read_text("utf-8").splitlines()[0] == render.WARNING
    assert (ctx.root / "dashboard.html").read_text("utf-8").splitlines()[:2] == ["<!DOCTYPE html>", f"<!-- {render.WARNING} -->"]
def test_dashboard(ctx, cur_sint):
    html = render.dashboard_html(ctx, datos(), cur_sint)
    assert "Обновлено 11.12.2026 11:00" in html  # 10:00Z в Europe/Madrid
    assert "в работе: A2" in html and "уровень по грамматике, не готовность к экзамену" in html
    mapa = html.split('<section id="mapa">')[1].split("</section>")[0]
    assert '<span class="k"><span lang="es">presente</span></span>' in mapa and '<span class="chip st-dominado">освоено</span>' in mapa
    assert '<span class="chip st-nuevo">еще не было</span>' in mapa and "<details open><summary>A2" in mapa
    tiempos = html.split('<section id="tiempos">')[1].split("</section>")[0]
    assert '<li class="chip st-practicando" lang="es">indefinido</li>' in tiempos and "ser_estar" not in tiempos
    ahora = html.split('<section id="ahora">')[1].split("</section>")[0]
    assert "indefinido" in ahora and "subj_imperf" not in ahora  # B2 вне зоны ученика A2
    errs = html.split('<section id="errores">')[1].split("</section>")[0]
    assert '<span class="k">согласование</span><span class="ru"></span><span class="v">3</span>' in errs
    assert '<span class="k">Слов в словаре</span><span class="ru"></span><span class="v">2</span>' in html
    assert '<span class="k">Новых</span><span class="ru"></span><span class="v">2</span>' in html
    assert '<label for="tab-palabras">Словарь 2</label>' in html and html.index('id="p-progreso"') < html.index('id="mapa"')
    pal = html.split('<div id="p-palabras">')[1]
    assert '<section id="palabras">' in pal and 'id="buscar"' in pal and 'id="nada" role="status" hidden' in pal and "<noscript>" in pal
    assert pal.index('<span lang="es">el andén</span>') < pal.index('<span lang="es">el billete</span>')
    d = datos(); d.vocab["palabras"][0]["ejemplos"] = ["Compré el ___ en la estación."]
    assert 'билет <br><span lang="es">Compré el billete en la estación.</span>' in render.dashboard_html(ctx, d, cur_sint)
    d.vocab["palabras"] = []
    vacio = render.dashboard_html(ctx, d, cur_sint)
    assert "Словарь 0" in vacio and "<script" not in vacio and "Слов пока нет" in vacio
    # единственный скрипт - постоянный поиск: данные ученика в него не попадают
    assert re.findall(r"<script>\n(.*?)\n</script>", html, re.S) == [render.BUSCAR] and html.count("<script") == 1
    assert not any(s in html for s in ("://", "@import", "url(", "style=", "осталось", "просроч"))
    css = html.split("<style>")[1].split("</style>")[0]
    tokens = re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", css)  # токены цвета: только #rrggbb, в темной и светлой схеме
    assert tokens and all(re.fullmatch(r"#[0-9a-f]{6}", v.strip()) for _, v in tokens), tokens
    vals = {}
    for k, v in tokens:
        vals.setdefault(k, []).append(v.strip())
    assert all(len(v) == 2 for v in vals.values()), vals
    decl = r"(?<![\w-])((?:background|border(?:-(?:top|right|bottom|left))?|outline)(?:-color)?|color|fill|stroke|box-shadow)\s*:\s*([^;}]+)"
    for prop, val in re.findall(decl, css):  # нет красного: в цветовых свойствах только #rrggbb или токен
        used = re.findall(r"var\((--[\w-]+)\)", val)
        assert all(u in vals for u in used), (prop, val)
        rest = re.sub(r"#[0-9a-f]{6}\b|var\(--[\w-]+\)", "", val.lower())
        assert "#" not in rest and set(re.findall(r"[a-z]+", rest)) <= {"px", "em", "solid", "none"}, (prop, val)
    def hls(c):
        return colorsys.rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    assert (colors := re.findall(r"#([0-9a-fA-F]{6})\b", html))
    assert all(hls(c)[2] < 0.25 or 0.08 < hls(c)[0] < 0.92 for c in colors), colors  # оттенок вне 330-30 градусов или почти серый
    nuevo = re.search(r"\.st-nuevo\s*\{[^}]*background(?:-color)?\s*:\s*var\((--[\w-]+)\)", css).group(1)
    assert all(hls(c[1:])[2] < 0.1 for c in vals[nuevo])  # nuevo нейтральный в обеих схемах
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
    assert "проверено 3" in html and "<progress" not in html  # меньше LEVEL_MIN_CHECKED: без полосы
    assert html.count("можно начать") == 1  # устаревший id в luego пропущен, без KeyError
    errs = html.split('<section id="errores">')[1].split("</section>")[0]
    assert "лексика" not in errs and '<span class="v">2</span>' in errs  # окно 14 дней
    assert "Темы, где их больше" in errs and "articulos" in errs and "borrado" not in errs
    assert '<span class="k">Уроков за 14 дней</span><span class="ru"></span><span class="v">1</span>' in html
    assert "10.12.2026" in html and "в Anki" in html and "Новых" not in html
    assert '<span class="k">Последний урок</span><span class="ru"></span><span class="v">10.12.2026</span>' in html
    assert '<span class="k">Всего уроков</span><span class="ru"></span><span class="v">2</span>' in html
    for tid in ("presente", "articulos", "ser_estar"):
        s["temas"][tid]["res"] = [ok["res"][0]] * 10
    monkey = type(ctx.cfg)(**{**ctx.cfg.__dict__, "LEVEL_MIN_CHECKED": 3})
    object.__setattr__(ctx, "cfg", monkey)
    html = render.dashboard_html(ctx, d, cur_sint)
    assert '<progress max="100" value="100" aria-label=' in html and "Можно переходить на A2" in html
    assert "3 из 3 тем" in html and "около 3 из 3, ориентир" in html and "Грамматика и времена" in html   # счет, не процент
def test_user_text_escaped(ctx, cur_sint):
    d = datos()
    d.state["perfil"]["nombre"] = EVIL
    d.state["personales"]["p:img"] = {"es": EVIL, "ru": EVIL, "nivel": "A1", "t": "2026-12-11T10:00:00Z"}
    d.vocab["palabras"][0].update(es=EVIL, ru=[EVIL], ejemplos=[EVIL])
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
    code, out = run("panel")
    assert code == 0 and out.strip() == "Панель открыта." and held == [True] and opened == [ctx.root / "dashboard.html"]
def test_newer_major_changes_nothing(ctx, run, plugin_tpl, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    monkeypatch.setattr(render, "abrir", lambda _p: pytest.fail("abrir"))
    (ctx.tdir / "state.json").write_text(json.dumps({"schema_version": "2.0", "perfil": {}}), "utf-8")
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


def test_campo_and_search_hardening(ctx, cur_sint):
    d = datos()
    d.vocab["palabras"][0]["campo"] = '"><b>'
    d.vocab["palabras"][1]["campo"] = [1]   # нехешируемое значение не роняет панель
    html = render.dashboard_html(ctx, d, cur_sint)
    assert "<b>" not in html and html.count('data-campo=""') == 2 and 'id="f-campo"' not in html
    d.vocab["palabras"][1]["campo"] = 1
    assert 'data-campo="1"' in render.dashboard_html(ctx, d, cur_sint)


def test_umbral_without_stopiteration(ctx, cur_sint):
    d = datos()
    d.state["perfil"]["nivel"] = "A1"
    ok = {"estado": "dominado", "bases": ["clase"], "res": [{"t": "2026-12-11T10:00:00Z", "r": "ok", "pl": False}] * 10}
    for tid in ("presente", "articulos", "ser_estar"):
        d.state["temas"][tid] = dict(ok)
    object.__setattr__(ctx, "cfg", type(ctx.cfg)(**{**ctx.cfg.__dict__, "LEVEL_MIN_CHECKED": 3, "LEVEL_UP_PCT": 100}))
    assert "Порог перехода" in render.dashboard_html(ctx, d, cur_sint)
