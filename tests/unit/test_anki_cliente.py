import contextlib
import http.server
import socket
import subprocess
import threading
import time

import pytest
from tutorlib import anki, store
from tutorlib.anki import Anki, AnkiError, MODEL, FIELDS, KINDS
from tutorlib.ctx import Config
from fakes import sembrar

SOBRE = {"action": "version", "version": 6, "params": {}}


@contextlib.contextmanager
def _servidor(status=200, cuerpo=b"", gota=0.0, sin_respuesta=False):
    """gota: отдавать тело по байту с такой паузой (медленный ответ); sin_respuesta: оборвать соединение молча."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            if sin_respuesta:
                self.close_connection = True
                return
            self.send_response(status)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            try:
                for i in range(len(cuerpo)) if gota else [None]:
                    self.wfile.write(cuerpo[i:i + 1] if gota else cuerpo)
                    self.wfile.flush()
                    time.sleep(gota)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}/"
    finally:
        srv.shutdown(); srv.server_close()


def test_url_y_sobre_v6(fake_anki):
    assert Anki(fake_anki).url == Config.ANKI_URL == "http://127.0.0.1:8765/"
    assert Anki(fake_anki).call("deckNames", 3) == ["Default", "Espanol"]
    assert fake_anki.calls[-1] == ({"action": "deckNames", "version": 6, "params": {}}, 3)  # без "key"
    assert fake_anki.url == Config.ANKI_URL
    Anki(fake_anki, "http://127.0.0.1:1/").call("deckNames", 3)
    assert fake_anki.url == "http://127.0.0.1:1/"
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
@pytest.mark.parametrize("resp", [[1], "ok", None, {"error": None}])   # не объект или нет result
def test_call_forma_de_respuesta(resp):
    with pytest.raises(AnkiError) as e:
        Anki(lambda *_: resp).call("deckNames", 3)
    assert e.value.kind == "accion"
    assert Anki(lambda *_: {"result": None, "error": None}).call("deleteNotes", 3) is None
def test_http_transport_errores(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as mudo:   # принимает соединения, не отвечает
        with pytest.raises(AnkiError) as e:
            anki.http_transport(SOBRE, 0.3, f"http://127.0.0.1:{mudo.getsockname()[1]}/")
        assert e.value.kind == "timeout"
    # порт «закрыт» подменой, а не поиском свободного: занятый-но-неслушающий порт на macOS молчит, а освобожденный можно перехватить
    monkeypatch.setattr(socket, "create_connection", lambda *_, **__: (_ for _ in ()).throw(ConnectionRefusedError()))
    with pytest.raises(AnkiError) as e:
        anki.http_transport(SOBRE, 0.3, "http://127.0.0.1:8765/")
    assert e.value.kind == "cerrado"
    monkeypatch.undo()
    for kw, kind in (({"status": 403}, "permiso"), ({"status": 500}, "accion"), ({"cuerpo": b"<html>no json"}, "accion"),
                     ({"cuerpo": b"\xff\xfe"}, "accion"), ({"sin_respuesta": True}, "timeout")):   # сброс - не «Anki закрыта»
        with _servidor(**kw) as url, pytest.raises(AnkiError) as e:
            anki.http_transport(SOBRE, 0.5, url)
        assert e.value.kind == kind, kw
def test_http_transport_sin_result():
    with _servidor(cuerpo=b'{"error": null}') as url, pytest.raises(AnkiError) as e:
        Anki(anki.http_transport, url).call("version", 0.5)
    assert e.value.kind == "accion"
    with _servidor(cuerpo=b'{"result": 6, "error": null}') as url:
        assert Anki(anki.http_transport, url).call("version", 0.5) == 6
def test_http_transport_respuesta_lenta():   # таймаут сокета на чтение не спас бы: байты идут по одному
    t0 = time.monotonic()
    with _servidor(cuerpo=b'{"result": 1, "error": null}' + b" " * 40, gota=0.1) as url, pytest.raises(AnkiError) as e:
        anki.http_transport(SOBRE, 0.4, url)
    assert e.value.kind == "timeout" and time.monotonic() - t0 < 0.9
def test_http_transport_plazo_total(monkeypatch):   # срок всего обмена вышел между шагами: таймаут, а не зависание
    reloj = iter([0.0])
    monkeypatch.setattr(anki.time, "monotonic", lambda: next(reloj, 100.0))
    with socket.create_server(("127.0.0.1", 0)) as mudo, pytest.raises(AnkiError) as e:
        anki.http_transport(SOBRE, 0.3, f"http://127.0.0.1:{mudo.getsockname()[1]}/")
    assert e.value.kind == "timeout"
def test_anki_corriendo_real(monkeypatch):
    monkeypatch.undo()   # автофикстура подменяет anki_corriendo: здесь нужна настоящая
    visto = []

    def run(cmd, **kw):
        visto.append((cmd, kw["timeout"]))
        return subprocess.CompletedProcess(cmd, 0 if len(visto) == 1 else 1)
    monkeypatch.setattr(anki.subprocess, "run", run)
    assert (anki.anki_corriendo(), anki.anki_corriendo()) == (True, False)
    assert visto[0] == (["pgrep", "-ix", "Anki"], 1)
    for exc in (FileNotFoundError(), subprocess.TimeoutExpired("pgrep", 1)):
        monkeypatch.setattr(anki.subprocess, "run", lambda *_, _e=exc, **__: (_ for _ in ()).throw(_e))
        assert anki.anki_corriendo() is False
def test_codigos_a1_a6_fijos():   # A1-A6 стоят в тексте для ученика и в справке: порядок KINDS менять нельзя
    assert KINDS == ("timeout", "permiso", "clave", "accion", "perfil", "sin_addon")
    for i, kind in enumerate(KINDS, 1):
        assert anki.linea(AnkiError(kind, "Ana"), "").endswith(f"(код A{i})")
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
        monkeypatch.setattr(anki, "anki_corriendo", lambda vivo=vivo: vivo)
        with pytest.raises(AnkiError) as e:
            anki.ensure_ready(ctx, store.load(ctx))
        assert e.value.kind == kind
    assert anki.linea(AnkiError("sin_addon"), "слова отправятся в Anki позже") == (
        "в Anki нет дополнения AnkiConnect: скажи мне «поставь AnkiConnect» или поставь его сам (Инструменты - Дополнения - Получить дополнения, код 2055492159) и перезапусти Anki (код A6)")
def test_perfil_ajeno(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki", anki_perfil="Ana")
    fake_anki.modo = "perfil_ajeno"
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert anki.linea(e.value, "") == ("в Anki открыт другой профиль: переключи его на Ana "
                                       "или скажи мне «смени профиль Anki» (код A5)")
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
    cms = [c["params"] for c, _ in fake_anki.calls if c["action"] == "createModel"]
    assert [(cm["modelName"], cm["inOrderFields"], len(cm["cardTemplates"])) for cm in cms] == \
        [(MODEL, [*FIELDS, "prod"], 2), (anki.MODEL_FORMA, list(anki.FIELDS_FORMA), 1)]
    n = len(fake_anki.calls)
    anki.ensure_ready(ctx, store.load(ctx))
    assert not {"createDeck", "createModel"} & set(fake_anki.acciones()[n:])
    assert {t for _, t in fake_anki.calls} == {ctx.cfg.ANKI_TIMEOUT_S}
def test_tipo_existente_no_se_toca(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki", anki_perfil="Usuario 1")
    fake_anki.modelos = {MODEL: [*FIELDS, "prod", "extra"], anki.MODEL_FORMA: list(anki.FIELDS_FORMA)}
    anki.ensure_ready(ctx, store.load(ctx))
    assert set(fake_anki.acciones()) == {"requestPermission", "getActiveProfile",
                                         "deckNames", "modelNames", "modelFieldNames", "modelTemplates"}
    fake_anki.modelos = {MODEL: ["Front", "Back"]}
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert e.value.kind == "accion"
    assert anki.linea(e.value, "") == f"в Anki изменили тип заметок «{MODEL}»: верни ему поля es, ru, ejemplo, fuente (код A4)"
    fake_anki.modelos = {MODEL: ["ru", "es", "ejemplo", "fuente"]}   # дубли Anki ищет по первому полю
    with pytest.raises(AnkiError) as e:
        anki.ensure_ready(ctx, store.load(ctx))
    assert (e.value.kind, e.value.detail) == ("accion", "campos")
def test_ensure_ready_devuelve_mazos(ctx, fake_anki):
    sembrar(ctx, vocab_modo="anki", anki_perfil="Usuario 1", anki_mazo="Nueva")
    assert anki.ensure_ready(ctx, store.load(ctx)) == {"Default", "Espanol", "Nueva"}
    assert fake_anki.acciones().count("deckNames") == 1
@pytest.mark.parametrize("unidad, tags", [(None, ["tutor"]), ("5", ["tutor", "unidad_5"]),
                                          ("  Marcha  3: B1 ", ["tutor", "unidad_Marcha_3_B1"]), (":", ["tutor"])])
def test_tag_de_unidad(ctx, unidad, tags):
    sembrar(ctx, unidad=unidad)
    assert anki._tags_base(store.load(ctx)) == tags
def test_buscar_nota_sin_acierto_en_su_mazo(ctx, fake_anki, monkeypatch):
    ajena = fake_anki.add_nota({"es": "el tren"}, mazo="Otra")
    parecida = fake_anki.add_nota({"es": "El tren"})    # Anki ищет без учета регистра, поле не совпадает
    propia = fake_anki.add_nota({"es": "el tren"})
    monkeypatch.setattr(fake_anki, "_find_notes", lambda q: [parecida] if "deck:" in q else [ajena, propia])
    assert anki.buscar_nota(ctx, {"es": "el tren"}, "Espanol") == min(ajena, propia)   # в своей колоде точного нет: вся коллекция
def test_escape_campos_y_busqueda(ctx, fake_anki):
    es = "a<b & c_d:e"
    p = {"es": es, "ru": ["x", "y"], "ejemplos": ["Uso ___ aquí"], "fuente": "clase 2026-12-11"}
    assert anki.campos(p) == {"es": "a&lt;b &amp; c_d:e", "ru": "x, y",
                              "ejemplo": "Uso [a&lt;b &amp; c_d:e] aquí", "fuente": "clase 2026-12-11"}
    assert anki.query_es({"es": es}) == r'"note:Espanol tutor" "es:a&lt;b &amp; c\_d\:e"'
    nid = fake_anki.add_nota({"es": "a&lt;b &amp; c_d:e"})
    assert anki.buscar_nota(ctx, {"es": es}, "Espanol") == nid
