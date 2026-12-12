import http.server
import socket
import threading

import pytest
from tutorlib import anki, store
from tutorlib.anki import Anki, AnkiError, MODEL, FIELDS
from fakes import sembrar


def _puerto_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _H403(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.send_response(403)
        self.end_headers()

    def log_message(self, *a):
        pass


def test_url_y_sobre_v6(fake_anki):
    assert anki.URL == "http://127.0.0.1:8765/"
    assert Anki(fake_anki).call("deckNames", 3) == ["Default", "Espanol"]
    assert fake_anki.calls[-1] == ({"action": "deckNames", "version": 6, "params": {}}, 3)  # без "key"
def test_error_de_accion(fake_anki):
    fake_anki.errores["deckNames"] = "boom"
    with pytest.raises(AnkiError) as e:
        Anki(fake_anki).call("deckNames", 3)
    assert (e.value.kind, e.value.detail) == ("accion", "boom")
def test_call_clave(fake_anki):
    fake_anki.modo = "clave"
    with pytest.raises(AnkiError) as e:
        Anki(fake_anki).call("deckNames", 3)
    assert e.value.kind == "clave"
def test_http_transport_errores(monkeypatch):
    p_libre = _puerto_libre()
    mudo = socket.create_server(("127.0.0.1", 0))
    s403 = http.server.HTTPServer(("127.0.0.1", 0), _H403)
    threading.Thread(target=s403.serve_forever, daemon=True).start()
    try:
        _http_casos(monkeypatch, p_libre, mudo, s403)
    finally:
        s403.shutdown(); s403.server_close(); mudo.close()


def _http_casos(monkeypatch, p_libre, mudo, s403):
    for port, kind in ((p_libre, "cerrado"), (mudo.getsockname()[1], "timeout"), (s403.server_port, "permiso")):
        monkeypatch.setattr(anki, "URL", f"http://127.0.0.1:{port}/")
        with pytest.raises(AnkiError) as e:
            anki.http_transport({"action": "version", "version": 6, "params": {}}, 0.3)
        assert e.value.kind == kind
@pytest.mark.parametrize("modo, esperado", [
    ("cerrado", "слова отправятся в Anki позже"),
    ("timeout", "Anki не ответил: закрой в нем открытые окна (код A1)"),
    ("permiso", "AnkiConnect не дал доступа: разреши его в окне Anki (код A2)"),
    ("clave", "в настройках AnkiConnect оставь apiKey пустым (код A3)")])
def test_modos_de_fallo(ctx, fake_anki, modo, esperado):
    fake_anki.modo = modo
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert e.value.kind == modo
    assert anki.linea(e.value, "слова отправятся в Anki позже") == esperado
def test_sin_addon_por_pgrep(ctx, fake_anki, monkeypatch):  # порт закрыт: процесс Anki есть - нет дополнения, нет - Anki закрыт
    fake_anki.modo = "cerrado"
    for vivo, kind in ((True, "sin_addon"), (False, "cerrado")):
        monkeypatch.setattr(anki, "anki_corriendo", lambda: vivo)
        with pytest.raises(AnkiError) as e:
            anki.ensure_ready(ctx, store.load(ctx))
        assert e.value.kind == kind
    assert anki.linea(AnkiError("sin_addon"), "слова отправятся в Anki позже") == (
        "в Anki нет дополнения AnkiConnect: поставь его (код дополнения 2055492159) и перезапусти Anki (код A6)")
def test_perfil_ajeno(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki", anki_perfil="Ana")
    fake_anki.modo = "perfil_ajeno"
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert anki.linea(e.value, "") == ("в Anki открыт другой профиль: переключи его на Ana "
                                       "или скажи сменить профиль в настройках (код A5)")
    assert fake_anki.acciones()[-1] == "getActiveProfile"   # дальше к Anki не обращаемся
def test_sin_perfil_abierto(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki")
    fake_anki.perfil = None
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert e.value.kind == "cerrado" and store.load(ctx).state["perfil"]["anki_perfil"] is None
def test_primer_envio_perfil_mazo_tipo(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki")                          # anki_perfil: null
    fake_anki.mazos, fake_anki.modelos = {"Default"}, {}
    anki.ensure_ready(ctx, store.load(ctx))
    assert store.load(ctx).state["perfil"]["anki_perfil"] == "Usuario 1"
    assert fake_anki.params("createDeck") == {"deck": "Espanol"}
    cm = fake_anki.params("createModel")
    assert (cm["modelName"], cm["inOrderFields"], len(cm["cardTemplates"])) == (MODEL, list(FIELDS), 1)
    n = len(fake_anki.calls)
    anki.ensure_ready(ctx, store.load(ctx))
    assert not {"createDeck", "createModel"} & set(fake_anki.acciones()[n:])
    assert {t for _, t in fake_anki.calls} == {ctx.cfg.ANKI_TIMEOUT_S}
def test_tipo_existente_no_se_toca(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki", anki_perfil="Usuario 1")
    fake_anki.modelos = {MODEL: [*FIELDS, "extra"]}
    anki.ensure_ready(ctx, store.load(ctx))
    assert set(fake_anki.acciones()) == {"requestPermission", "getActiveProfile",
                                         "deckNames", "modelNames", "modelFieldNames"}
    fake_anki.modelos = {MODEL: ["Front", "Back"]}
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert e.value.kind == "accion"
def test_escape_campos_y_busqueda(ctx, fake_anki):
    es = "a<b & c_d:e"
    p = {"es": es, "ru": ["x", "y"], "ejemplos": ["Uso ___ aquí"], "fuente": "clase 2026-12-11"}
    assert anki.campos(p) == {"es": "a&lt;b &amp; c_d:e", "ru": "x, y",
                              "ejemplo": "Uso [a&lt;b &amp; c_d:e] aquí", "fuente": "clase 2026-12-11"}
    assert anki.query_es(es) == r'"note:Espanol tutor" "es:a&lt;b &amp; c\_d\:e"'
    nid = fake_anki.add_nota({"es": "a&lt;b &amp; c_d:e"})
    assert anki.buscar_nota(ctx, es, "Espanol") == nid
