import colorsys
import fcntl
import json
import re

import pytest

from tutorlib import cli, render, store
from tutorlib.errors import TutorError

EVIL = "<img src=x onerror=alert(1)>"


def datos():
    d = store.blank()
    s = d.state
    s["perfil"]["nivel"] = "A2"
    s["temas"]["presente"] = {"estado": "dominado", "bases": ["clase"], "res": []}
    s["temas"]["indefinido"] = {"estado": "practicando", "bases": ["clase"], "res": []}
    s["luego"] = [{"tema": "subj_imperf", "t": "2026-12-11T10:00:00Z"}]
    d.errores = [{"t": "2026-12-11T10:00:00Z", "sub": "concordancia", "tema": None, "clase_id": None}] * 3
    d.vocab["palabras"] = [{"es": "el billete", "ru": ["билет"], "ejemplos": []},
                           {"es": "el andén", "ru": ["перрон"], "ejemplos": []}]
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
    assert (ctx.root / "dashboard.html").read_text("utf-8").splitlines()[0] == f"<!-- {render.WARNING} -->"
def test_dashboard(ctx, cur_sint):
    html = render.dashboard_html(ctx, datos(), cur_sint)
    assert "Обновлено 11.12.2026 11:00" in html  # 10:00Z в Europe/Madrid
    assert "в работе: A2" in html and "уровень по грамматике, не готовность к экзамену" in html
    assert '<li class="st-dominado">presente<small>освоено</small></li>' in html
    assert '<li class="st-nuevo">subj_imperf<small>еще не было</small></li>' in html
    tiempos = html.split('<section id="tiempos">')[1].split("</section>")[0]
    assert "indefinido" in tiempos and "ser_estar" not in tiempos
    assert "согласование: 3" in html and "Слов в словаре: 2" in html
    assert not any(s in html for s in ("://", "<script", "@import", "url(", "style=", "осталось", "просроч"))
    css = html.split("<style>")[1].split("</style>")[0]  # нет красного: в цветовых свойствах только #rrggbb
    decl = r"(?<![\w-])((?:background|border(?:-(?:top|right|bottom|left))?|outline)(?:-color)?|color|fill|stroke|box-shadow)\s*:\s*([^;}]+)"
    for prop, val in re.findall(decl, css):
        rest = re.sub(r"#[0-9a-f]{6}\b", "", val.lower())
        assert "#" not in rest and set(re.findall(r"[a-z]+", rest)) <= {"px", "em", "solid", "none"}, (prop, val)
    hls = lambda c: colorsys.rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    assert (colors := re.findall(r"#([0-9a-fA-F]{6})\b", html))
    assert all(hls(c)[2] < 0.25 or 0.08 < hls(c)[0] < 0.92 for c in colors), colors  # оттенок вне 330-30 градусов или почти серый
    nuevo = re.search(r"\.st-nuevo\s*\{[^}]*background(?:-color)?\s*:\s*#([0-9a-fA-F]{6})", css).group(1)
    assert hls(nuevo)[2] < 0.1  # nuevo нейтральный: у #e7e5e4 насыщенность 0.059
def test_user_text_escaped(ctx, cur_sint):
    d = datos()
    d.state["perfil"]["nombre"] = EVIL
    d.state["personales"]["p:img"] = {"es": EVIL, "ru": EVIL, "nivel": "A1", "t": "2026-12-11T10:00:00Z"}
    d.vocab["palabras"][0].update(es=EVIL, ru=[EVIL], ejemplos=[EVIL])
    html = render.dashboard_html(ctx, d, cur_sint)
    assert "<img" not in html and html.count("&lt;img src=x onerror=alert(1)&gt;") >= 2
def test_write_cycle_renders_and_writes_block(ctx, plugin_tpl, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    assert store.write_cycle(ctx, lambda d: None)[1] == []
    assert all((ctx.root / n).is_file() for n in ("progreso.md", "vocabulario.md", "dashboard.html"))
    assert "Правило два." in (ctx.root / "CLAUDE.md").read_text("utf-8")
def test_panel(ctx, run, monkeypatch):
    opened, held = [], []
    def fake_render(ctx, d):  # замок взят: второй flock на lock не проходит
        with open(ctx.tdir / "lock") as f, pytest.raises(BlockingIOError):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held.append(True)
    monkeypatch.setattr(render, "render_all", fake_render)
    monkeypatch.setattr(render, "abrir", lambda p: opened.append(p) or True)
    code, out = run("panel")
    assert code == 0 and out.strip() == "Панель открыта." and held == [True] and opened == [ctx.root / "dashboard.html"]
def test_newer_major_changes_nothing(ctx, run, plugin_tpl, arbol, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    monkeypatch.setattr(render, "abrir", lambda p: pytest.fail("abrir"))
    (ctx.tdir / "state.json").write_text(json.dumps({"schema_version": "2.0", "perfil": {}}), "utf-8")
    (ctx.tdir / "lock").touch()
    (ctx.root / "CLAUDE.md").write_text("до\n<!-- espanol:begin sha256=" + "0" * 64 + " -->\nviejo\n<!-- espanol:end -->\n", "utf-8")
    (ctx.root / "progreso.md").write_text("viejo\n", "utf-8")
    before = arbol(ctx.root)
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, lambda d: None)
    assert e.value.code == 12 and run("panel")[0] == 12 and arbol(ctx.root) == before
