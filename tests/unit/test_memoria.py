import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from fsrs import Card, State

from conftest import SIN_LOG, arbol, vocab_de
from tutorlib import anki, lexico, memoria, store, textin, vocab, vocabdb
from tutorlib.codigos import TutorError

H = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)   # часы ctx
B = {"es": "el billete", "ru": ["билет"], "ejemplo": "Compré el ___ en la estación."}


def card(pid, s, hace, vence, d=5.0):   # состояние повторенной карточки: last_review hace дней назад, срок через vence дней
    return Card(card_id=pid, state=State.Review, stability=s, difficulty=d, last_review=H - timedelta(days=hace),
                due=H + timedelta(days=vence)).to_dict()


def N(n): return [{"es": f"la cosa{i}", "ru": [f"вещь{i}"]} for i in range(n)]
def hora(ctx, dt): ctx.clock = lambda: dt
def todas(ctx, f): store.write_cycle(ctx, lambda d: [f(p) for p in d.vocab["palabras"]])
def cola(ctx): return [(e["p"]["id"], e["tarjeta"], e["nueva"]) for e in memoria.cola(store.load(ctx), ctx)]
def palabra(ctx, pid=1): return next(p for p in store.load(ctx).vocab["palabras"] if p["id"] == pid)
def fila(t, pid, r, **kw): return {"t": t, "palabra": pid, "r": r, **kw}


def base_vieja(ctx, palabras, repasos=()):
    """Папка после этапа 1: vocab.db схемы 1, у слов dir и одно состояние fsrs."""
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(nombre="Zoe"))
    db = ctx.tdir / "vocab.db"
    db.unlink()
    sqlite3.connect(db).close()
    vocabdb.escribir(db, {"palabras": palabras, "repasos": list(repasos), "next_id": max(p["id"] for p in palabras) + 1}, None)
    with closing(sqlite3.connect(db)) as c, c:
        c.execute("UPDATE meta SET v = '1' WHERE k = 'schema'")


FORMA = {"inf": "tener", "tiempo": "indefinido", "persona": "ellos"}
VIEJAS = [{"id": 1, "es": "la casa", "ru": ["дом"], "ejemplos": [], "fsrs": card(1, 3.0, 1, 2), "dir": "ru_es"},
          {"id": 2, "es": "el perro", "ru": ["собака"], "ejemplos": [], "fsrs": card(2, 30.0, 10, 20), "dir": "es_ru"},
          {"id": 3, "es": "tuvieron", "ru": ["tener"], "ejemplos": ["No ___."], "fsrs": card(3, 4.0, 1, 3), "dir": "ru_es",
           "forma": FORMA},
          {"id": 4, "es": "el gato", "ru": ["кот"], "ejemplos": [], "fsrs": None, "dir": "es_ru"}]
REP_VIEJO = [{"t": "2026-12-10T10:00:00Z", "palabra": 1, "r": "ok", "rating": "good"}]


def test_paso_dos_tarjetas(ctx):
    base_vieja(ctx, json.loads(json.dumps(VIEJAS)), REP_VIEJO)
    p = {x["id"]: x for x in store.load(ctx).vocab["palabras"]}   # в памяти при чтении, база не тронута
    assert all("dir" not in x and x["etiquetas"] == [] and x["suspendida"] is False for x in p.values())
    assert (p[1]["fsrs"], p[1]["fsrs_prod"], p[1]["prod_abierta"]) == (VIEJAS[0]["fsrs"], None, False)
    assert (p[2]["fsrs"], p[2]["fsrs_prod"], p[2]["prod_abierta"]) == (VIEJAS[1]["fsrs"], None, True)   # S 30 >= 7
    assert (p[3]["fsrs"], p[3]["fsrs_prod"], p[3]["prod_abierta"]) == (None, VIEJAS[2]["fsrs"], True)   # форма: состояние - RU-ES
    assert (p[4]["fsrs"], p[4]["fsrs_prod"], p[4]["prod_abierta"]) == (None, None, False)
    assert [memoria.tarjetas(p[i]) for i in (1, 2, 3)] == [("rec",), ("rec", "prod"), ("prod",)]
    with closing(sqlite3.connect(ctx.tdir / "vocab.db")) as c:
        assert c.execute("SELECT v FROM meta WHERE k = 'schema'").fetchall() == [("1",)]
    store.write_cycle(ctx, lambda d: None)
    [pre] = [x for x in store._snaps(ctx) if x.name.endswith(store.PREMIG)]
    with closing(sqlite3.connect(pre / "vocab.db")) as c:   # снимок -premig - до шага
        assert json.loads(c.execute("SELECT datos FROM palabras WHERE id = 1").fetchone()[0])["dir"] == "ru_es"
    v = vocab_de(ctx.root)
    assert v["palabras"] == list(p.values()) and v["repasos"] == REP_VIEJO   # старые строки журнала как были
    with closing(sqlite3.connect(ctx.tdir / "vocab.db")) as c:
        assert c.execute("SELECT v FROM meta WHERE k = 'schema'").fetchall() == [(str(vocabdb.SCHEMA),)] == [("2",)]


def test_traslado_sin_avalancha(ctx):   # 300 прочных слов после переноса: RU-ES открыты все, новых в день - не больше лимита
    viejas = [{"id": i, "es": f"el viejo{i}", "ru": ["вещь"], "ejemplos": [], "fsrs": card(i, 7.0 + i, 5, 30), "dir": "es_ru"}
              for i in range(1, 301)]
    base_vieja(ctx, viejas)
    store.write_cycle(ctx, lambda d: None)
    assert all(p["prod_abierta"] for p in store.load(ctx).vocab["palabras"])
    c = cola(ctx)
    assert c == [(i, "prod", True) for i in range(300, 290, -1)]   # первыми - самые прочные в узнавании
    assert memoria.nuevas_pendientes(store.load(ctx)) == 0   # RU-ES известных слов - не «новые слова» в строке due
    store.write_cycle(ctx, lambda d: [vocab.add_or_merge(d.vocab, w, "2026-12-11T10:00:00Z", "clase", None) for w in N(20)])
    c = cola(ctx)   # пополам: 5 RU-ES и 5 новых слов
    assert [x[1] for x in c] == ["prod"] * 5 + ["rec"] * 5 and [x[0] for x in c[5:]] == [320, 319, 318, 317, 316]


def test_orden_por_rr(poner_palabras, ctx):
    poner_palabras(*N(3))
    estados = {1: card(1, 10.0, 10, 0), 2: card(2, 50.0, 5, -1), 3: card(3, 1.0, 5, 0)}
    todas(ctx, lambda p: p.update(fsrs=estados[p["id"]]))
    q = memoria.cola(store.load(ctx), ctx)
    assert [e["p"]["id"] for e in q] == [3, 1, 2]   # не по сроку и не по id
    assert [e["rr"] for e in q] == sorted(e["rr"] for e in q) and q[1]["rr"] == pytest.approx(0.9)


def test_hermanas_no_el_mismo_dia(poner_palabras, run, ctx, rev):
    poner_palabras(B)
    todas(ctx, lambda p: p.update(fsrs=card(1, 10.0, 10, 0), fsrs_prod=card(1, 3.0, 6, -3), prod_abierta=True))
    assert cola(ctx) == [(1, "prod", False)]   # обе к сроку: идет одна, с меньшей rr
    assert rev(1, "ok")
    p = palabra(ctx)
    assert p["fsrs"] == card(1, 10.0, 10, 0) and p["fsrs_prod"]["last_review"].startswith("2026-12-11")
    assert cola(ctx) == []   # узнавание ждет завтра
    hora(ctx, H + timedelta(days=1))
    assert cola(ctx) == [(1, "rec", False)]


def test_nueva_rues_espera_si_el_reconocimiento_vence(poner_palabras, ctx):
    poner_palabras(B)
    todas(ctx, lambda p: p.update(fsrs=card(1, 10.0, 10, 0), prod_abierta=True))
    assert cola(ctx) == [(1, "rec", False)]


@pytest.mark.parametrize("vencidas,nuevas", [(30, 0), (20, 1)])
def test_presupuesto_de_minutos(poner_palabras, ctx, vencidas, nuevas):   # 5 минут по 12 с - 25 карточек, новая стоит 3
    poner_palabras(*N(vencidas + 5))
    todas(ctx, lambda p: p.update(fsrs=card(p["id"], 10.0, 10, 0)) if p["id"] <= vencidas else None)
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(minutos_dia=5))
    c = cola(ctx)
    assert len(c) == vencidas + nuevas and sum(x[2] for x in c) == nuevas   # завал: новые стоят


def test_presupuesto_por_tiempo_de_respuesta(poner_palabras, ctx):
    poner_palabras(*N(35))
    todas(ctx, lambda p: p.update(fsrs=card(p["id"], 10.0, 10, 0)) if p["id"] <= 20 else None)
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(minutos_dia=5))
    assert sum(x[2] for x in cola(ctx)) == 1
    lentas = [fila("2026-12-01T10:00:00Z", 1, "ok", src="panel", ms=6000, practica=True)] * 3   # 6 с на карточку: 50
    store.write_cycle(ctx, lambda d: d.vocab["repasos"].extend(lentas))
    assert sum(x[2] for x in cola(ctx)) == 10


def test_mitades_del_dia_tras_responder(poner_palabras, run, ctx, rev):   # половины - от дня, а не от остатка после подхода
    poner_palabras(*N(27))   # 12 к сроку, 10 открытых RU-ES, 5 новых слов
    def estado_(p):
        if p["id"] <= 12:
            p.update(fsrs=card(p["id"], 10.0, 10, 0))
        elif p["id"] <= 22:
            p.update(fsrs=card(p["id"], 30.0, 1, 20), prod_abierta=True)
    todas(ctx, estado_)
    hoy = cola(ctx)
    assert [t for _, t, _ in hoy[:15]] == ["rec"] * 12 + ["prod"] * 3   # сначала 12 к сроку, затем новые RU-ES
    for i, _, _ in hoy[:15]:
        rev(i, "ok")
    assert [x[1:] for x in cola(ctx)] == [("prod", True)] * 2 + [("rec", True)] * 5   # за день 5 и 5


def test_nuevas_respondidas_no_liberan_presupuesto(poner_palabras, run, ctx, rev):   # 15 минут: 75 карточек, 60 к сроку - 5 новых
    poner_palabras(*N(80))
    todas(ctx, lambda p: p.update(fsrs=card(p["id"], 10.0, 10, 0)) if p["id"] <= 60 else None)
    nuevas = [x[0] for x in cola(ctx) if x[2]]
    assert len(nuevas) == 5
    for i in nuevas + list(range(1, 11)):
        assert rev(i, "ok")
    assert [x for x in cola(ctx) if x[2]] == []


def test_pausa_fuera_de_la_cola(poner_palabras, ctx):
    poner_palabras(*N(2))
    store.write_cycle(ctx, lambda d: vocab.suspender(d.vocab["palabras"][0]))
    assert cola(ctx) == [(2, "rec", True)] and memoria.nuevas_pendientes(store.load(ctx)) == 1


def test_primera_nota_del_dia_y_practica(poner_palabras, run, ctx, tdir, rev):
    poner_palabras(B)
    rev(1, "fallo")
    tras_fallo = palabra(ctx)["fsrs"]
    hora(ctx, H + timedelta(minutes=5))   # возврат провала в сессии
    assert rev(1, "ok")["practica"] is True   # без расписания: карточка уже оценена сегодня
    v = vocab_de(tdir)
    assert v["palabras"][0]["fsrs"] == tras_fallo and v["repasos"][-1]["practica"] is True and "antes" not in v["repasos"][-1]
    assert cola(ctx) == []
    hora(ctx, H + timedelta(days=1))
    assert rev(1, "ok")["rating"] == "good"
    r = vocab_de(tdir)["repasos"][-1]
    assert r["antes"] == tras_fallo and 0 < r["rr"] < 1 and "practica" not in r


def test_respuesta_de_manana_cuenta_como_un_dia(poner_palabras, ctx, rev):   # вечерняя карточка, ответ <24 ч: не краткосрочная ветка FSRS
    poner_palabras(B)
    rev(1, "ok")
    tras = palabra(ctx)["fsrs"]
    hora(ctx, H + timedelta(hours=20))
    f = rev(1, "ok")
    manana = palabra(ctx)["fsrs"]
    hora(ctx, H + timedelta(days=1))
    otra = Card.from_dict(tras)
    otra, _ = memoria.SCHEDULER.review_card(otra, memoria.RATING["ok"], review_datetime=H + timedelta(days=1))
    assert manana["stability"] == otra.stability and manana["last_review"] == otra.to_dict()["last_review"]
    assert f["t"] == memoria.dias.utc_iso(H + timedelta(hours=20)) and f["calc"] == memoria.dias.utc_iso(H + timedelta(days=1))
    por_log, _ = memoria.reconstruir(palabra(ctx), "rec", store.load(ctx).vocab["repasos"], ctx)
    assert por_log == manana   # повтор журнала дает то же состояние
    store.write_cycle(ctx, lambda d: memoria.deshacer(d, 1, ctx))   # отмена работает и со сдвинутым временем расчета
    assert palabra(ctx)["fsrs"] == tras


def test_clave_idempotente(poner_palabras, ctx, tdir):
    poner_palabras(B)
    def panel(d, res="ok"):
        return memoria.review(d, 1, res, ctx, src="panel", ms=4200, resp="billete", clave="k1")
    a = store.write_cycle(ctx, panel)[0]
    b = store.write_cycle(ctx, lambda d: panel(d, "fallo"))[0]   # повтор запроса: прежний результат, без записи
    v = vocab_de(tdir)
    assert a == b == v["repasos"][0] and len(v["repasos"]) == 1
    assert (a["src"], a["ms"], a["resp"], a["clave"], a["rating"]) == ("panel", 4200, "billete", "k1", "good")
    c = store.write_cycle(ctx, lambda d: memoria.review(d, 1, "fallo", ctx, src="panel", clave="k2"))[0]
    assert c["practica"] is True   # панель без окна исправления: второй ответ за день - повтор без расписания


def test_deshacer(poner_palabras, run, ctx, tdir, rev):
    poner_palabras(B)
    rev(1, "ok")
    primero = palabra(ctx)["fsrs"]
    hora(ctx, H + timedelta(days=3))
    rev(1, "facil")   # S выше 7: открывает RU-ES
    assert palabra(ctx)["prod_abierta"] is True
    f = store.write_cycle(ctx, lambda d: memoria.deshacer(d, 1, ctx))[0]
    p = palabra(ctx)
    assert (f["r"], p["fsrs"], p["prod_abierta"], p["primer_repaso"]) == ("facil", primero, False, "2026-12-11")
    store.write_cycle(ctx, lambda d: memoria.deshacer(d, 1, ctx))
    p, v = palabra(ctx), vocab_de(tdir)
    assert (p["fsrs"], p["primer_repaso"]) == (None, None)
    assert [r["r"] for r in v["repasos"]] == ["ok", "facil", "deshacer", "deshacer"] and memoria.vivas(v["repasos"]) == []
    assert cola(ctx) == [(1, "rec", True)]   # снова новое, и лимит новых не съеден
    antes = arbol(tdir, SIN_LOG)
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, lambda d: memoria.deshacer(d, 1, ctx))
    assert e.value.code == 11 and arbol(tdir, SIN_LOG) == antes


def test_deshacer_tras_volver_de_anki(poner_palabras, run, ctx, fake_anki, rev):   # старое состояние не вернется поверх ответа из Anki
    poner_palabras(B)
    hora(ctx, H - timedelta(days=3))
    rev(1, "ok")
    hora(ctx, H)
    nid = fake_anki.add_nota({"es": "el billete"})
    fake_anki.tarjetas[-1]["reviews"] = [{"id": int((H - timedelta(days=1)).timestamp()) * 1000, "ease": 3, "type": 1}]
    store.write_cycle(ctx, lambda d: (d.vocab["palabras"][0].update(anki_id=nid),
                                      d.state["perfil"].update(vocab_modo="anki", anki_perfil="Usuario 1")))
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0
    despues = palabra(ctx)["fsrs"]
    assert despues["last_review"].startswith("2026-12-10")
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, lambda d: memoria.deshacer(d, 1, ctx))
    assert e.value.code == 11 and palabra(ctx)["fsrs"] == despues


def test_deshacer_y_repetir_en_el_mismo_segundo():   # гасится только прежняя строка, новая с тем же t остается
    rep = [fila("2026-12-11T10:00:00Z", 1, "ok", tarjeta="rec", antes=None),
           fila("2026-12-11T10:00:00Z", 1, "deshacer", tarjeta="rec", anula="2026-12-11T10:00:00Z", practica=True),
           fila("2026-12-11T10:00:00Z", 1, "fallo", tarjeta="rec", antes=None)]
    assert [r["r"] for r in memoria.vivas(rep)] == ["fallo"]


def test_tarjeta_explicita(poner_palabras, run, ctx, ru_line, rev):
    poner_palabras(B)
    with pytest.raises(TutorError) as e:
        rev(1, "ok", "prod")
    assert e.value.code == 10 and "еще закрыта" in e.value.line
    store.write_cycle(ctx, lambda d: vocab.add_forma(d.vocab, dict(FORMA, forma="tuvieron", frase="No ___."), "t", "f", None))
    with pytest.raises(TutorError) as e:
        rev(2, "ok", "rec")
    assert e.value.code == 10 and "только карточка RU-ES" in e.value.line


def test_cola_p():
    assert memoria.cola_p([0.9] * 8, 3) == pytest.approx(0.03809, abs=1e-5)
    assert memoria.cola_p([0.9] * 8, 4) == pytest.approx(0.00502, abs=1e-5)
    assert memoria.cola_p([0.5, 0.5], 1) == 0.75 and memoria.cola_p([], 0) == 1.0


def test_debil_y_sanguijuela():
    p = {"id": 1, "es": "la casa", "fsrs": card(1, 3.0, 1, 2), "prod_abierta": False}
    def log(rr):
        return [fila("2026-12-01T10:00:00Z", 1, "fallo", tarjeta="rec", antes=None)] + \
               [fila(f"2026-12-0{i}T10:00:00Z", 1, r, tarjeta="rec", antes={}, rr=rr) for i, r in
                enumerate(("ok", "fallo", "fallo", "fallo"), 2)]
    a = memoria.analisis_palabra(p, log(0.95), H)
    c = a["tarjetas"]["rec"]
    assert (c["reps"], c["lapsos"], c["fallos"], c["s"]) == (5, 3, 0.75, 3.0)
    assert c["p"] == pytest.approx(4 * 0.05 ** 3 * 0.95 + 0.05 ** 4) and a["tags"] == ["aprendiendo", "debil", "sanguijuela"]
    assert memoria.analisis_palabra(p, log(0.3), H)["tags"] == ["aprendiendo"]   # провалы ожидались: слово не слабое
    corto = log(0.95)[:3] + [fila("2026-12-09T10:00:00Z", 1, "fallo", tarjeta="rec", practica=True)]
    assert memoria.analisis_palabra(p, corto, H)["tarjetas"]["rec"]["p"] == 1.0   # 2 оценки - мало; practica не в счет


def test_autotags_y_brecha():
    madura = {"id": 1, "fsrs": card(1, 30.0, 1, 20), "fsrs_prod": card(1, 25.0, 1, 20), "prod_abierta": True, "suspendida": True}
    a = memoria.analisis_palabra(madura, [], H)
    assert (a["tags"], a["brecha_s"]) == (["madura", "en_pausa"], 5.0)
    assert memoria.analisis_palabra({"id": 2, "fsrs": None}, [], H)["tags"] == ["nueva"]
    assert memoria.analisis_palabra({"id": 3, "fsrs": card(3, 30.0, 1, 20), "prod_abierta": True}, [], H)["tags"] == ["aprendiendo"]


def test_rr_como_py_fsrs():
    for s in (0.5, 3.0, 40.0):
        c = Card(card_id=1, state=State.Review, stability=s, difficulty=5.0, last_review=H, due=H)
        for n in (0, 1, 5, 30):
            ahora = H + timedelta(days=n)
            assert memoria.rr(c.to_dict(), ahora) == pytest.approx(memoria.SCHEDULER.get_card_retrievability(c, ahora), rel=1e-12)
        r = [memoria.rr(c.to_dict(), H + timedelta(days=x)) for x in (1, 1.5, 2)]
        assert r[0] > r[1] > r[2]   # внутри дня без ступеньки
    assert memoria.rr(None, H) is None


def test_ejercicio_adelanta(poner_palabras, run, ctx, tdir, rev):
    poner_palabras(B)
    rev(1, "ok")   # срок 13.12
    antes = palabra(ctx)["fsrs"]
    hora(ctx, H + timedelta(hours=2))
    code, out = run("resultado", "indefinido", "fallo", "--error", "lexico", "--palabra", "el billete")
    assert (code, out.strip()) == (0, "записано: indefinido fallo, статус visto, ошибок 1; на ближайший повтор: el billete")
    assert store.load(ctx).errores[-1]["palabras"] == [1]
    p = palabra(ctx)
    assert p["fsrs"] == {**antes, "due": "2026-12-11T12:00:00+00:00"}   # срок сейчас, оценки FSRS нет
    assert vocab_de(tdir)["repasos"][-1] == {"t": "2026-12-11T12:00:00Z", "palabra": 1, "tarjeta": "rec", "r": "adelantar",
                                            "ej": "fallo", "src": "ejercicio", "practica": True}
    hora(ctx, H + timedelta(days=1))
    assert cola(ctx) == [(1, "rec", False)]   # без ошибки срок был бы 13.12


def test_error_y_ok_con_palabra(poner_palabras, run, ctx, tdir, ru_line, rev):
    poner_palabras(B)
    rev(1, "ok")
    due = palabra(ctx)["fsrs"]["due"]
    assert run("resultado", "indefinido", "ok", "--palabra", "1")[0] == 0
    assert palabra(ctx)["fsrs"]["due"] == due and vocab_de(tdir)["repasos"][-1]["r"] == "visto"
    assert run("error", "lexico", "--palabra", "1")[1].splitlines()[0] == "записано ошибок: 1; на ближайший повтор: el billete"
    assert store.load(ctx).errores[-1] == {"t": "2026-12-11T10:00:00Z", "sub": "lexico", "tema": None, "clase_id": None,
                                           "palabras": [1]}
    antes = arbol(tdir, SIN_LOG)
    code, out = run("error", "lexico", "--palabra", "el gato")
    assert code == 10 and "слова el gato нет в словаре" in ru_line(out, 10) and arbol(tdir, SIN_LOG) == antes
    assert run("resultado", "indefinido", "fallo", "--palabra", "77")[0] == 10 and arbol(tdir, SIN_LOG) == antes
    poner_palabras({"es": "el gato", "ru": ["кот"]})   # новое слово: срока нет, в строку о повторе не попадает
    assert run("error", "lexico", "--palabra", "el gato")[1].splitlines()[0] == "записано ошибок: 1"


@pytest.mark.parametrize("par,valor", [("minutos_dia=30", 30), ("minutos_dia=4", None), ("minutos_dia=121", None),
                                       ("minutos_dia=1.5", None), ("minutos_dia=١٢", None),
                                       ("respuesta=escribir", "escribir"), ("respuesta=voz", None)])
def test_perfil_minutos_y_respuesta(run, ctx, par, valor):
    code, out = run("perfil", "set", par)
    assert code == (0 if valor else 10)
    if valor:
        assert store.load(ctx).state["perfil"][par.split("=")[0]] == valor


def test_etiquetas_y_nota(ctx):
    assert lexico.etiqueta("Marcha 3::U5") == "marcha_3::u5" and lexico.etiqueta("Ёлка-новая") == "елка_новая"
    for malo in ("", "a::", "::a", "a b!!", 5, "x" * 61):
        with pytest.raises(textin.Invalid):
            lexico.etiqueta(malo)
    p = {}
    assert lexico.poner_etiquetas(p, ["comida", "Comida", "marcha3::u5", "marcha3::u6"]) == ["comida", "marcha3::u5", "marcha3::u6"]
    assert lexico.quitar_etiquetas(p, ["marcha3"]) == ["comida"]
    vocab.poner_nota(p, " como en ruso ", ctx.cfg)
    assert p["nota"] == "como en ruso"
    vocab.poner_nota(p, "", ctx.cfg)
    assert "nota" not in p


def test_planificador_retencion():
    assert memoria.SCHEDULER.desired_retention == 0.9 and vocab.SCHEDULER is memoria.SCHEDULER


def test_ms_con_tope(poner_palabras, ctx, tdir):   # открытая на час карточка не съедает бюджет следующего дня
    poner_palabras(*N(3))
    store.write_cycle(ctx, lambda d: [memoria.review(d, i, "ok", ctx, src="panel", ms=ms)
                                      for i, ms in ((1, 3_600_000), (2, 0), (3, -5))])
    assert [r.get("ms") for r in vocab_de(tdir)["repasos"]] == [ctx.cfg.MS_MAX, None, None]


@pytest.mark.parametrize("dias_,abierta", [(("2026-12-01",), False), (("2026-12-01", "2026-12-05"), True)])
def test_paso_abre_rues_tras_dos_dias(ctx, dias_, abierta):   # прочное узнавание из одного дня RU-ES не открывает
    base_vieja(ctx, [{"id": 1, "es": "el perro", "ru": ["собака"], "ejemplos": [], "fsrs": card(1, 30.0, 10, 20), "dir": "es_ru"}],
               [{"t": f"{d}T10:00:00Z", "palabra": 1, "r": "facil", "rating": "easy"} for d in dias_])
    assert palabra(ctx)["prod_abierta"] is abierta


def test_dias_activos_sin_servicio(poner_palabras, ctx):   # отмена и граница reinicio - не день занятий, упражнение со словом - день
    from tutorlib import render
    poner_palabras(B)
    d = store.load(ctx)
    d.vocab["repasos"] = [fila("2026-12-05T10:00:00Z", 1, "deshacer", tarjeta="rec", anula="x", practica=True),
                          fila("2026-12-06T10:00:00Z", 1, "reinicio", practica=True),
                          fila("2026-12-07T10:00:00Z", 1, "visto", src="ejercicio", practica=True),
                          fila("2026-12-08T10:00:00Z", 1, "ok", tarjeta="rec", antes=None)]
    dias_ = {x.isoformat() for x in render._dias_activos(ctx, d)}
    assert {"2026-12-07", "2026-12-08"} <= dias_ and not {"2026-12-05", "2026-12-06"} & dias_


def test_reinicio_es_frontera(poner_palabras, run, ctx, tdir, rev):   # граница reinicio старого возврата из Anki: оценка после нее идет в FSRS
    poner_palabras(B)
    rev(1, "ok")
    store.write_cycle(ctx, lambda d: d.vocab["repasos"].extend(
        fila(f"2026-12-0{i}T10:00:00Z", 1, "fallo", tarjeta="rec", antes={}, rr=0.99) for i in range(1, 6)))
    assert [p["es"] for p in lexico.dificiles(store.load(ctx))] == ["el billete"]

    def reinicio(d):   # так возврат из Anki обнулял расписание до переноса истории; такие журналы остаются у учеников
        d.vocab["palabras"][0].update(fsrs=None, fsrs_prod=None, prod_abierta=False, primer_repaso=None)
        d.vocab["repasos"].append(fila("2026-12-11T10:00:00Z", 1, "reinicio", practica=True))
    store.write_cycle(ctx, reinicio)
    assert lexico.dificiles(store.load(ctx)) == [] and cola(ctx) == [(1, "rec", True)]
    hora(ctx, H + timedelta(minutes=5))
    assert rev(1, "ok")["rating"] == "good"
    r = vocab_de(tdir)["repasos"][-1]
    assert r["antes"] is None and "practica" not in r


def test_palabra_forma_homonima(run, ctx, ru_line, tdir):
    store.write_cycle(ctx, lambda d: [vocab.add_forma(d.vocab, f, "t", "f", None) for f in (
        {"inf": "decir", "tiempo": "imperativo", "persona": "tú", "forma": "di", "frase": "¡___ la verdad!"},
        {"inf": "dar", "tiempo": "indefinido", "persona": "yo", "forma": "di", "frase": "Ayer le ___ un regalo."})])
    antes = arbol(tdir, SIN_LOG)
    code, out = run("error", "lexico", "--palabra", "di")
    assert code == 10 and arbol(tdir, SIN_LOG) == antes
    assert "di (decir - imperativo (повел.), tú) - id 1, di (dar - indefinido (прош. законч.), yo) - id 2; " \
           "укажи одну так: di decir, di dar или id" in ru_line(out, 10)
    assert run("error", "lexico", "--palabra", "di dar")[0] == 0 and store.load(ctx).errores[-1]["palabras"] == [2]


def test_palabra_en_modo_anki_sin_journal(poner_palabras, run, ctx, tdir):
    poner_palabras(B)
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(vocab_modo="anki"))
    code, out = run("resultado", "indefinido", "fallo", "--error", "lexico", "--palabra", "1")
    assert (code, out.strip()) == (0, "записано: indefinido fallo, статус visto, ошибок 1")
    assert store.load(ctx).errores[-1]["palabras"] == [1] and vocab_de(tdir)["repasos"] == []
