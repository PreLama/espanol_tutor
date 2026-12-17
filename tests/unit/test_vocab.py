import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fsrs import Card, State

from conftest import SIN_LOG, arbol, vocab_de
from tutorlib import dias, memoria, store, textin, vocab
from tutorlib.codigos import TutorError

B = {"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el ___ en la estación."}
CAP = ({"es": "el capital", "ru": ["капитал"]}, {"es": "la capital", "ru": ["столица"]})
def leer(tdir, name="vocab"): return vocab_de(tdir) if name == "vocab" else json.loads((tdir / ".tutor" / name).read_text())

def test_tarjeta_nueva(poner_palabras, tdir):
    poner_palabras(B, clase_id="c1")
    v = leer(tdir); p = v["palabras"][0]
    assert (p["id"], v["next_id"], p["ejemplos"], p["tags"]) == (1, 2, [B["ejemplo"]], [])
    assert (p["fsrs"], p["fsrs_prod"], p["prod_abierta"], p["primer_repaso"], p["anki_id"], p["anki_borrada"]) == (
        None, None, False, None, None, False)
    assert (p["etiquetas"], p["suspendida"], "dir" in p) == ([], False, False)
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
    assert [p["es"] for p in v] == ["el agua (f.)", "el capital", "la capital", "el andén"]  # артикль дополняет
    assert v[3]["ru"] == ["перрон", "платформа"]
def test_varias_coincidencias(poner_palabras, tdir):
    poner_palabras(*CAP)
    with pytest.raises(textin.Invalid) as e:
        vocab.add_or_merge(leer(tdir), {"es": "capital", "ru": ["x"]}, "t", "f", None)
    assert e.value.msg == "несколько слов подходят: el capital, la capital; укажи слово с артиклем"
def test_fusion_conserva_estado(poner_palabras, tdir, ctx):
    poner_palabras(B)
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(fsrs={"x": 1}, prod_abierta=True, anki_id=7))
    poner_palabras({"es": "billete", "ru": ["проездной"]}, clase_id="c2")
    p = leer(tdir)["palabras"][0]
    assert (p["fsrs"], p["prod_abierta"], p["anki_id"], p["fuente"], p["clase_id"]) == ({"x": 1}, True, 7, "clase 2026-12-11", None)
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
    poner_palabras(*CAP); antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "quitar", es)
    assert (code, out.strip(), arbol(tdir, SIN_LOG)) == (11, linea, antes)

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
    assert v["repasos"] == [{"t": "2026-12-11T10:00:00Z", "palabra": 1, "tarjeta": "rec", "r": res, "rating": rating, "src": "chat",
                             "antes": None, "primer": None}]
    assert v["palabras"][0]["prod_abierta"] is False   # facil в первый день: S 8,3, но день с оценкой один - RU-ES закрыта
def test_linea_y_tarjetas(poner_palabras, run, ctx, tdir):
    assert run("vocab", "due")[1].strip() == "сейчас повторять нечего"
    poner_palabras(B)
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("ES→RU", "el billete", "билет", "billete")]
    vencer(ctx, run, [1])
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("ES→RU", "el billete", "билет", "billete")]
    run("vocab", "review", "1", "ok")
    for dia in ("12", "14", "16"):              # третий провал подряд - пометка для скилла repasar
        hora(ctx, f"2026-12-{dia}T10:00:00Z")
        run("vocab", "review", "1", "fallo")
    hora(ctx, "2026-12-20T10:00:00Z")
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("ES→RU", "el billete", "билет", "billete") + " | провалов: 3"]
    lejos = Card(card_id=1, state=State.Review, stability=30.0, difficulty=5.0, due=datetime(2027, 3, 1, tzinfo=timezone.utc),
                 last_review=datetime(2026, 12, 1, tzinfo=timezone.utc))
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(fsrs=lejos.to_dict(), prod_abierta=True))
    assert run("vocab", "due")[1].splitlines() == [LINEA.format("RU→ES", "билет", "el billete", "___")]   # новая RU-ES
    assert run("vocab", "review", "1", "ok")[1].splitlines()[0] == "записано: good"   # без --tarjeta - карточка из очереди
    p = leer(tdir)["palabras"][0]
    assert (p["fsrs"], leer(tdir)["repasos"][-1]["tarjeta"]) == (lejos.to_dict(), "prod") and p["fsrs_prod"]
def test_completar():
    assert textin.completar("Compré el ___ en la estación.", "el billete") == "Compré el billete en la estación."
    assert textin.completar("Bebo ___ fría.", "el agua (f.)") == "Bebo agua fría."
    assert textin.completar("¿Vas a ___ el tren?", "coger") == "¿Vas a [coger] el tren?"
def test_forma_en_llaves():
    v = {"palabras": [], "next_id": 1}
    w = {"es": "llevar las redes sociales", "ru": ["вести соцсети"], "ejemplo": "En mi empresa yo ___."}
    vocab.add_or_merge(v, w, "t", "f", None)
    p = vocab.add_or_merge(v, {**w, "ejemplo": "En mi empresa yo {llevo las redes sociales}."}, "t", "f", None)
    assert p["ejemplos"] == ["En mi empresa yo {llevo las redes sociales}."]  # старый пример без формы уточнен, не задвоен
    assert vocab._tarjeta(p)["ejemplo"] == "En mi empresa yo llevo las redes sociales."
    r = vocab._tarjeta(p, "prod")
    assert (r["ejemplo"], r["respuesta"]) == ("En mi empresa yo ___.", "llevar las redes sociales (во фразе: llevo las redes sociales)")
    b = {"id": 2, "es": "el billete", "ru": ["билет"], "ejemplos": ["Compré el {billete}."]}
    assert (vocab._tarjeta(b, "prod")["ejemplo"], vocab._tarjeta(b, "prod")["respuesta"]) == ("Compré el ___.", "el billete")
def test_ejemplos_por_turno():
    p = {"id": 1, "es": "el billete", "ru": ["билет"], "ejemplos": ["A ___.", "B ___."]}
    assert [vocab._tarjeta(p, "prod", n)["ejemplo"] for n in range(3)] == ["A ___.", "B ___.", "A ___."]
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
    antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "review", "2", "ok")
    assert (code, out.strip(), arbol(tdir, SIN_LOG)) == (11, "в режиме anki повтор в чате не записывается (код 11)", antes)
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
    poner_palabras(B); antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "review", "9", "ok")
    assert (code, out.strip(), arbol(tdir, SIN_LOG)) == (11, "слова с номером 9 нет в словаре: возможно, его убрали (код 11)", antes)
    assert run("vocab", "review", "1", "bien")[0] == 10
def test_due_dice_cuantas_nuevas_esperan(poner_palabras, run):   # «нечего» при исчерпанном лимите не значит «слов нет»
    poner_palabras(*N(12))
    lineas = run("vocab", "due")[1].splitlines()
    assert sum(" | " in l for l in lineas) == 10 and "очереди" not in lineas[-1]   # при карточках строка не нужна
    assert all(run("vocab", "review", l.split(" | ")[0], "ok")[0] == 0 for l in lineas)
    assert run("vocab", "due")[1].splitlines() == ["сейчас повторять нечего", "новых слов в очереди: 2, придут в следующие дни, не больше 10 в день"]

def test_frase_no_se_funde_con_ultima_palabra(poner_palabras, tdir):
    poner_palabras({"es": "la casa blanca", "ru": ["белый дом"]}, {"es": "casa blanca", "ru": ["x"]}, {"es": "blanca", "ru": ["белая"]})
    pal = leer(tdir)["palabras"]   # определенный артикль у фразы слово не меняет, последнее слово фразы - другое слово
    assert [(p["es"], p["ru"]) for p in pal] == [("la casa blanca", ["белый дом", "x"]), ("blanca", ["белая"])]
def test_indice_como_find(poner_palabras, tdir):
    poner_palabras(B, *CAP)
    v = leer(tdir); idx = vocab.indice(v)
    assert all(vocab.find(v, es, idx) == vocab.find(v, es) for es in ("billete", "el billete", "capital", "la capital", "x"))
    vocab.add_or_merge(v, {"es": "la casa", "ru": ["дом"]}, "t", "f", None, idx)
    assert [p["es"] for p in vocab.find(v, "casa", idx)] == ["la casa"]
def test_ru_ye_y_yo(poner_palabras, tdir):
    poner_palabras({"es": "el árbol", "ru": ["ёлка"]}, {"es": "el árbol", "ru": ["елка", "дерево"]})
    assert leer(tdir)["palabras"][0]["ru"] == ["ёлка", "дерево"]
def test_retry_tras_fallo_se_registra(poner_palabras, run, tdir):   # аудит #8: верный ответ сразу после провала не теряется
    poner_palabras(B)
    run("vocab", "review", "1", "fallo")
    assert run("vocab", "review", "1", "fallo")[1].splitlines()[0] == "уже записано"   # тот же исход - дубль
    assert run("vocab", "review", "1", "ok")[1].splitlines()[0] == "записано: good"     # другой исход - исправление
    v = leer(tdir)
    assert [r["r"] for r in v["repasos"]] == ["fallo", "deshacer", "ok"]   # журнал только дописывается
    assert [r["r"] for r in memoria.vivas(v["repasos"])] == ["ok"] and v["repasos"][-1]["antes"] is None
    assert Card.from_dict(v["palabras"][0]["fsrs"]).due == datetime(2026, 12, 13, 10, tzinfo=timezone.utc)   # ok с нуля: 2 дня
def MJ(ids, **kw): return json.dumps([dict({"id": i, "campo": 4, "tags": ["sustantivo", "nivel_a1"]}, **kw) for i in ids])
@pytest.mark.parametrize("raw", ["{", "[" * 100000, "[]", '[1]'])
def test_marcar_json_malo(poner_palabras, run, tdir, raw):
    poner_palabras(B); antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "marcar", "--json", raw)
    assert code == 10 and arbol(tdir, SIN_LOG) == antes
@pytest.mark.parametrize("campo", [4.0, [1], {}, True, "4"])
def test_marcar_campo_estricto(poner_palabras, run, tdir, campo):
    poner_palabras(B); antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "marcar", "--json", MJ([1], campo=campo))
    assert code == 10 and "campo" in out and arbol(tdir, SIN_LOG) == antes
def test_marcar_id_bool_y_duplicados(poner_palabras, run, tdir):
    poner_palabras(B); antes = arbol(tdir, SIN_LOG)
    assert run("vocab", "marcar", "--json", MJ([True]))[0] == 10
    code, out = run("vocab", "marcar", "--json", MJ([1, 1]))
    assert code == 10 and "дважды" in out and arbol(tdir, SIN_LOG) == antes
def test_marcar_id_desconocido(poner_palabras, run, tdir):
    poner_palabras(B, CAP[1]); antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "marcar", "--json", MJ([1, 7, 9]))
    assert code == 11 and "7, 9" in out and arbol(tdir, SIN_LOG) == antes
def test_marcar_resto(poner_palabras, run):
    poner_palabras(B, CAP[1])
    assert run("vocab", "marcar", "--json", MJ([1]))[1].startswith("размечено слов: 1, осталось 1")
def test_sin_marcar_truncado(poner_palabras, run, ctx):
    poner_palabras(*N(ctx.cfg.SIN_MARCAR_MAX + 2))
    out = run("vocab", "sin_marcar")[1].splitlines()
    assert out[ctx.cfg.SIN_MARCAR_MAX] == "и еще 2: после разметки вызови снова"
def test_review_modo_anki_sin_ruido(poner_palabras, run, ctx):
    poner_palabras(B)
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(vocab_modo="anki"))
    with pytest.raises(TutorError):
        vocab.review(store.load(ctx), 1, "ok", ctx)
    assert run("vocab", "due")[1].splitlines()[0].startswith("режим anki")
    assert run("vocab", "due")[1].splitlines()[1].startswith("1 | ")   # слова есть: «нечего» не пишется


def test_frase_con_articulo_definido():   # «los pantalones cortos» = «pantalones cortos», «un poco de» != «poco de»
    v = {"palabras": [{"id": 1, "es": "los pantalones cortos"}, {"id": 2, "es": "fin de semana"}, {"id": 3, "es": "un poco de"}],
         "repasos": [], "next_id": 4}
    assert [p["id"] for p in vocab.find(v, "pantalones cortos")] == [1]
    assert [p["id"] for p in vocab.find(v, "el fin de semana")] == [2]
    assert vocab.find(v, "poco de") == [] and [p["id"] for p in vocab.find(v, "un poco de")] == [3]


def test_homografos_con_nota():
    v = {"palabras": [{"id": 1, "es": "banco (asiento)"}, {"id": 2, "es": "banco (dinero)"}], "repasos": [], "next_id": 3}
    assert [p["id"] for p in vocab.find(v, "banco (dinero)")] == [2]



def test_quitar_sin_letras(run, ru_line):   # слово без букв: подсказка, а не трассировка
    code, out = run("vocab", "quitar", "--", "?!")
    assert code == 10 and "в слове нет букв" in ru_line(out, 10)
