import json
import os

import pytest

from tutorlib import curriculum, estado, store


@pytest.fixture(autouse=True)
def xcode(tmp_path, monkeypatch, cur_sint):
    monkeypatch.setattr(curriculum, "load", lambda path: cur_sint)
    b = tmp_path / "bin"
    b.mkdir()
    tool = b / "xcode-select"

    def set_code(n):
        tool.write_text(f"#!/bin/sh\nexit {n}\n")
        tool.chmod(0o755)
    set_code(0)
    monkeypatch.setenv("PATH", f"{b}{os.pathsep}{os.environ['PATH']}")
    return set_code


def datos():
    d = store.blank()
    d.state["perfil"].update(nombre="Ana", genero="f", nivel="B1", espanol="mixto", objetivos=["vida", "dele"], onboarding="listo")
    v = lambda e, b, *ts: {"estado": e, "bases": b, "res": [{"t": t, "r": "ok", "pl": False} for t in ts]}
    d.state["temas"] = {"presente": v("dominado", ["clase"], "2026-11-01T18:00:00Z"), "articulos": v("visto", ["inferido"]),
                        "ser_estar": v("visto", ["clase"]), "indefinido": v("practicando", ["clase"], "2026-12-10T18:00:00Z"), "ir_a": v("visto", ["inferido"])}
    d.state["clases"] = [{"id": "a", "t": "2026-11-01T18:00:00Z", "temas": ["presente"]}, {"id": "b", "t": "2026-12-10T18:00:00Z", "temas": ["indefinido", "ser_estar"]}]
    d.state["luego"] = [{"tema": x, "t": "2026-12-01T10:00:00Z"} for x in ("imperativo", "subj_imperf")]
    e = lambda day, tema: {"t": f"2026-{day}T10:00:00Z", "sub": "uso", "tema": tema, "clase_id": None}
    d.errores = [e("12-05", "ser_estar"), e("12-05", "ser_estar"), e("12-09", "indefinido"), e("11-01", "presente"), e("12-10", None)]
    return d
ESPERADO = """\
nombre: Ana
genero: f
trato: ty
nivel: B1
espanol: mixto
vocab_modo: builtin
objetivos: vida, dele
trabajo: -
onboarding: listo
nivel_texto: в работе: B1
nivel_subir: no
temas: nuevo 2, visto 1, practicando 1, dominado 1, по уровню 2
tiempos: presente=dominado, indefinido=practicando, subj_imperf=nuevo
palabras: 0
repasar: 0
dificiles: -
sin_marcar: 0
ultima_clase: indefinido=practicando, ser_estar=visto
errores: ser_estar 2, indefinido 1
errores_sub: uso 4
en_practica: -
antiguas: presente
inferido_alto: ir_a
luego_listos: imperativo"""
def test_plain_format(ctx, monkeypatch):
    assert estado.plain(ctx, datos()) == ESPERADO
    info = {"nivel": "B1", "checked": 12, "pct": 75, "dom": 15, "total": 20, "sobre_umbral": True}
    monkeypatch.setattr(estado.temas, "nivel_info", lambda state, cur, cfg: info)
    out = estado.plain(ctx, datos()).splitlines()
    assert "nivel_texto: B1: уверенно 15 из 20 тем" in out and "nivel_subir: si" in out
def test_errores_sin_tema_cerrada(ctx):   # dominado с верным последним блоком в слот ошибок не идет, с провалом - остается
    d = datos()
    r = lambda x: {"t": "2026-12-10T18:00:00Z", "r": x, "pl": False}
    d.state["temas"]["ser_estar"] = {"estado": "dominado", "bases": ["clase"], "res": [r("ok")]}
    d.state["temas"]["articulos"] = {"estado": "practicando", "bases": [], "res": [r("ok"), r("ok")]}
    out = estado.plain(ctx, d).splitlines()
    assert "errores: indefinido 1" in out and "en_practica: articulos" in out   # темы последнего урока - в своем слоте
    d.state["temas"]["ser_estar"]["res"].append(r("fallo"))
    assert "errores: ser_estar 2, indefinido 1" in estado.plain(ctx, d).splitlines()
def test_plain_sin_nivel(ctx, monkeypatch):
    for f in ("nivel_info", "luego_listos"):
        monkeypatch.setattr(estado.temas, f, lambda *a, f=f: pytest.fail(f + " без уровня"))
    out = estado.plain(ctx, store.blank()).splitlines()
    for l in ("nivel: -", "objetivos: -", "onboarding: pendiente", "nivel_texto: уровень не задан", "nivel_subir: no",
              "temas: nuevo 7, visto 0, practicando 0, dominado 0", "tiempos: presente=nuevo, indefinido=nuevo, subj_imperf=nuevo",
              "ultima_clase: -", "errores: -", "antiguas: -", "inferido_alto: -", "luego_listos: -", "placement: -"):
        assert l in out
def test_plain_onboarding(ctx):  # d = store.blank(); perfil nivel_curso и nivel "A2"; лесенка (pl=True): presente ok в 09:00, indefinido fallo в 09:05
    d = store.blank()
    d.state["perfil"].update(nivel_curso="A2", nivel="A2")
    d.state["temas"]["presente"] = {"estado": "visto", "bases": ["probado"], "res": [{"t": "2026-12-11T09:00:00Z", "r": "ok", "pl": True}]}
    d.state["temas"]["indefinido"] = {"estado": "nuevo", "bases": [], "res": [{"t": "2026-12-11T09:05:00Z", "r": "fallo", "pl": True}]}
    out = estado.plain(ctx, d).splitlines()
    assert "onboarding: parcial" in out and "placement: presente A1 ok, indefinido A2 fallo" in out
    assert any(l.startswith("anketa_faltan: ") and "nombre" in l for l in out)
def test_plain_repasar(ctx, monkeypatch):
    d = datos()
    d.vocab["palabras"] = [{"id": 1, "es": "el billete", "ru": ["ПЕРЕВОД"], "ejemplos": ["EJEMPLO ___"]}]
    monkeypatch.setattr(estado.vocab, "count_due", lambda d, ctx: 37)
    out = estado.plain(ctx, d)
    assert "palabras: 1\nrepasar: 10\n" in out and "ПЕРЕВОД" not in out and "EJEMPLO" not in out
    d.state["perfil"]["vocab_modo"] = "anki"
    monkeypatch.setattr(estado.vocab, "count_due", lambda d, ctx: pytest.fail("count_due в режиме anki"))
    monkeypatch.setattr(ctx, "anki", None)  # Anki не опрашивается
    assert "repasar: anki" in estado.plain(ctx, d).splitlines()
def test_checks_one_line_each(ctx, xcode):
    assert estado.checks(ctx) == []
    for name in ("state.json", "state 2.json", "vocab 2.json"):
        (ctx.tdir / name).write_text("{}", encoding="utf-8")
    copias = "в папке репетитора есть копии от синхронизации (state 2.json): папку нельзя держать в iCloud или Dropbox, покажи это тому, кто ставил репетитора"
    assert estado.checks(ctx) == [copias]
    xcode(1)
    assert estado.checks(ctx) == ["нет служебных инструментов macOS: запусти «Обновить репетитора» в папке Espanol", copias]
def test_estado_reads_only(ctx, run, arbol, plugin_tpl, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)  # шаблон блока есть, но estado его не пишет
    (ctx.tdir / "state 2.json").write_text("{}", encoding="utf-8")
    before = arbol(ctx.root)
    code, out = run("estado")
    assert code == 0 and sum(l.startswith("aviso: ") for l in out.splitlines()) == 1
    assert arbol(ctx.root) == before  # ни данных, ни lock, ни log.txt, ни CLAUDE.md
def test_estado_failure_not_logged(ctx, run, monkeypatch):
    monkeypatch.setattr(estado, "plain", lambda ctx, d: 1 / 0)
    assert run("estado")[0] == 13 and not (ctx.tdir / "log.txt").exists()
def test_diag_plugin_name(ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", tmp_path / ".claude/plugins/cache/espanol/espanol/0a1b2c3d4e5f")
    assert estado.diag(ctx).splitlines()[0] == "plugin: 0a1b2c3d4e5f"
    monkeypatch.setattr(ctx, "plugin", tmp_path / "Developer/espanol_tutor")
    assert estado.diag(ctx).splitlines()[0] == "plugin: dev"
def test_diag_no_student_data(ctx, run, arbol):
    (ctx.tdir / "state.json").write_text(json.dumps({"schema_version": "2.0", "perfil": {"nombre": "Zoraida"}}), "utf-8")
    (ctx.tdir / "vocab.json").write_text(json.dumps({"palabras": [{"es": "el zapatófono"}]}, ensure_ascii=False), "utf-8")
    (ctx.root / "clases").mkdir()
    (ctx.root / "clases/2026-12-11.md").write_text("LECCION SECRETA", "utf-8")
    log = [f"2026-12-11T10:00:{i:02d}Z clase 13 KeyError clase.py:{i}" for i in range(25)]
    (ctx.tdir / "log.txt").write_text("\n".join(log) + "\n", "utf-8")
    before = arbol(ctx.root)
    code, out = run("estado", "--diag")  # major 2.0: --diag работает и там, где store.load отказывает
    lines = out.splitlines()
    assert code == 0 and "schema_version: 2.0" in lines and lines[-20:] == log[-20:] and log[4] not in out
    assert not any(s in out for s in ("Zoraida", "zapatófono", "LECCION SECRETA"))
    assert run("estado")[0] == 12 and arbol(ctx.root) == before  # без флага: новый major - код 12, файлы целы
