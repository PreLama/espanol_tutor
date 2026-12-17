"""Перенос между Anki и карточками панели (план карточек, этап 6): шаблон ru-es, история и сроки в обе стороны."""
from datetime import datetime, timedelta, timezone

import pytest
from fsrs import Card, Rating, ReviewLog, State

from conftest import SIN_LOG, arbol
from fakes import sembrar
from tutorlib import anki, dias, lexico, memoria, store
from tutorlib.anki import FIELDS, MODEL

A = {"vocab_modo": "anki", "anki_perfil": "Usuario 1"}
P = {"vocab_modo": "builtin", "anki_perfil": "Usuario 1"}
H = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)   # часы ctx


def rv(hace_dias, ease, tipo=1, horas=0):   # строка revlog из getReviewsOfCards: id - момент ответа в мс, целые секунды
    t = H - timedelta(days=hace_dias, hours=horas)
    return {"id": int(t.timestamp()) * 1000, "ease": ease, "type": tipo, "ivl": 1, "lastIvl": 0, "factor": 2500, "time": 4000}


def directo(pid, revs):   # то же через py-fsrs напрямую: первая оценка дня, Scheduler.reschedule_card
    logs = [ReviewLog(pid, Rating(e["ease"]), datetime.fromtimestamp(e["id"] / 1000, timezone.utc), None) for e in revs]
    return memoria.SCHEDULER.reschedule_card(Card(card_id=pid), logs).to_dict()


def ps(ctx): return {p["es"]: p for p in store.load(ctx).vocab["palabras"]}
def filas(ctx): return store.load(ctx).vocab["repasos"]


def con_nota(fake, es, revs=()):
    nid = fake.add_nota({"es": es})
    fake.tarjetas[-1]["reviews"] = list(revs)
    return nid


def test_tipo_viejo_recibe_prod_y_ru_es_una_vez(ctx, fake_anki):
    fake_anki.modelos[MODEL], fake_anki.plantillas[MODEL] = list(FIELDS), ["es-ru"]   # тип заметки до этапа 6
    sembrar(ctx, **A)
    anki.ensure_ready(ctx, store.load(ctx))
    assert fake_anki.modelos[MODEL] == [*FIELDS, "prod"] and fake_anki.plantillas[MODEL] == ["es-ru", "ru-es"]
    assert fake_anki.params("modelTemplateAdd") == {"modelName": MODEL, "template": anki.PLANTILLA_RUES}
    n = len(fake_anki.calls)
    anki.ensure_ready(ctx, store.load(ctx))
    assert not {"modelFieldAdd", "modelTemplateAdd"} & set(fake_anki.acciones()[n:])   # updateModelTemplates FakeAnki запрещает
    assert anki.PLANTILLA_RUES["Front"].startswith("{{#prod}}") and "{{type:es}}" in anki.PLANTILLA_RUES["Back"]


def test_sin_accion_en_ankiconnect_aviso_y_sin_prod(ctx, fake_anki):
    fake_anki.modelos[MODEL], fake_anki.plantillas[MODEL] = list(FIELDS), ["es-ru"]
    fake_anki.errores["modelFieldAdd"] = "unsupported action"
    sembrar(ctx, [{"es": "el tren", "prod_abierta": True}], **A)
    assert anki.send_pending(ctx) == [anki.SIN_RUES, "в Anki отправлено слов: 1"]
    nota = next(iter(fake_anki.notas.values()))
    assert "prod" not in nota["fields"] and "modelTemplateAdd" not in fake_anki.acciones() and len(fake_anki.tarjetas) == 1


def test_rues_abierta_envia_solo_prod(ctx, fake_anki):   # правка ученика в Anki остается
    sembrar(ctx, ["el tren"], **A)
    anki.send_pending(ctx)
    nid = ps(ctx)["el tren"]["anki_id"]
    assert [c["ord"] for c in fake_anki.tarjetas] == [0] and "prod" not in fake_anki.params("addNote")["note"]["fields"]
    fake_anki.notas[nid]["fields"]["ru"] = "моя правка"
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(prod_abierta=True, anki_cambio=True))
    anki.send_pending(ctx)
    assert fake_anki.params("updateNoteFields") == {"note": {"id": nid, "fields": {"prod": "1"}}}
    assert fake_anki.notas[nid]["fields"]["ru"] == "моя правка" and [c["ord"] for c in fake_anki.tarjetas] == [0, 1]
    n = len(fake_anki.calls)
    anki.send_pending(ctx, siempre=True)
    assert "updateNoteFields" not in fake_anki.acciones()[n:]


def test_vuelta_igual_que_py_fsrs(ctx, fake_anki, run):
    revs = [rv(30, 3, 0), rv(30, 1, 0, horas=-1),          # второй ответ того же дня - practica
            rv(27, 3), rv(20, 1), rv(19, 3, 2),
            rv(10, 0, 4), rv(9, 3, 3),                     # ручной перенос и фильтрованная колода - не ответы
            rv(2, 4)]
    nid = con_nota(fake_anki, "el tren", revs)
    pid = sembrar(ctx, [{"es": "el tren", "anki_id": nid}], **A)[0]
    code, out = run("perfil", "set", "vocab_modo=builtin")
    assert code == 0 and out.splitlines()[1] == ("из Anki перенесено слов: 1; карточек с историей ответов: 1, "
                                                 "по интервалу Anki без истории: 0; записей Anki без оценки пропущено: 2")
    p, rows = ps(ctx)["el tren"], filas(ctx)
    esperado = directo(pid, [revs[i] for i in (0, 2, 3, 4, 7)])
    assert p["fsrs"] == esperado and p["primer_repaso"] == "2026-11-11"
    assert p["prod_abierta"] is memoria.abre_prod(esperado["stability"], 5)
    assert [r["clave"] for r in rows] == [f"anki:{revs[i]['id']}" for i in (0, 1, 2, 3, 4, 7)]
    assert [bool(r.get("practica")) for r in rows] == [False, True, False, False, False, False]
    assert {r["src"] for r in rows} == {"anki"} and [r["r"] for r in rows] == ["ok", "fallo", "ok", "fallo", "ok", "facil"]
    assert "rr" not in rows[0] and all(0 < r["rr"] < 1 for r in rows[2:])
    assert store.load(ctx).state["perfil"]["vocab_modo"] == "builtin"


def test_ida_y_vuelta_conserva_historia_sin_dobles(ctx, fake_anki, run, rev):
    pid = sembrar(ctx, ["el tren"], **P)[0]
    for hace in (10, 5):   # ответы в панели
        ctx.clock = lambda h=hace: H - timedelta(days=h)
        assert rev(pid, "ok")
    ctx.clock = lambda: H
    panel = ps(ctx)["el tren"]["fsrs"]
    code, out = run("perfil", "set", "vocab_modo=anki")
    assert code == 0 and out.strip().splitlines()[-2:] == ["в Anki отправлено слов: 1", "в Anki перенесены сроки карточек из панели: 1"]
    dias_ = (dias.local_day(dias.parse_iso(panel["due"]), ctx.tz, 4) - dias.today(ctx)).days
    # RU-ES открылась в панели: в Anki появилась карточка ru-es, срока у нее нет - она новая и там
    assert [(c["ord"], c.get("dias")) for c in fake_anki.tarjetas] == [(0, str(dias_)), (1, None)]
    fake_anki.tarjetas[0]["reviews"] = [rv(1, 3), rv(0, 0, 5)]   # ответ в Anki и запись переноса срока
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0
    revs = [{"id": int((H - timedelta(days=h)).timestamp()) * 1000, "ease": 3} for h in (10, 5, 1)]
    vuelta = ps(ctx)["el tren"]["fsrs"]
    assert vuelta == directo(pid, revs) and [r["src"] for r in filas(ctx)] == ["panel", "panel", "anki"]
    assert run("perfil", "set", "vocab_modo=anki")[0] == 0 and run("perfil", "set", "vocab_modo=builtin")[0] == 0
    assert len(filas(ctx)) == 3 and ps(ctx)["el tren"]["fsrs"] == vuelta   # новых ответов нет - состояние то же


def test_vuelta_sin_historia_por_intervalo(ctx, fake_anki, run):
    nid = con_nota(fake_anki, "el tren")
    fake_anki.tarjetas[-1]["interval"] = 12
    nueva = con_nota(fake_anki, "la mesa")
    sembrar(ctx, [{"es": "el tren", "anki_id": nid}, {"es": "la mesa", "anki_id": nueva}], **A)
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0
    p = ps(ctx)
    assert (p["el tren"]["fsrs"]["stability"], p["el tren"]["fsrs"]["state"], p["el tren"]["fsrs"]["due"][:10]) == (12.0, State.Review.value, "2026-12-11")
    assert p["la mesa"]["fsrs"] is None and filas(ctx) == []


@pytest.mark.parametrize("modo", ["cerrado", "timeout", "perfil_ajeno"])
def test_vuelta_sin_anki_no_cambia_nada(ctx, fake_anki, run, tdir, modo):
    sembrar(ctx, [{"es": "el tren", "anki_id": con_nota(fake_anki, "el tren", [rv(3, 3)])}], **A)
    antes = arbol(tdir, SIN_LOG)
    fake_anki.modo = modo
    code, out = run("perfil", "set", "vocab_modo=builtin")
    assert code == 11 and "(код 11)" in out and arbol(tdir, SIN_LOG) == antes


def test_exportar_sroki_karta_v_kartu(ctx, fake_anki, run):
    def card(vence):
        return Card(card_id=1, state=State.Review, stability=10.0, difficulty=5.0, last_review=H - timedelta(days=2),
                    due=H + timedelta(days=vence)).to_dict()
    sembrar(ctx, [{"es": "el tren", "fsrs": card(5), "fsrs_prod": card(3), "prod_abierta": True},
                  {"es": "la mesa", "fsrs": card(-4)}, "el coche"], **P)
    code, out = run("perfil", "set", "vocab_modo=anki")
    assert code == 0 and out.strip().splitlines()[-1] == "в Anki перенесены сроки карточек из панели: 3"
    nids = {p["es"]: p["anki_id"] for p in ps(ctx).values()}
    sroki = {(c["nota"], c["ord"]): c.get("dias") for c in fake_anki.tarjetas}
    assert sroki == {(nids["el tren"], 0): "5", (nids["el tren"], 1): "3", (nids["la mesa"], 0): "0", (nids["el coche"], 0): None}
    # интервал (стабильность 10) ставится первым вызовом с «!», срок - вторым без «!»
    llamadas = [c["params"]["days"] for c, _ in fake_anki.calls if c["action"] == "setDueDate"]
    assert llamadas[0] == "10!" and sorted(llamadas[1:]) == ["0", "3", "5"] and len(llamadas) == 4



def test_en_modo_anki_respuestas_al_diario(ctx, fake_anki, run):
    nid = con_nota(fake_anki, "el tren", [rv(30, 3, 0), rv(27, 3), rv(20, 3), rv(5, 4)])
    # id ответа в Anki уникален во всей коллекции: у второго слова другие часы
    mal = con_nota(fake_anki, "el mal", [rv(d, e, t, horas=1) for d, e, t in ((40, 3, 0), (30, 3, 1), (20, 3, 1), (10, 1, 1), (9, 1, 2), (8, 1, 2))])
    sembrar(ctx, [{"es": "el tren", "anki_id": nid}, {"es": "el mal", "anki_id": mal}], **A)
    assert run("anki", "repaso")[0] == 0
    p = ps(ctx)["el tren"]
    assert len(filas(ctx)) == 10 and (p["fsrs"], p["fsrs_prod"]) == (None, None)   # расписание ведет Anki
    assert p["prod_abierta"] and p["anki_cambio"]
    a = memoria.analisis_palabra(p, filas(ctx), H)["tarjetas"]["rec"]
    assert (a["reps"], a["fallos"]) == (4, 0.0)
    d = store.load(ctx)
    assert [x["es"] for x in lexico.dificiles(d, ctx.cfg.LAPSOS_DIFICIL)] == ["el mal"]   # забываний в Anki 0: видно по журналу
    assert run("anki", "actualizar")[0] == 0 and fake_anki.notas[nid]["fields"]["prod"] == "1"
    rues = next(c for c in fake_anki.tarjetas if c["nota"] == nid and c["ord"] == 1)
    rues["reviews"] = [rv(1, 3, 0, horas=2)]
    fake_anki.tarjetas[0]["reviews"].append(rv(1, 1))
    assert run("anki", "actualizar")[0] == 0 and run("anki", "repaso")[0] == 0
    rows = filas(ctx)
    assert len(rows) == 12 and [r["tarjeta"] for r in rows[-2:]] == ["rec", "prod"] and len({r["clave"] for r in rows}) == 12
    assert (ps(ctx)["el tren"]["fsrs"], ps(ctx)["el tren"]["fsrs_prod"]) == (None, None)


def test_vuelta_estado_aproximado_no_se_pisa_con_filas_nuevas(ctx, fake_anki, run):
    nid = con_nota(fake_anki, "el tren")
    fake_anki.tarjetas[-1]["interval"] = 60
    sembrar(ctx, [{"es": "el tren", "anki_id": nid}], **A)
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0
    assert ps(ctx)["el tren"]["fsrs"]["stability"] == 60.0   # первый круг: по интервалу, строк журнала нет
    assert run("perfil", "set", "vocab_modo=anki")[0] == 0
    fake_anki.tarjetas[0]["reviews"] = [rv(0, 3, 2, horas=1)]   # один новый ответ в Anki
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0
    f = ps(ctx)["el tren"]["fsrs"]
    assert f["stability"] > 60 and len(filas(ctx)) == 1   # ответ лег поверх 60, а не заменил состояние трехдневным


def test_analisis_anki_no_pisa_estado_aproximado(ctx, fake_anki, run):
    nid = con_nota(fake_anki, "el tren")
    fake_anki.tarjetas[-1]["interval"] = 60
    sembrar(ctx, [{"es": "el tren", "anki_id": nid}], **A)
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0   # состояние по интервалу, без строк журнала
    assert run("perfil", "set", "vocab_modo=anki")[0] == 0
    fake_anki.tarjetas[0]["reviews"] = [rv(0, 3, 2, horas=1)]
    assert run("anki", "repaso")[0] == 0   # ответ из Anki - в журнал, fsrs остается прежним
    code, out = run("vocab", "analisis")
    assert code == 0 and "состояния: новые 0, учатся 0, зрелые 1;" in out, out   # не заново с одного ответа
