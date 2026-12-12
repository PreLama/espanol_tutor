import json, pytest, fsrs
from tutorlib import anki, store, vocab
from tutorlib.anki import AnkiError
from fakes import sembrar

A = {"vocab_modo": "anki", "anki_perfil": "Usuario 1"}
CARD = fsrs.Card(card_id=1).to_dict()
PERFIL_AJENO = ("в Anki открыт другой профиль: переключи его на Usuario 1 "
                "или скажи сменить профиль в настройках")
def ps(ctx): return {p["es"]: p for p in store.load(ctx).vocab["palabras"]}
def es_add(fake): return [c["params"]["note"]["fields"]["es"] for c, _ in fake.calls if c["action"] == "addNote"]

def test_envio_cierre_a_mitad(ctx, fake_anki):
    sembrar(ctx, ["el uno", "el dos", "el tres"], **A)
    fake_anki.cerrar_tras = 2
    assert anki.send_pending(ctx) == ["слова отправятся в Anki позже"]
    assert [ps(ctx)[w]["anki_id"] is None for w in ("el uno", "el dos", "el tres")] == [True, False, False]
    fake_anki.modo = None
    assert anki.send_pending(ctx) == ["в Anki отправлено слов: 1"]
def test_duplicado_sin_nota(ctx, fake_anki):
    sembrar(ctx, ["el uno", "el dos"], **A)
    fake_anki.errores["addNote"] = "cannot create note because it is a duplicate"
    assert anki.send_pending(ctx) == ["Anki счел дублями и не принял слов: 2; найди и убери дубли в Anki"]   # M18: не молча
    assert es_add(fake_anki) == ["el dos", "el uno"] and len(anki.pendientes(store.load(ctx).vocab)) == 2
def test_coleccion_vacia_no_marca_borradas(ctx, fake_anki, run):                  # I9: Anki переустановлен
    sembrar(ctx, [{"es": "el uno", "anki_id": 901}, {"es": "el dos", "anki_id": 902}, {"es": "el tres", "anki_id": 903}], **A)
    code, out = run("anki", "repasar")
    assert code == 0 and "другая коллекция" in out and "guiDeckReview" not in fake_anki.acciones()
    assert [(p["anki_id"], p["anki_borrada"]) for p in ps(ctx).values()] == [(901, False), (902, False), (903, False)]
    code, out = run("anki", "repasar", "--reenviar")                              # по просьбе ученика слова уходят заново
    assert code == 0 and "отправлено слов: 3" in out and all(p["anki_id"] in fake_anki.notas for p in ps(ctx).values())
def test_respuesta_rara_no_rompe_la_clase(ctx, fake_anki, run, monkeypatch):      # M2: код 13 при записанном уроке
    sembrar(ctx, [], **A)
    monkeypatch.setattr(anki, "ensure_ready", lambda *a: (_ for _ in ()).throw(TypeError("deckNames: null")))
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
    ("perfil_ajeno", PERFIL_AJENO + " (код 11)")])
def test_cambio_sin_anki(ctx, fake_anki, run, tdir, modo, linea):
    sembrar(ctx, ["el billete"], vocab_modo="builtin", anki_perfil="Usuario 1")
    antes = (tdir / ".tutor" / "state.json").read_bytes()
    fake_anki.modo = modo
    code, out = run("perfil", "set", "vocab_modo=anki")
    assert (code, out.strip()) == (11, linea)
    assert (tdir / ".tutor" / "state.json").read_bytes() == antes
def test_anki_a_builtin(ctx, fake_anki, run):
    sembrar(ctx, [{"es": f"la cosa{i}", "anki_id": 100 + i, "dir": "ru_es", "primer_repaso": "2026-12-01", "fsrs": CARD}
                  for i in range(12)] + [{"es": "el borrado", "anki_borrada": True}], **A)
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0 and fake_anki.calls == []
    p = ps(ctx)
    assert all((w["fsrs"], w["primer_repaso"], w["dir"]) == (None, None, "es_ru") for w in p.values())
    assert p["la cosa0"]["anki_id"] == 100 and p["el borrado"]["anki_borrada"] is True
    assert len(vocab.due(store.load(ctx), ctx)) == ctx.cfg.NEW_PER_DAY
    code, out = run("anki", "repasar")
    assert (code, out.strip()) == (10, "словарь ведется в чате: вместо anki repasar вызови tutor vocab due (код 10)")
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
    ids = lambda: {w: (p["anki_id"], p["anki_borrada"]) for w, p in ps(ctx).items()}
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
