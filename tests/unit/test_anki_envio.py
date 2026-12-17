import json, time, pytest, fsrs
from tutorlib import anki, store, vocab
from tutorlib.anki import AnkiError
from fakes import sembrar

A = {"vocab_modo": "anki", "anki_perfil": "Usuario 1"}
CARD = fsrs.Card(card_id=1).to_dict()
PERFIL_AJENO = ("в Anki открыт другой профиль: переключи его на Usuario 1 "
                "или скажи мне «смени профиль Anki»")
def ps(ctx): return {p["es"]: p for p in store.load(ctx).vocab["palabras"]}
def es_add(fake): return [c["params"]["note"]["fields"]["es"] for c, _ in fake.calls if c["action"] == "addNote"]

def test_envio_cierre_a_mitad(ctx, fake_anki):
    sembrar(ctx, ["el uno", "el dos", "el tres"], **A)
    fake_anki.cerrar_tras = 2
    assert anki.send_pending(ctx) == ["слова отправятся в Anki позже"]
    assert [ps(ctx)[w]["anki_id"] is None for w in ("el uno", "el dos", "el tres")] == [True, False, False]
    fake_anki.modo = None
    assert anki.send_pending(ctx) == ["в Anki отправлено слов: 1"]
def test_duplicado_sin_nota(ctx, fake_anki, run):
    sembrar(ctx, ["el uno", "el dos"], **A)
    fake_anki.errores["addNote"] = "cannot create note because it is a duplicate"
    assert anki.send_pending(ctx) == ["Anki счел дублями и не принял слов: 2; такие слова уже есть в колоде: "
                                      "найди и убери дубли, потом скажи «отправь слова в Anki заново»"]   # M18: не молча
    assert es_add(fake_anki) == ["el dos", "el uno"]
    assert anki.pendientes(store.load(ctx).vocab) == [] and anki.linea_pendientes(store.load(ctx)) is None   # не напоминаем вечно
    assert anki.send_pending(ctx) == [] and es_add(fake_anki) == ["el dos", "el uno"]
    run("anki", "repasar", "--reenviar")                                           # по просьбе ученика пробуем заново
    assert es_add(fake_anki) == ["el dos", "el uno"] * 2
def test_coleccion_vacia_no_marca_borradas(ctx, fake_anki, run):                  # I9: Anki переустановлен
    sembrar(ctx, [{"es": "el uno", "anki_id": 901}, {"es": "el dos", "anki_id": 902}, {"es": "el tres", "anki_id": 903}], **A)
    code, out = run("anki", "repasar")
    assert code == 0 and "другая коллекция" in out and "guiDeckReview" not in fake_anki.acciones()
    assert [(p["anki_id"], p["anki_borrada"]) for p in ps(ctx).values()] == [(901, False), (902, False), (903, False)]
    code, out = run("anki", "repasar", "--reenviar")                              # по просьбе ученика слова уходят заново
    assert code == 0 and "отправлено слов: 3" in out and all(p["anki_id"] in fake_anki.notas for p in ps(ctx).values())
def test_respuesta_rara_no_rompe_la_clase(ctx, run, monkeypatch):      # M2: код 13 при записанном уроке
    sembrar(ctx, [], **A)
    monkeypatch.setattr(anki, "ensure_ready", lambda *_: (_ for _ in ()).throw(TypeError("deckNames: null")))
    code, out = run("clase", "--json", json.dumps({"palabras": [{"es": "el andén", "ru": ["перрон"]}]}))
    assert code == 0 and out.strip().splitlines()[-1] == "слова отправятся в Anki позже" and "el andén" in ps(ctx)
def test_builtin_a_anki_duplicado_y_notas_viejas(ctx, fake_anki, run):
    n1, n2 = fake_anki.add_nota({"es": "el billete"}), fake_anki.add_nota({"es": "el coche"})
    sembrar(ctx, [{"es": "el billete", "anki_id": n1}, "el coche", {"es": "la mesa", "fsrs": CARD}, "el tren"],
            vocab_modo="builtin", anki_perfil="Usuario 1", unidad="5")
    assert run("perfil", "set", "vocab_modo=anki")[0] == 0
    p = ps(ctx)
    assert (p["el billete"]["anki_id"], p["el coche"]["anki_id"]) == (n1, n2) and p["la mesa"]["anki_id"]
    assert es_add(fake_anki) == ["el tren", "la mesa", "el coche"] and len(fake_anki.notas) == 4
    notas = [c["params"]["note"] for c, _ in fake_anki.calls if c["action"] == "addNote"]
    assert {(n["deckName"], n["modelName"], tuple(n["tags"])) for n in notas} == {("Espanol", "Espanol tutor", ("tutor", "unidad_5"))}
@pytest.mark.parametrize("modo, linea", [
    ("cerrado", "открой Anki и попроси переключить снова (код 11)"),
    ("timeout", "Anki не ответил: закрой в нем открытые окна (код A1) (код 11)"),
    ("perfil_ajeno", PERFIL_AJENO + " (код A5) (код 11)")])
def test_cambio_sin_anki(ctx, fake_anki, run, tdir, modo, linea):
    sembrar(ctx, ["el billete"], vocab_modo="builtin", anki_perfil="Usuario 1")
    antes = (tdir / ".tutor" / "state.json").read_bytes()
    fake_anki.modo = modo
    code, out = run("perfil", "set", "vocab_modo=anki")
    assert (code, out.strip()) == (11, linea)
    assert (tdir / ".tutor" / "state.json").read_bytes() == antes
def test_anki_a_builtin(ctx, fake_anki, run):   # заметок нет в Anki: состояние слов не трогается
    sembrar(ctx, [{"es": f"la cosa{i}", "anki_id": 100 + i, "prod_abierta": True, "primer_repaso": "2026-12-01", "fsrs": CARD,
                   "fsrs_prod": CARD} for i in range(3)] + [{"es": "el borrado", "anki_borrada": True}], **A)
    code, out = run("perfil", "set", "vocab_modo=builtin")
    assert code == 0 and out.splitlines()[1] == ("из Anki перенесено слов: 0; карточек с историей ответов: 0, "
                                                 "по интервалу Anki без истории: 0; записей Anki без оценки пропущено: 0")
    p = ps(ctx)
    assert all((w["fsrs"], w["fsrs_prod"], w["primer_repaso"], w["prod_abierta"]) == (CARD, CARD, "2026-12-01", True)
               for w in p.values() if w["es"] != "el borrado")
    assert p["la cosa0"]["anki_id"] == 100 and p["el borrado"]["anki_borrada"] is True
    code, out = run("anki", "repasar")
    assert (code, out.strip()) == (10, "словарь ведется в панели: вместо anki repasar открой панель - tutor panel --ir repaso (код 10)")
def test_poll_due_sin_suspendidas_ni_enterradas(ctx, fake_anki):
    sembrar(ctx, **A)
    fake_anki.tarjetas = [{"id": i, "mazo": "Espanol", "due": d, "suspended": s, "buried": b}
                          for i, (d, s, b) in enumerate([(1, 0, 0), (1, 1, 0), (1, 0, 1), (0, 0, 0)])]
    assert anki.poll_due(ctx, store.load(ctx), 1) == 1
    assert fake_anki.acciones() == ["getActiveProfile", "findCards"]
    assert fake_anki.params("findCards") == {"query": '"deck:Espanol" is:due -is:suspended -is:buried'}
    fake_anki.modo = "cerrado"
    assert anki.poll_due(ctx, store.load(ctx), 1) is None
    fake_anki.modo = "perfil_ajeno"                         # чужой профиль не прячется за None
    with pytest.raises(AnkiError) as e:
        anki.poll_due(ctx, store.load(ctx), 1)
    assert e.value.kind == "perfil"
def test_repasar_dosifica_verifica_y_abre(ctx, fake_anki, run):
    viejo = fake_anki.add_nota({"es": "el coche"})
    sembrar(ctx, [{"es": "el coche", "anki_id": 999}, {"es": "el tren", "anki_id": 998}, "la mesa"], **A)
    code, out = run("anki", "repasar")
    assert (code, out.strip()) == (0, "открыл повторение колоды Espanol в Anki, отправлено слов: 1")
    p = ps(ctx)
    assert p["el coche"]["anki_id"] == viejo                                        # id не существует
    assert (p["el tren"]["anki_borrada"], p["el tren"]["anki_id"]) == (True, None)  # заметка удалена
    assert p["la mesa"]["anki_id"] and anki.pendientes(store.load(ctx).vocab) == []
    acc = fake_anki.acciones()
    assert acc.index("addNote") < acc.index("guiDeckReview")
    assert fake_anki.params("guiDeckReview") == {"name": "Espanol"}
    fake_anki.modo = "cerrado"
    assert run("anki", "repasar")[1].strip() == "открой Anki и повтори"
@pytest.mark.parametrize("modo, ultima", [
    (None, "в Anki отправлено слов: 2"),
    ("cerrado", "слова отправятся в Anki позже"),
    ("perfil_ajeno", PERFIL_AJENO + " (код A5)")])
def test_clase_en_anki(ctx, fake_anki, run, modo, ultima):
    sembrar(ctx, ["la mesa"], **A)          # осталось с прошлой отправки
    fake_anki.modo = modo
    body = json.dumps({"palabras": [{"es": "el andén", "ru": ["перрон"]}]})   # элемент palabras[] по задаче 12
    code, out = run("clase", "--json", body)
    lines = out.strip().splitlines()
    assert code == 0 and lines[0].lower().startswith("урок записан") and lines[-1] == ultima
    assert (ps(ctx)["el andén"]["anki_id"] is None) == (modo is not None)
    n = len(fake_anki.calls)
    assert run("clase", "--json", body)[0] == 0 and len(fake_anki.calls) == n   # повтор по clase_id
def test_quitar_borra_nota(ctx, fake_anki, run):
    nid = fake_anki.add_nota({"es": "el billete"})
    sembrar(ctx, [{"es": "el billete", "anki_id": nid}, {"es": "la mesa", "anki_id": 5}], **A)
    assert run("vocab", "quitar", "el billete")[0] == 0
    assert nid not in fake_anki.notas and fake_anki.params("deleteNotes") == {"notes": [nid]}
    fake_anki.modo = "cerrado"
    code, out = run("vocab", "quitar", "la mesa")
    assert code == 0 and out.strip().splitlines()[-1] == "удали слово la mesa и в Anki"
def test_linea_pendientes(ctx, run):
    msg = "есть слова для Anki: открой Anki и скажи «повторим слова»"
    sembrar(ctx, ["la mesa"], **A)
    assert anki.linea_pendientes(store.load(ctx)) == msg and msg in run("estado")[1]
    sembrar(ctx, vocab_modo="builtin")
    assert anki.linea_pendientes(store.load(ctx)) is None
def test_anki_abierto_sin_conector(ctx, fake_anki, run, monkeypatch):  # Anki запущен, дополнения нет: порт закрыт
    sembrar(ctx, **A)
    fake_anki.modo = "cerrado"
    monkeypatch.setattr(anki, "anki_corriendo", lambda: True)
    code, out = run("clase", "--json", json.dumps({"palabras": [{"es": "el andén", "ru": ["перрон"]}]}))
    lines = out.strip().splitlines()
    assert code == 0 and lines[0].lower().startswith("урок записан")
    assert lines[-1] != "слова отправятся в Anki позже" and "2055492159" in lines[-1] and lines[-1].endswith("(код A6)")
    assert ps(ctx)["el andén"]["anki_id"] is None
def test_reentrada_a_anki_no_duplica(ctx, fake_anki, run):  # 9.1 «Anki»: builtin -> anki -> builtin -> anki
    n1, n2 = fake_anki.add_nota({"es": "el billete"}), fake_anki.add_nota({"es": "el coche"})
    sembrar(ctx, [{"es": "el billete", "anki_id": n1}, {"es": "la mesa", "anki_borrada": True}, "el coche", "el tren"],
            vocab_modo="builtin", anki_perfil="Usuario 1")
    def ids():
        return {w: (p["anki_id"], p["anki_borrada"]) for w, p in ps(ctx).items()}
    assert run("perfil", "set", "vocab_modo=anki")[0] == 0
    primera, enviadas = ids(), es_add(fake_anki)
    assert (primera["el billete"], primera["el coche"], primera["la mesa"]) == ((n1, False), (n2, False), (None, True))
    assert primera["el tren"][0] and enviadas == ["el tren", "el coche"] and len(fake_anki.notas) == 3  # coche - по дубликату
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0 and run("perfil", "set", "vocab_modo=anki")[0] == 0
    assert ids() == primera and es_add(fake_anki) == enviadas and len(fake_anki.notas) == 3
def test_envio_palabra_con_especiales(ctx, fake_anki, run):  # 9.1 «Anki»: <, &, _ и : в слове
    es = "a<b & c_d:e"
    sembrar(ctx, [es], **A)
    assert anki.send_pending(ctx) == ["в Anki отправлено слов: 1"] and es_add(fake_anki) == ["a&lt;b &amp; c_d:e"]
    code, out = run("anki", "repasar")                                   # notesInfo сверяет id с разэкранированием
    assert code == 0 and "notesInfo" in fake_anki.acciones() and len(fake_anki.notas) == 1
    assert (ps(ctx)[es]["anki_borrada"], bool(ps(ctx)[es]["anki_id"])) == (False, True)
def test_envio_una_escritura_y_huella(ctx, fake_anki, monkeypatch):
    sembrar(ctx, ["el uno", "el dos", "el tres"], **A)
    n, escrituras = [], store.write_cycle
    monkeypatch.setattr(store, "write_cycle", lambda c, m: (n.append(1), escrituras(c, m))[1])
    anki._enviar(ctx, store.load(ctx), anki.ensure_ready(ctx, store.load(ctx)))
    assert len(n) == 1 and all(p["anki_id"] and p["anki_huella"] for p in ps(ctx).values())
    nid = ps(ctx)["el uno"]["anki_id"]
    fake_anki.notas[nid]["fields"]["ru"] = "моя правка"        # до первой сверки: huella уже есть, правка цела
    assert anki.send_pending(ctx, siempre=True) == []
    assert fake_anki.notas[nid]["fields"]["ru"] == "моя правка"
def test_corte_antes_de_escribir_se_recupera_por_duplicado(ctx, fake_anki, monkeypatch):
    sembrar(ctx, ["el uno", "el dos"], **A)
    escrituras = store.write_cycle
    monkeypatch.setattr(store, "write_cycle", lambda *_: (_ for _ in ()).throw(OSError("убит")))   # процесс умер до записи
    assert anki.send_pending(ctx) == ["слова отправятся в Anki позже"] and len(fake_anki.notas) == 2
    assert [p["anki_id"] for p in ps(ctx).values()] == [None, None]
    monkeypatch.setattr(store, "write_cycle", escrituras)
    assert anki.send_pending(ctx) == ["в Anki отправлено слов: 2"] and len(fake_anki.notas) == 2   # новых заметок нет
    assert set(fake_anki.notas) == {p["anki_id"] for p in ps(ctx).values()}
def test_huella_sobrevive_a_fallo_posterior(ctx, fake_anki):
    nid = fake_anki.add_nota({"es": "el uno", "ru": "старый"})
    sembrar(ctx, [{"es": "el uno", "anki_id": nid, "tags": ["sustantivo"]}], **A)
    fake_anki.errores["addTags"] = "boom"      # поля перепишутся, затем вызов тегов оборвется
    assert anki.send_pending(ctx, siempre=True)[0].endswith("(код A4)")
    assert fake_anki.notas[nid]["fields"]["ru"] == "перевод" and ps(ctx)["el uno"]["anki_huella"]
def test_repasar_no_busca_cada_perdida(ctx, fake_anki, run):
    fake_anki.add_nota({"es": "la otra"})      # в коллекции есть чужие заметки типа: это не другая коллекция
    sembrar(ctx, [{"es": f"la cosa{i}", "anki_id": 500 + i} for i in range(6)], **A)
    code, out = run("anki", "repasar")
    assert code == 0 and "открыл повторение" in out
    assert all((p["anki_id"], p["anki_borrada"]) == (None, True) for p in ps(ctx).values())
    assert fake_anki.acciones().count("findNotes") == anki.FALLOS_SEGUIDOS * 2 + 1   # 3 слова по 2 поиска + проверка типа
def test_repasar_todas_borradas_con_tipo_no_vacio(ctx, fake_anki, run):
    fake_anki.add_nota({"es": "la otra"})
    sembrar(ctx, [{"es": "el uno", "anki_id": 901}, {"es": "el dos", "anki_id": 902}], **A)
    code, out = run("anki", "repasar")
    assert code == 0 and "другая коллекция" not in out and "guiDeckReview" in fake_anki.acciones()
    assert [(p["anki_id"], p["anki_borrada"]) for p in ps(ctx).values()] == [(None, True)] * 2
def test_repasar_notesinfo_una_vez(ctx, fake_anki, run):
    n1, n2 = fake_anki.add_nota({"es": "el uno"}), fake_anki.add_nota({"es": "el dos"})
    sembrar(ctx, [{"es": "el uno", "anki_id": n1}, {"es": "el dos", "anki_id": n2}], **A)
    assert run("anki", "repasar")[0] == 0 and fake_anki.acciones().count("notesInfo") == 1
    assert fake_anki.acciones().count("cardsInfo") == 1
def test_repasar_respuesta_corta(ctx, fake_anki, run, monkeypatch):
    sembrar(ctx, ["el uno"], **A)
    monkeypatch.setattr(fake_anki, "_accion", lambda a, p: [] if a == "notesInfo" else type(fake_anki)._accion(fake_anki, a, p))
    code, out = run("anki", "repasar")       # notesInfo короче списка слов: не трассировка, а строка
    assert code == 0 and out.strip().endswith("(код A4)")
def test_poll_due_sin_pgrep_y_en_el_presupuesto(ctx, fake_anki, monkeypatch):
    sembrar(ctx, **A)
    assert anki.poll_due(ctx, store.load(ctx), 1.0) == 0
    assert [t for _, t in fake_anki.calls][0] == 1.0 and 0 < [t for _, t in fake_anki.calls][1] <= 1.0
    fake_anki.modo = "cerrado"
    monkeypatch.setattr(anki, "anki_corriendo", lambda: pytest.fail("pgrep в хуке"))
    assert anki.poll_due(ctx, store.load(ctx), 1.0) is None
    fake_anki.modo = None
    ticks = iter([0.0, 5.0])                    # профиль занял весь бюджет: на findCards не осталось
    monkeypatch.setattr(time, "monotonic", lambda: next(ticks))
    n = len(fake_anki.calls)
    assert anki.poll_due(ctx, store.load(ctx), 1.0) is None and fake_anki.acciones()[n:] == ["getActiveProfile"]


def test_poll_due_sin_modo_anki(ctx, fake_anki):   # хук у ученика со словарем в чате не трогает Anki
    sembrar(ctx, vocab_modo="builtin")
    assert anki.poll_due(ctx, store.load(ctx), 1) is None and fake_anki.calls == []


def test_actualizar_salta_nota_borrada(ctx, fake_anki, run):   # заметку удалили в Anki: забывания живой обновляются, удаленной - нет
    viva, borrada = fake_anki.add_nota({"es": "el uno"}), fake_anki.add_nota({"es": "el dos"})
    sembrar(ctx, [{"es": "el uno", "anki_id": viva}, {"es": "el dos", "anki_id": borrada, "anki_lapsos": 2}], **A)
    for c in fake_anki.tarjetas:
        c["lapses"] = 5
    del fake_anki.notas[borrada]
    assert run("anki", "actualizar")[0] == 0
    p = ps(ctx)
    assert p["el uno"]["anki_lapsos"] == 5 and p["el dos"]["anki_lapsos"] == 2


def test_repasar_no_tapa_error_del_tutor(ctx, fake_anki, run, monkeypatch):   # занятый замок - свой код, не «ответ Anki странный»
    from tutorlib.codigos import TutorError
    n = fake_anki.add_nota({"es": "el uno"})
    sembrar(ctx, [{"es": "el uno", "anki_id": n}], **A)
    monkeypatch.setattr(anki, "_sincronizar", lambda *a, **k: (_ for _ in ()).throw(TutorError(11, "замок занят")))
    assert run("anki", "repasar") == (11, "замок занят (код 11)\n")


def test_repaso_hoy_peores_y_mejores(ctx, fake_anki, run, tdir):
    from datetime import timedelta
    def r(ease, **hace):
        return {"id": int((ctx.clock() - timedelta(**hace)).timestamp() * 1000), "ease": ease}
    casos = {   # часы теста: 11:00 в Мадриде, день начинается в 4:00
        "el mal": (0, 0, [r(1, hours=1), r(1, hours=2), r(3, days=3)]),          # новое слово: забываний нет, «Снова» есть
        "el bien": (40, 0, [r(3, days=20)]),
        "el viejo": (30, 3, [r(1, days=60)]),                                     # трудное по забываниям
        "el nuevo": (1, 0, [r(1, hours=6, minutes=59), r(0, hours=1)]),          # 4:01 - уже сегодня, ease 0 - не ответ
        "el ayer": (2, 0, [r(3, hours=7, minutes=1), r(0, hours=1)])}            # 3:59 - еще вчера
    palabras = []
    for es, (ivl, lapses, reviews) in casos.items():
        palabras.append({"es": es, "anki_id": fake_anki.add_nota({"es": es})})
        fake_anki.tarjetas[-1].update(interval=ivl, lapses=lapses, reviews=reviews)
    borrada = fake_anki.add_nota({"es": "el borrado"})
    del fake_anki.notas[borrada]
    sembrar(ctx, [*palabras, {"es": "el borrado", "anki_id": borrada}, "el sin enviar"], **A)
    code, out = run("anki", "repaso")
    assert code == 0 and out.strip().splitlines() == [
        "сегодня повторено слов: 2",
        "сегодня «Снова» (слово - сколько раз): el mal (перевод) - 2; el nuevo (перевод) - 1",
        "хуже всего, ответы за 14 дней: el mal (перевод) - «Снова» 2 из 3, забыто за все время 0; "
        "el viejo (перевод) - «Снова» 0 из 0, забыто за все время 3",
        "лучше всего, без забываний (слово - интервал повтора в днях): el bien (перевод) - 40"]
    assert set(fake_anki.acciones()) == {"requestPermission", "getActiveProfile", "notesInfo", "cardsInfo", "getReviewsOfCards"}
    filas = store.load(ctx).vocab["repasos"]   # ответы - в журнал, ease 0 - нет; FSRS не трогается: расписание ведет Anki
    assert len(filas) == 7 and {r["src"] for r in filas} == {"anki"} and all(p["fsrs"] is None for p in ps(ctx).values())
    antes = (tdir / ".tutor" / "vocab.db").read_bytes()
    assert run("anki", "repaso")[0] == 0 and (tdir / ".tutor" / "vocab.db").read_bytes() == antes   # второй раз не удваивает


def test_repaso_sin_datos(ctx, fake_anki, run):
    sembrar(ctx, ["el uno"], **A)
    assert run("anki", "repaso")[1].strip() == "в Anki не нашлось карточек твоих слов"
    fake_anki.modo = "cerrado"
    assert run("anki", "repaso") == (0, "Anki закрыта: открой ее и спроси снова\n")
    fake_anki.modo = "perfil_ajeno"
    assert PERFIL_AJENO in run("anki", "repaso")[1]
    sembrar(ctx, vocab_modo="builtin")
    assert run("anki", "repaso")[0] == 10


def test_repaso_respuesta_rara(ctx, fake_anki, run):
    sembrar(ctx, [{"es": "el uno", "anki_id": fake_anki.add_nota({"es": "el uno"})}], **A)
    fake_anki.tarjetas[-1]["reviews"] = [{"id": None, "ease": 3}]
    code, out = run("anki", "repaso")
    assert code == 0 and "(код A4)" in out
def test_repasar_otra_coleccion_con_palabra_nueva(ctx, fake_anki, run):   # новое слово в том же вызове не прячет чужую коллекцию
    sembrar(ctx, [{"es": f"la cosa{i}", "anki_id": 900 + i} for i in range(3)] + ["la nueva"], **A)
    code, out = run("anki", "repasar")
    assert code == 0 and "другая коллекция" in out and "guiDeckReview" not in fake_anki.acciones()
    assert "addNote" not in fake_anki.acciones() and not fake_anki.notas
    assert [(p["anki_id"], p["anki_borrada"]) for p in ps(ctx).values()] == [(900, False), (901, False), (902, False), (None, False)]
def test_repasar_borrada_limpia_anki_cambio(ctx, fake_anki, run):   # заметку удалили в Anki: флаг правки не держит send_pending
    fake_anki.add_nota({"es": "la otra"})
    sembrar(ctx, [{"es": "el uno", "anki_id": 901, "anki_cambio": True}], **A)
    assert run("anki", "repasar")[0] == 0
    p = ps(ctx)["el uno"]
    assert (p["anki_id"], p["anki_borrada"]) == (None, True) and "anki_cambio" not in p
    n = len(fake_anki.calls)
    assert anki.send_pending(ctx) == [] and len(fake_anki.calls) == n
