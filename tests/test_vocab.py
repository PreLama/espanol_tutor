import json

import pytest

from tutorlib import store, textin, vocab

B = {"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el ___ en la estación."}
CAP = ({"es": "el capital", "ru": ["капитал"]}, {"es": "la capital", "ru": ["столица"]})
def leer(tdir, name="vocab.json"): return json.loads((tdir / ".tutor" / name).read_text())
def arbol_datos(tdir):  # байты всей папки ученика, кроме log.txt и lock
    return {p: p.read_bytes() for p in tdir.rglob("*") if p.is_file() and p.name not in ("log.txt", "lock")}

def test_tarjeta_nueva(poner_palabras, tdir):
    poner_palabras(B, clase_id="c1")
    v = leer(tdir); p = v["palabras"][0]
    assert (p["id"], v["next_id"], p["ejemplos"], p["tags"]) == (1, 2, [B["ejemplo"]], [])
    assert (p["fsrs"], p["dir"], p["primer_repaso"], p["anki_id"], p["anki_borrada"]) == (None, "es_ru", None, None, False)
    assert (p["fuente"], p["clase_id"], p["t"]) == ("clase 2026-12-11", "c1", "2026-12-11T10:00:00Z")
def test_fusion_sin_duplicar(poner_palabras, tdir):
    poner_palabras(B, clase_id="c1")
    poner_palabras({"es": "Billete", "ru": ["Билет", "проездной"], "ejemplo": B["ejemplo"], "tags": ["latam"]}, clase_id="c2")
    [p] = leer(tdir)["palabras"]
    assert (p["ru"], p["ejemplos"], p["tags"], p["clase_id"]) == (["билет", "проездной"], [B["ejemplo"]], ["latam"], "c2")
def test_articulo_y_genero(poner_palabras, tdir):  # без артикля сливается в обе стороны
    poner_palabras({"es": "el agua (f.)", "ru": ["вода"]}, {"es": "agua", "ru": ["вода"]}, *CAP,
                   {"es": "andén", "ru": ["перрон"]}, {"es": "el andén", "ru": ["платформа"]})
    v = leer(tdir)["palabras"]
    assert [p["es"] for p in v] == ["el agua (f.)", "el capital", "la capital", "andén"]
    assert v[3]["ru"] == ["перрон", "платформа"]
def test_varias_coincidencias(poner_palabras, tdir):
    poner_palabras(*CAP)
    with pytest.raises(textin.Invalid) as e:
        vocab.add_or_merge(leer(tdir), {"es": "capital", "ru": ["x"]}, "t", "f", None)
    assert e.value.msg == "несколько слов подходят: el capital, la capital; укажи слово с артиклем"
def test_fusion_conserva_estado(poner_palabras, tdir, ctx):
    poner_palabras(B)
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(fsrs={"x": 1}, dir="ru_es", anki_id=7))
    poner_palabras({"es": "billete", "ru": ["проездной"]}, clase_id="c2")
    p = leer(tdir)["palabras"][0]
    assert (p["fsrs"], p["dir"], p["anki_id"], p["fuente"], p["clase_id"]) == ({"x": 1}, "ru_es", 7, "clase 2026-12-11", None)
def test_quitar_por_clave(poner_palabras, run, tdir):
    poner_palabras(B, CAP[1])
    code, out = run("vocab", "quitar", "billete")
    assert (code, out.strip()) == (0, "удалено: el billete")
    assert [p["es"] for p in leer(tdir)["palabras"]] == ["la capital"]
def test_quitar_con_articulo(poner_palabras, run, tdir):
    poner_palabras(*CAP)
    assert run("vocab", "quitar", "la", "capital")[0] == 0
    assert [p["es"] for p in leer(tdir)["palabras"]] == ["el capital"]
@pytest.mark.parametrize("es,linea", [
    ("capital", "несколько слов подходят: el capital, la capital; укажи слово с артиклем (код 11)"),
    ("el andén", "такого слова нет в словаре: el andén (код 11)")])
def test_quitar_rechazo(poner_palabras, run, tdir, es, linea):
    poner_palabras(*CAP); antes = arbol_datos(tdir)
    code, out = run("vocab", "quitar", es)
    assert (code, out.strip(), arbol_datos(tdir)) == (11, linea, antes)
