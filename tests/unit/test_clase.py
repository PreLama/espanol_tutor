import copy
import json
import os
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from conftest import SIN_LOG, arbol
from fakes import sembrar
from test_vocab import leer
from tutorlib import clase as cl, curriculum, store, vocab, vocabdb

def T(ctx): return [t.id for t in curriculum.load(ctx.curriculum_path).values() if not t.deprecated]
def P(ctx, **kw):
    a = T(ctx)[0]
    return {"unidad": "5", "temas": [{"id": a}], "errores": [{"sub": "concordancia", "tema": a}],
            "palabras": [{"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el {billete} en la estación."}], **kw}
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
    assert not any(l.startswith("- palabras[1].ejemplo") for l in lines)  # пример без формы в {} не ошибка (шаг 3)
    assert not any(l.startswith("- resumen_md") for l in lines)  # перевод строки разрешен только там
    assert arbol(tdir, SIN_LOG) == {}
@pytest.mark.parametrize("stdin,frag", [
    (None, "Форма: tutor clase --json '{...}' (апостроф внутри JSON - только ’"), ("{", "JSON урока не разобран"), ("[]", "JSON урока должен быть объектом"),
    ('{"resumen_md": "hola"}', "- temas, palabras, formas, explicado или unidad:"),
    (json.dumps({"unidad": "5", "resumen_md": "a" * 9000}), "урок длиннее 9000 символов")])
def test_rechazo_de_entrada(run, tdir, stdin, frag):
    code, out = run("clase", *(["--json", stdin] if stdin is not None else []))
    assert code == 10 and frag in out and "EOF" not in out and arbol(tdir, SIN_LOG) == {}
def test_stdin_no_se_lee(run, tdir):                                             # I6: одна форма, только --json
    code, out = run("clase", stdin='{"unidad": "5"}')
    assert code == 10 and "tutor clase --json" in out and arbol(tdir, SIN_LOG) == {}
def test_apostrofo_roto_da_pista(run, tdir):                                     # I7: оболочка разорвала аргумент
    code, out = run("clase", "--json", '{"resumen_md": "Ana', "s", "libro")
    assert code == 10 and "только ’" in out and arbol(tdir, SIN_LOG) == {}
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
    antes = arbol(tdir, SIN_LOG)
    code, out = run("clase", "--json", json.dumps(p))  # тот же вызов другим каналом
    assert (code, out.strip(), arbol(tdir, SIN_LOG)) == (0, "уже записано", antes)
    ctx.clock = lambda: datetime(2026, 12, 12, 10, tzinfo=timezone.utc)
    assert clase(run, p)[1].startswith("урок записан") and (tdir / "clases/2026-12-12.md").exists()
    assert len(leer(tdir, "state.json")["clases"]) == 2 and leer(tdir)["palabras"][0]["fuente"] == "foto 2026-12-11"
def test_segundo_bloque_fusion_y_tema_personal(run, ctx, tdir):
    color = {"es": "Los colores", "nivel": "A1"}
    clase(run, P(ctx, resumen_md="uno", temas=[color]))
    code, out = clase(run, {"resumen_md": "dos", "temas": [dict(color, es="los colores")], "palabras": [
        {"es": "billete", "ru": ["билет", "проездной"], "ejemplo": "El {billete} cuesta dos euros."}]})
    assert (code, out.splitlines()[0]) == (0, "урок записан: темы 1, слова 1 (новых 0)")
    md = (tdir / "clases/2026-12-11.md").read_text()
    assert md.count("<!-- clase_id: ") == 2 and md.index("uno") < md.index("dos")
    [w], st = leer(tdir)["palabras"], leer(tdir, "state.json")
    assert w["ru"] == ["билет", "проездной"] and len(w["ejemplos"]) == 2
    assert len(st["personales"]) == 1 and st["clases"][0]["temas"] == st["clases"][1]["temas"]
@pytest.mark.parametrize("cae", ["vocab.db", "errores.jsonl", "2026-12-11.md", "state.json"])
def test_corte_y_repeticion(run, ctx, tdir, monkeypatch, cae):
    assert clase(run, {"unidad": "4"})[0] == 0  # папка уже с данными: обрыв самой первой записи - шаг 10
    real, armado = os.replace, [1]
    def replace(src, dst):  # одна замена файла `cae` вне backups/ падает, как при обрыве; store зовет os.replace модуля os
        if armado and Path(dst).name == cae and "backups" not in Path(dst).parts:
            armado.clear(); raise OSError("обрыв")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", replace)
    escribir = vocabdb.escribir
    def escribir_cae(path, *a):   # база пишется транзакцией, а не replace: обрыв - в ней
        if armado and cae == "vocab.db":
            armado.clear(); raise OSError("обрыв")
        return escribir(path, *a)
    monkeypatch.setattr(vocabdb, "escribir", escribir_cae)
    p = P(ctx); cid = cl.clase_id(p, date(2026, 12, 11))
    assert clase(run, p)[0] == 11   # сбой записи файлов - отказ (11), повтор безопасен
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
def test_clase_ejemplo_sin_hueco(run, tdir):  # пример без формы в {} отбрасывается без ошибки (выбор билдера)
    code, out = clase(run, {"palabras": [{"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el ___."}]})
    assert (code, out.splitlines()[0]) == (0, "урок записан: слова 1 (новых 1)")
    [w] = leer(tdir)["palabras"]
    assert w["es"] == "el billete" and w["ejemplos"] == []
def test_explicado_sin_marca_de_clase(run, ctx, tdir):   # решение владельца 2026-12-13: любопытство - начатая тема, не урок
    a, b = T(ctx)[0], T(ctx)[1]
    assert run("luego", "add", b)[0] == 0 and [x["tema"] for x in leer(tdir, "state.json")["luego"]] == [b]
    assert clase(run, {"explicado": [b]})[0] == 0
    st = leer(tdir, "state.json")
    assert st["temas"][b]["bases"] == ["explicado"] and st["temas"][b]["estado"] == "visto"
    assert st["luego"] == [] and st["clases"][-1]["temas"] == []   # не «последний урок» и не в ultima_clase
    code, out = clase(run, {"explicado": ["p:colores"]})
    assert code == 10 and "- explicado[0]:" in out
    assert clase(run, {"temas": [a], "explicado": [a]})[0] == 0
    assert leer(tdir, "state.json")["temas"][a]["bases"] == ["clase"]   # тема урока не получает пометку объяснения
    assert clase(run, {"explicado": [a]})[0] == 0
    assert leer(tdir, "state.json")["temas"][a]["bases"] == ["clase"]   # начатая тема - тоже

LUEGO = "- luego[0]: в «на потом» - только темы справочника, найди id через tutor tema buscar"
@pytest.mark.parametrize("extra,linea", [   # каждая ветка отказа validate: точная строка и данные без изменений
    ({"unidad": [1]}, "- unidad: нужна строка или число"),
    ({"unidad": True}, "- unidad: нужна строка или число"),
    ({"foto": "yes"}, "- foto: нужно true или false"),
    *[({k: "x"}, f"- {k}: нужен список") for k in ("temas", "palabras", "errores", "luego", "explicado")],
    ({"zzz": 1}, "- zzz: неизвестное поле"),
    ({"temas": [5]}, "- temas[0]: нужен id темы или объект"),
    ({"temas": [{"id": "presente", "ru": "y"}]}, "- temas[0].ru: неизвестное поле"),
    ({"temas": [{"es": "Cafe"}]}, "- temas[0].nivel: допустимо A1, A2, B1, B2"),
    ({"temas": [{"nivel": "A1"}]}, "- temas[0].es: нужен id или es с nivel"),
    ({"temas": [{"es": "?!", "nivel": "A1"}]}, "- temas[0].es: в названии нужны латинские буквы или цифры"),
    ({"temas": [{"es": "Cafe", "nivel": "A1"}, {"es": "Café", "nivel": "A1"}]},
     "- temas[1].es: слаг p:cafe уже занят другим названием, дай другое"),
    ({"temas": [{"es": "Cafe", "nivel": "A1", "ru": 5}]}, "- temas[0].ru: нужен текст"),
    ({"palabras": [{"es": "?!", "ru": ["a"]}]}, "- palabras[0].es: в слове нет букв"),
    ({"palabras": ["x"]}, "- palabras[0]: нужен объект слова"),
    ({"palabras": [{"ru": ["a"]}]}, "- palabras[0].es: нужно слово"),
    ({"palabras": [{"es": "x", "ru": ["a"], "foo": 1}]}, "- palabras[0].foo: неизвестное поле"),
    ({"palabras": [{"es": "x", "ru": 5}]}, "- palabras[0].ru: нужен непустой список переводов"),
    ({"palabras": [{"es": "x", "ru": [5]}]}, "- palabras[0].ru: нужен текст"),
    ({"palabras": [{"es": "x", "ru": ["a"], "tags": "x"}]}, "- palabras[0].tags: нужен список строк"),
    ({"palabras": [{"es": "x", "ru": ["a"], "tags": [3]}]}, "- palabras[0].tags: нужен текст"),
    ({"palabras": [{"es": "x", "ru": ["a"], "tags": ["mal"]}]}, "- palabras[0].tags: только verbo, sustantivo, adjetivo, adverbio, expresion, conector, irregular, reflexivo, genero_excepcion, falso_amigo, regimen, nivel_a1, nivel_a2, nivel_b1, nivel_b2"),
    ({"palabras": [{"es": "x", "ru": ["a"]}, {"es": "x", "ru": ["a"], "campo": 99}]}, "- palabras[1].campo: номер темы 1-21, список - tutor vocab campos"),
    ({"errores": ["x"]}, "- errores[0]: нужен объект ошибки"),
    ({"errores": [{"sub": "forma", "x": 1}]}, "- errores[0].x: неизвестное поле"),
    ({"errores": [{"sub": "mal"}]}, "- errores[0].sub: подтипы forma, uso, eleccion_tiempo, concordancia, regimen, lexico, calco, ortografia"),
    ({"errores": [{"sub": "forma", "tema": "nope"}]}, "- errores[0].tema: нет темы nope, найди id через tutor tema buscar"),
    ({"luego": [5]}, LUEGO), ({"luego": ["nope"]}, LUEGO), ({"luego": ["p:x"]}, LUEGO),
    ({"explicado": [5]}, "- explicado[0]: только темы справочника, найди id через tutor tema buscar"),
    ({"explicado": ["p:x"]}, "- explicado[0]: только темы справочника, найди id через tutor tema buscar")])
def test_validate_ramas_de_rechazo(ctx, cfg, extra, linea):
    d, cur = store.blank(), curriculum.load(ctx.curriculum_path)
    d.state["personales"]["p:x"] = {"es": "x", "ru": None, "nivel": "A1", "t": "2026-12-11T10:00:00Z"}
    antes = copy.deepcopy((d.state, d.vocab, d.errores))
    assert linea in cl.validate({"unidad": "5", **extra}, d, cur, cfg)
    assert (d.state, d.vocab, d.errores) == antes
def test_personal_en_el_mismo_urok_y_choque_de_slug(run, tdir):
    code, out = clase(run, {"temas": [{"es": "Los colores", "nivel": "A1"}], "errores": [{"sub": "forma", "tema": "p:los_colores"}]})
    assert code == 0 and json.loads((tdir / ".tutor/errores.jsonl").read_text())["tema"] == "p:los_colores"
    code, out = clase(run, {"temas": [{"es": "Los  colóres", "nivel": "A1"}]})   # другой es - тот же слаг
    assert code == 10 and "- temas[0].es: слаг p:los_colores уже занят другим названием" in out
    assert len(leer(tdir, "state.json")["personales"]) == 1
def test_md_lista_lo_que_se_puso_en_cola(run, tdir):   # resolved и без повторов; пустой список - без строки
    code, out = clase(run, {"temas": ["presente"], "errores": [{"sub": "forma", "tema": "pasado_simple"}],
                            "luego": ["presente", "pasado_simple", "indefinido"]})
    md = (tdir / "clases/2026-12-11.md").read_text()
    assert code == 0 and "На потом: indefinido\n" in md and "Ошибки: forma (indefinido)\n" in md
    assert [x["tema"] for x in leer(tdir, "state.json")["luego"]] == ["indefinido"]
    clase(run, {"temas": ["ser_estar"], "luego": ["ser_estar"]})
    assert "На потом" not in (tdir / "clases/2026-12-11.md").read_text().split("<!-- clase_id: ")[-1]
def test_validate_sin_copia_del_vocab(ctx, cfg, monkeypatch):
    d, cur = store.blank(), curriculum.load(ctx.curriculum_path)
    for es in ("el billete", "la casa", "el perro"):
        vocab.add_or_merge(d.vocab, {"es": es, "ru": ["x"]}, "t", "f", None)
    copias = []
    real = copy.deepcopy
    monkeypatch.setattr(cl.copy, "deepcopy", lambda x: copias.append(x) or real(x))
    antes = real(d.vocab)
    assert cl.validate({"unidad": "5"}, d, cur, cfg) == [] and copias == []
    assert cl.validate({"palabras": [{"es": "billete", "ru": ["b"]}, {"es": "el billete", "ru": ["c"]}]}, d, cur, cfg) == []
    assert [x["es"] for x in copias] == ["el billete"] and d.vocab == antes   # только слово, куда сливается
def test_repeticion_entre_dias_usa_cfg(run, ctx):
    p = P(ctx)
    ctx.clock = lambda: datetime(2026, 12, 11, 2, 59, tzinfo=timezone.utc)   # 03:59 - еще 10-е
    assert clase(run, p)[0] == 0
    ctx.clock = lambda: datetime(2026, 12, 11, 3, 1, tzinfo=timezone.utc)    # 04:01 - уже 11-е
    assert clase(run, p)[1].strip() == "уже записано"
    ctx.cfg = replace(ctx.cfg, REPETIDO_MIN=1)
    assert clase(run, p)[1].startswith("урок записан")


# решение владельца 2026-12-13: больше PALABRAS_DIA_AVISO новых слов за день - строка-предупреждение
def cosas(a, b): return [{"es": f"la cosa{i}", "ru": ["вещь"]} for i in range(a, b)]
AVISO = "новых слов за сегодня"
def test_aviso_de_muchas_palabras_una_vez_al_cruzar(run, cfg):
    lim = cfg.PALABRAS_DIA_AVISO
    code, out = clase(run, {"palabras": cosas(0, lim)})
    assert code == 0 and AVISO not in out
    code, out = clase(run, {"palabras": [{"es": "la cosa0", "ru": ["предмет"]}]})   # слитое слово не новое
    assert code == 0 and AVISO not in out
    code, out = clase(run, {"palabras": cosas(lim, lim + 1)})
    assert code == 0 and out.splitlines()[1] == (
        f"новых слов за сегодня: {lim + 1} - это много: за день мозг обычно не успевает столько обработать "
        f"и закрепить в памяти; в повтор они придут по {cfg.NUEVAS_MAX} в день")
    code, out = clase(run, {"palabras": cosas(lim + 1, lim + 2)})   # порог уже пройден: на каждом слове не повторяем
    assert code == 0 and AVISO not in out
def test_aviso_cuenta_el_dia_desde_las_4(run, ctx, cfg):
    lim = cfg.PALABRAS_DIA_AVISO   # 02:30Z - 03:30 в Мадриде, еще вчера; 03:30Z - 04:30, уже сегодня
    sembrar(ctx, [{"es": f"el coche{i}", "t": "2026-12-11T02:30:00Z"} for i in range(lim)]
            + [{"es": "el tren", "t": "2026-12-11T03:30:00Z"}, {"es": "el bus", "t": ""}])
    code, out = clase(run, {"palabras": cosas(0, lim)})
    assert code == 0 and f"новых слов за сегодня: {lim + 1} - " in out
def test_aviso_en_anki(run, ctx, cfg):
    sembrar(ctx, vocab_modo="anki", anki_perfil="Usuario 1")
    code, out = clase(run, {"palabras": cosas(0, cfg.PALABRAS_DIA_AVISO + 5)})
    assert code == 0 and f"новых слов за сегодня: {cfg.PALABRAS_DIA_AVISO + 5} - " in out
    assert f"учи их в Anki по частям, не больше {cfg.PALABRAS_DIA_AVISO} в день" in out and "в повтор они придут" not in out


def _carrera(monkeypatch, cambiar):
    """Вторая запись успела между проверкой урока и замком: первая загрузка отдает снимок до нее."""
    real = cl.store.load
    llamadas = []
    def load(ctx, *a):
        d = real(ctx, *a)
        if not llamadas:
            cambiar(d)
        llamadas.append(1)
        return d
    monkeypatch.setattr(cl.store, "load", load)


def test_carrera_misma_clase_no_duplica(run, ctx, tdir, monkeypatch):   # два окна записали один урок одновременно
    p = P(ctx); assert clase(run, p)[0] == 0
    antes = arbol(tdir, SIN_LOG)
    _carrera(monkeypatch, lambda d: d.state["clases"].clear())
    def datos(): return {k: v for k, v in arbol(tdir, SIN_LOG).items() if "/backups/" not in k}   # снимок замок делает штатно
    assert clase(run, p) == (0, "уже записано\n") and datos() == {k: v for k, v in antes.items() if "/backups/" not in k}


def test_carrera_datos_cambiados_no_escribe(run, ctx, tdir, monkeypatch):   # тему удалили между проверкой и записью
    antes = arbol(tdir, SIN_LOG)
    pers = {"es": "x", "ru": None, "nivel": "A1", "t": "2026-12-11T10:00:00Z"}
    _carrera(monkeypatch, lambda d: d.state["personales"].update({"p:x": pers}))
    code, out = clase(run, {"temas": [{"id": "p:x"}]})
    assert code == 10 and "данные изменились во время записи" in out and arbol(tdir, SIN_LOG) == antes
