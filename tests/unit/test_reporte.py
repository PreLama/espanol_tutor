import dataclasses
import json
import urllib.parse

import pytest

from tutorlib import render, reporte

BUENO = {"que": "Засчитал «fui» ошибкой в задании 3", "esperado": "Ответ верный", "modo": "practicar"}


def _arg(d):
    return ["reporte", "--json", json.dumps(d, ensure_ascii=False)]


def _guardados(ctx):
    return [json.loads(l) for l in (ctx.tdir / reporte.ARCHIVO).read_text(encoding="utf-8").splitlines()]


def test_sin_formulario_solo_guarda(ctx, run, monkeypatch):
    ctx.cfg = dataclasses.replace(ctx.cfg, REPORTE_FORM="")
    monkeypatch.setattr(render, "abrir", lambda _u: pytest.fail("abrir"))
    code, out = run(*_arg(BUENO))
    assert code == 0 and "не отправлен" in out
    code, _ = run(*_arg(BUENO))
    [a, b] = _guardados(ctx)
    assert a == b and a["version"] == "dev" and a["t"] == "2026-12-11T10:00:00+00:00" and a["que"] == BUENO["que"]


def test_con_formulario_abre_enlace(ctx, run, monkeypatch):
    ctx.cfg = dataclasses.replace(ctx.cfg, REPORTE_FORM="https://docs.google.com/forms/d/e/X/viewform",
                                  REPORTE_CAMPOS=("1", "2", "3", "4"))
    abiertos = []
    monkeypatch.setattr(render, "abrir", lambda u: abiertos.append(u) or True)
    code, out = run(*_arg(BUENO))
    assert code == 0 and "Отправить" in out
    [u] = abiertos
    base, q = u.split("?", 1)
    assert base == ctx.cfg.REPORTE_FORM
    assert dict(urllib.parse.parse_qsl(q)) == {"usp": "pp_url", "entry.1": BUENO["que"], "entry.2": BUENO["esperado"],
                                               "entry.3": "practicar", "entry.4": "dev"}
    monkeypatch.setattr(render, "abrir", lambda _u: False)
    assert u in run(*_arg(BUENO))[1]   # браузер не открылся - ссылка в выводе


@pytest.mark.parametrize("malo", [
    {**BUENO, "modo": "chat"}, {**BUENO, "que": ""}, {**BUENO, "que": "x" * 701}, {"que": "x", "modo": "clase"},
    {**BUENO, "extra": 1},
])
def test_rechaza(ctx, run, ru_line, malo):
    code, out = run(*_arg(malo))
    ru_line(out, 10)
    assert not (ctx.tdir / reporte.ARCHIVO).exists()


def test_no_json(run, ru_line):
    ru_line(run("reporte", "--json", "{")[1], 10)
    ru_line(run("reporte")[1], 10)


def test_convive_con_estado_y_panel(ctx, run, monkeypatch):   # reportes.jsonl в .tutor не мешает остальным командам
    monkeypatch.setattr(render, "abrir", lambda _u: True)
    assert run(*_arg(BUENO))[0] == 0
    assert run("estado")[0] == 0 and run("estado", "--diag")[0] == 0 and run("panel")[0] == 0
    assert len(_guardados(ctx)) == 1
