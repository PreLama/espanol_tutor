import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from test_vocab import arbol_datos, leer
from tutorlib import clase as cl, curriculum, store

def T(ctx): return [t.id for t in curriculum.load(ctx.curriculum_path).values() if not t.deprecated]
def P(ctx, **kw):
    a = T(ctx)[0]
    return {"unidad": "5", "temas": [{"id": a}], "errores": [{"sub": "concordancia", "tema": a}],
            "palabras": [{"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el ___ en la estación."}], **kw}
def clase(run, p): return run("clase", "--json", json.dumps(p, ensure_ascii=False))
def test_todo_o_nada(run, ctx, tdir):
    mal = P(ctx, temas=[{"id": "no-existe"}], errores=[{"sub": "mal"}], luego=["p:colores"],
            palabras=[{"es": "el\nbillete", "ru": ["билет"]}, {"es": "el andén", "ru": [], "ejemplo": "Espero en el andén."}],
            resumen_md="línea 1\nlínea 2")
    code, out = clase(run, mal); lines = out.splitlines()
    assert (code, lines[-1]) == (10, "урок не записан (код 10)")
    for k in ("- temas[0].id:", "- errores[0].sub:", "- palabras[0].es:", "- palabras[1].ru:",
              "- luego[0]:", "пример: {"):
        assert any(l.startswith(k) for l in lines), k
    assert not any(l.startswith("- palabras[1].ejemplo") for l in lines)  # пример без ___ не ошибка (шаг 3)
    assert not any(l.startswith("- resumen_md") for l in lines)  # перевод строки разрешен только там
    assert arbol_datos(tdir) == {}
@pytest.mark.parametrize("stdin,frag", [
    (None, "Форма: tutor clase --json '{...}' (апостроф внутри JSON - только ’"), ("{", "JSON урока не разобран"), ("[]", "JSON урока должен быть объектом"),
    ('{"resumen_md": "hola"}', "- temas, palabras или unidad:"),
    (json.dumps({"unidad": "5", "resumen_md": "a" * 9000}), "урок длиннее 9000 символов")])
def test_rechazo_de_entrada(run, tdir, stdin, frag):
    code, out = run("clase", *(["--json", stdin] if stdin is not None else []))
    assert code == 10 and frag in out and "EOF" not in out and arbol_datos(tdir) == {}
def test_stdin_no_se_lee(run, tdir):                                             # I6: одна форма, только --json
    code, out = run("clase", stdin='{"unidad": "5"}')
    assert code == 10 and "tutor clase --json" in out and arbol_datos(tdir) == {}
def test_apostrofo_roto_da_pista(run, tdir):                                     # I7: оболочка разорвала аргумент
    code, out = run("clase", "--json", '{"resumen_md": "Ana', "s", "libro")
    assert code == 10 and "только ’" in out and arbol_datos(tdir) == {}
def test_ejemplo_y_clase_id(ctx, cfg):
    assert cl.validate(json.loads(cl.EJEMPLO), store.blank(), curriculum.load(ctx.curriculum_path), cfg) == []
    d = date(2026, 12, 11)
    assert cl.clase_id({"a": 1, "b": "ñ"}, d) == cl.clase_id({"b": "ñ", "a": 1}, d) == "13afba1328ee8c5f"
    assert cl.clase_id({"a": 1, "b": "ñ"}, date(2026, 12, 12)) == "52d3b2d2cd3753d5"
def test_registra(run, ctx, tdir):
    otra = T(ctx)[1]; p = P(ctx, luego=[otra], resumen_md="línea 1\nlínea 2")
    code, out = clase(run, p)
    assert (code, out.splitlines()[0]) == (0, "урок записан: темы 1, слова 1 (новых 1), ошибки 1, на потом 1")
    cid, a, st = cl.clase_id(p, date(2026, 12, 11)), p["temas"][0]["id"], leer(tdir, "state.json")
    assert (st["perfil"]["unidad"], st["clases"][-1]["id"], st["temas"][a]["estado"]) == ("5", cid, "visto")
    assert "clase" in st["temas"][a]["bases"] and [x["tema"] for x in st["luego"]] == [otra]
    assert leer(tdir)["palabras"][0]["clase_id"] == cid
    assert json.loads((tdir / ".tutor/errores.jsonl").read_text())["clase_id"] == cid
    md = (tdir / "clases/2026-12-11.md").read_text()
    assert md.startswith(f"<!-- clase_id: {cid} -->\n") and "línea 1\nlínea 2" in md
    assert clase(run, {"temas": [{"id": otra}], "luego": [otra]})[0] == 0  # объяснение по просьбе
    assert leer(tdir, "state.json")["luego"] == []
def test_repeticion(run, ctx, tdir):
    p = P(ctx, foto=True); assert clase(run, p)[0] == 0
    antes = arbol_datos(tdir)
    code, out = run("clase", "--json", json.dumps(p))  # тот же вызов другим каналом
    assert (code, out.strip(), arbol_datos(tdir)) == (0, "уже записано", antes)
    ctx.clock = lambda: datetime(2026, 12, 12, 10, tzinfo=timezone.utc)
    assert clase(run, p)[1].startswith("урок записан") and (tdir / "clases/2026-12-12.md").exists()
    assert len(leer(tdir, "state.json")["clases"]) == 2 and leer(tdir)["palabras"][0]["fuente"] == "foto 2026-12-11"
def test_segundo_bloque_fusion_y_tema_personal(run, ctx, tdir):
    color = {"es": "Los colores", "nivel": "A1"}
    clase(run, P(ctx, resumen_md="uno", temas=[color]))
    code, out = clase(run, {"resumen_md": "dos", "temas": [dict(color, es="los colores")], "palabras": [
        {"es": "billete", "ru": ["билет", "проездной"], "ejemplo": "El ___ cuesta dos euros."}]})
    assert (code, out.splitlines()[0]) == (0, "урок записан: темы 1, слова 1 (новых 0)")
    md = (tdir / "clases/2026-12-11.md").read_text()
    assert md.count("<!-- clase_id: ") == 2 and md.index("uno") < md.index("dos")
    [w], st = leer(tdir)["palabras"], leer(tdir, "state.json")
    assert w["ru"] == ["билет", "проездной"] and len(w["ejemplos"]) == 2
    assert len(st["personales"]) == 1 and st["clases"][0]["temas"] == st["clases"][1]["temas"]
@pytest.mark.parametrize("cae", ["vocab.json", "errores.jsonl", "2026-12-11.md", "state.json"])
def test_corte_y_repeticion(run, ctx, tdir, monkeypatch, cae):
    assert clase(run, {"unidad": "4"})[0] == 0  # папка уже с данными: обрыв самой первой записи - шаг 10
    real, armado = os.replace, [1]
    def replace(src, dst):  # одна замена файла `cae` вне backups/ падает, как при обрыве; store зовет os.replace модуля os
        if armado and Path(dst).name == cae and "backups" not in Path(dst).parts:
            armado.clear(); raise OSError("обрыв")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", replace)
    p = P(ctx); cid = cl.clase_id(p, date(2026, 12, 11))
    assert clase(run, p)[0] == 13
    if cae == "state.json":  # обрыв между заменами: словарь уже заменен, state.json нет
        assert leer(tdir)["palabras"] and cid not in [c["id"] for c in leer(tdir, "state.json")["clases"]]
    assert clase(run, p)[1].startswith("урок записан")
    assert (tdir / "clases/2026-12-11.md").read_text().count(cid) == 1
    assert [json.loads(l)["clase_id"] for l in (tdir / ".tutor/errores.jsonl").read_text().splitlines()].count(cid) == 1
    [w] = leer(tdir)["palabras"]
    assert len(w["ejemplos"]) == 1 and [c["id"] for c in leer(tdir, "state.json")["clases"]].count(cid) == 1
def test_clase_forma_comun_de_modelo(run, ctx, tdir):  # temas строками id, ru строкой: то же, что {"id": ...} и [строка]
    a, b = T(ctx)[:2]
    code, out = clase(run, {"temas": [a, b], "palabras": [{"es": "el billete", "ru": "билет"}]})
    st = leer(tdir, "state.json")
    assert (code, out.splitlines()[0]) == (0, "урок записан: темы 2, слова 1 (новых 1)")
    assert [(st["temas"][t]["estado"], "clase" in st["temas"][t]["bases"]) for t in (a, b)] == [("visto", True)] * 2
    assert leer(tdir)["palabras"][0]["ru"] == ["билет"]
def test_clase_ejemplo_sin_hueco(run, tdir):  # пример без ___ отбрасывается без ошибки (выбор билдера)
    code, out = clase(run, {"palabras": [{"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el billete."}]})
    assert (code, out.splitlines()[0]) == (0, "урок записан: слова 1 (новых 1)")
    [w] = leer(tdir)["palabras"]
    assert w["es"] == "el billete" and w["ejemplos"] == []
