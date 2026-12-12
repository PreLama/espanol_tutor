import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fsrs import Card, State

from tutorlib import dias, store, textin, vocab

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

LINEA = "1 | {} | {} | {} | Compré el {} en la estación."   # при ES→RU слово уже в вопросе - пример целиком
def N(n): return [{"es": f"palabra{i}", "ru": [f"слово{i}"]} for i in range(n)]
def hora(ctx, iso): ctx.clock = lambda: dias.parse_iso(iso)
def vencer(ctx, run, ids):  # «fallo» 08.12 - срок 09.12: к 11.12 слова со сроком, primer_repaso не сегодня
    hora(ctx, "2026-12-08T10:00:00Z")
    assert all(run("vocab", "review", str(i), "fallo")[0] == 0 for i in ids)
    hora(ctx, "2026-12-11T10:00:00Z")
def due_ids(run):
    code, out = run("vocab", "due"); assert code == 0
    return [int(l.split(" | ")[0]) for l in out.splitlines() if " | " in l]

def test_planificador():
    s = vocab.SCHEDULER
    assert (s.learning_steps, s.relearning_steps, s.enable_fuzzing) == ((), (), False)
# 1/1/2/8 дня: w[0..3] = 0.212, 1.2931, 2.3065, 8.2956, при retention 0.9 первый интервал = round(S), не меньше 1;
# числа из чтения исходников, не из прогона: при расхождении правится ожидание, а не планировщик
@pytest.mark.parametrize("res,rating,dias_", [("ok", "good", 2), ("pista", "hard", 1), ("fallo", "again", 1), ("facil", "easy", 8)])
def test_intervalo_en_dias(poner_palabras, run, tdir, res, rating, dias_):
    poner_palabras(B)
    code, out = run("vocab", "review", "1", res)
    assert (code, out.splitlines()[0]) == (0, f"записано: {rating}")
    v = leer(tdir)
    assert Card.from_dict(v["palabras"][0]["fsrs"]).due == datetime(2026, 12, 11, 10, tzinfo=timezone.utc) + timedelta(days=dias_)
    assert v["repasos"] == [{"t": "2026-12-11T10:00:00Z", "palabra": 1, "r": res, "rating": rating}]
def test_linea_y_alternancia(poner_palabras, run, ctx, tdir):
    assert run("vocab", "due")[1].strip() == "сейчас повторять нечего"
    poner_palabras(B)
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("ES→RU", "el billete", "билет", "billete")]
    vencer(ctx, run, [1])                       # fallo направление не меняет
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("ES→RU", "el billete", "билет", "billete")]
    run("vocab", "review", "1", "ok")
    assert leer(tdir)["palabras"][0]["dir"] == "ru_es"
    for dia in ("12", "14", "16"):              # третий провал подряд - пометка для скилла repasar
        hora(ctx, f"2026-12-{dia}T10:00:00Z")
        run("vocab", "review", "1", "fallo")
    hora(ctx, "2026-12-20T10:00:00Z")
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("RU→ES", "билет", "el billete", "___") + " | провалов: 3"]
def test_completar():
    assert textin.completar("Compré el ___ en la estación.", "el billete") == "Compré el billete en la estación."
    assert textin.completar("Bebo ___ fría.", "el agua (f.)") == "Bebo agua fría."
    assert textin.completar("¿Vas a ___ el tren?", "coger") == "¿Vas a [coger] el tren?"
def test_ejemplos_por_turno():
    p = {"id": 1, "dir": "ru_es", "es": "el billete", "ru": ["билет"], "ejemplos": ["A ___.", "B ___."]}
    assert [vocab._tarjeta(p, n)["ejemplo"] for n in range(3)] == ["A ___.", "B ___.", "A ___."]
def test_limite_nuevos(poner_palabras, run):
    poner_palabras(*N(12))
    assert len(due_ids(run)) == 10
    for i in (1, 2, 3): run("vocab", "review", str(i), "ok")
    assert len(due_ids(run)) == 7  # оцененные сегодня ушли в расписание до 13.12, остаток лимита 7
def test_tamano_y_orden(poner_palabras, run, ctx):
    poner_palabras(*N(20)); vencer(ctx, run, range(1, 21)); poner_palabras(B)
    assert due_ids(run) == list(range(1, 16))  # 15 со сроком, новое слово 21 не влезло
def test_nuevas_del_ultimo_clase(poner_palabras, run, ctx):
    poner_palabras(*N(2), clase_id="c1"); poner_palabras(B, clase_id="c2")
    poner_palabras({"es": "la vía", "ru": ["путь"]}, clase_id="c1")
    store.write_cycle(ctx, lambda d: d.state["clases"].extend(
        {"id": c, "t": "2026-12-10T10:00:00Z", "temas": []} for c in ("c1", "c2", "c3")))
    vencer(ctx, run, [1])
    assert due_ids(run) == [1, 3, 4, 2]  # сначала срок; новые: последний урок со словами c2 (c3 без слов), затем по убыванию id
def test_plazo_en_dia_local(poner_palabras, run, ctx):
    poner_palabras(B)
    c = Card(card_id=1, state=State.Review, stability=2.0, difficulty=5.0,
             due=datetime(2026, 12, 12, 4, 30, tzinfo=timezone.utc))
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(fsrs=c.to_dict()))
    assert due_ids(run) == []  # Мадрид: срок 12.12 05:30, сегодня 11.12
    ctx.tz = ZoneInfo("America/New_York")
    assert due_ids(run) == [1]  # Нью-Йорк: срок 11.12 23:30, сегодня 11.12
def test_primer_repaso_0030(poner_palabras, run, ctx, tdir):
    poner_palabras(B); hora(ctx, "2026-12-11T23:30:00Z")  # 00:30 12.12 в Мадриде - еще день 11.12
    run("vocab", "review", "1", "ok")
    assert leer(tdir)["palabras"][0]["primer_repaso"] == "2026-12-11"
def test_modo_anki(poner_palabras, run, ctx, tdir):
    poner_palabras(*N(2)); run("vocab", "review", "1", "facil")  # срок через 8 дней
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(vocab_modo="anki"))
    antes = arbol_datos(tdir)
    code, out = run("vocab", "review", "2", "ok")
    assert (code, out.strip(), arbol_datos(tdir)) == (0, "в режиме anki повтор в чате не записывается", antes)
    assert run("vocab", "due")[1].splitlines()[0] == "режим anki: этот повтор в Anki не засчитается"
    assert due_ids(run) == [2, 1]
def test_vuelta_de_anki(poner_palabras, run, ctx, tdir):  # как после миграции задачи 16: fsrs null, старый primer_repaso
    poner_palabras(*N(12))
    store.write_cycle(ctx, lambda d: [p.update(primer_repaso="2026-11-01") for p in d.vocab["palabras"]])
    assert len(due_ids(run)) == 10
    run("vocab", "review", "1", "ok")
    assert leer(tdir)["palabras"][0]["primer_repaso"] == "2026-12-11" and len(due_ids(run)) == 9
def test_count_due(poner_palabras, run, ctx):
    poner_palabras(*N(32)); vencer(ctx, run, range(1, 21))
    d = store.load(ctx)
    assert vocab.count_due(d, ctx) == 30  # 20 со сроком + 10 новых, без SESSION_MAX
    d.state["perfil"]["vocab_modo"] = "anki"
    assert vocab.count_due(d, ctx) == 0
def test_review_rechazos(poner_palabras, run, tdir):
    poner_palabras(B); antes = arbol_datos(tdir)
    code, out = run("vocab", "review", "9", "ok")
    assert (code, out.strip(), arbol_datos(tdir)) == (11, "нет слова с номером 9 (код 11)", antes)
    assert run("vocab", "review", "1", "bien")[0] == 10
