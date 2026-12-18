"""Сервер панели (план карточек, этап 3): защита, API, жизнь процесса, tutor panel. Сервер - в потоке на 127.0.0.1:0."""
import dataclasses
import http.client
import json
import os
import socket
import sqlite3
import stat
import sys
import threading
import time
from contextlib import closing
from urllib.parse import urlencode

import pytest

from conftest import vocab_de
from fakes import sembrar
from tutorlib import anki, cli, memoria, render, servidor, store, textin, vocabdb

LANZAR, NAVEGADOR = servidor.lanzar, servidor.navegador   # настоящие: conftest.sin_servidor подменяет их в каждом тесте


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def srv(ctx, cfg):
    ctx.cfg = dataclasses.replace(cfg, SERVIDOR_LOCK_WAIT_S=0.2)
    sembrar(ctx, ["el billete", "la casa", "el perro"])
    s = servidor.Servidor(ctx, Reloj())
    servidor._escribir_archivo(ctx, s.info())
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def pedir(s, metodo, ruta, cuerpo=None, *, host="ok", cookie=None, h=None, raw=None):
    """Запрос как от страницы: по умолчанию правильный Host, X-Tutor и JSON; h дополняет или убирает (None) заголовки."""
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
    c.putrequest(metodo, ruta, skip_host=True, skip_accept_encoding=True)
    hs = {"Host": f"127.0.0.1:{s.port}" if host == "ok" else host}
    if metodo == "POST":
        hs |= {"X-Tutor": "1", "Content-Type": "application/json"}
    if cookie:   # строка - одна cookie (повтор чужим сервером), пара из entrar - cookie и ключ страницы, как у страницы
        galleta, llave = cookie if isinstance(cookie, tuple) else (cookie, None)
        hs["Cookie"] = f"{s.cookie}={galleta}"
        if llave:
            hs["X-Tutor"] = llave
    body = raw if raw is not None else json.dumps(cuerpo or {}).encode() if metodo == "POST" else b""
    if metodo == "POST":
        hs["Content-Length"] = str(len(body))
    for k, v in (h or {}).items():
        hs[k] = v
    for k, v in hs.items():
        for x in (v if isinstance(v, list) else [v]):
            if x is not None:
                c.putheader(k, x)
    c.endheaders(body or None)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data), r
    except ValueError:
        return r.status, data, r


def entrar(s) -> tuple[str, str]:
    """Ссылка tutor panel: токен по секрету, обмен на cookie и ключ страницы (из фрагмента 303)."""
    st, b, _ = pedir(s, "POST", "/api/token", {"secreto": s.secreto})
    assert st == 200
    st, _, r = pedir(s, "GET", "/?t=" + b["t"])
    assert st == 303 and r.getheader("Location").startswith("/#k=")
    return r.getheader("Set-Cookie").split(";")[0].split("=", 1)[1], r.getheader("Location").removeprefix("/#k=")


def beacon(llave, **cuerpo):   # sendBeacon: без X-Tutor, text/plain, ключ в теле
    return {"raw": json.dumps({**cuerpo, "k": llave}).encode() if llave else json.dumps(cuerpo).encode(),
            "h": {"Content-Type": "text/plain;charset=UTF-8", "X-Tutor": None, "Sec-Fetch-Site": "same-origin"}}


# --- защита -------------------------------------------------------------------------------------------------------

def test_canje_cookie_y_cabeceras(srv):
    st, b, _ = pedir(srv, "POST", "/api/token", {"secreto": srv.secreto})
    st, _, r = pedir(srv, "GET", "/?t=" + b["t"] + "&x=1&ir=palabra:12")
    galleta, destino = r.getheader("Set-Cookie"), r.getheader("Location")
    llave = destino.removeprefix("/#k=").split("&")[0]
    assert st == 303 and destino == f"/#k={llave}&ir=palabra%3A12" and len(llave) > 30   # токен ушел из адреса
    assert galleta.startswith(f"tutor_{srv.port}=") and "HttpOnly" in galleta and "SameSite=Strict" in galleta
    sesion = galleta.split(";")[0].split("=", 1)[1]
    assert pedir(srv, "GET", "/?t=" + b["t"])[:2] == (403, servidor.ENLACE_VIEJO.encode())   # второй раз - нет
    st, _, r = pedir(srv, "GET", "/?t=" + b["t"] + "&ir=otra", cookie=sesion)   # уже вошел: чистый адрес, ключ второй раз не выдается
    assert st == 303 and r.getheader("Set-Cookie") is None and r.getheader("Location") == "/"
    st, html, r = pedir(srv, "GET", "/", cookie=sesion)   # страница - по cookie, ключа в ней нет
    assert llave.encode() not in html
    assert st == 200 and b'<link rel="stylesheet" href="/static/panel.css">' in html and b"<style" not in html
    assert html.count(b"<script") == 1 and b'<script src="/static/panel.js">' in html and b"://" not in html
    assert r.getheader("Content-Security-Policy") == servidor.CSP and "script-src 'self'" in servidor.CSP
    assert "'unsafe-inline'" not in servidor.CSP and "default-src 'none'" in servidor.CSP
    assert (r.getheader("X-Content-Type-Options"), r.getheader("Referrer-Policy")) == ("nosniff", "no-referrer")
    assert r.getheader("Access-Control-Allow-Origin") is None
    st, css, r = pedir(srv, "GET", "/static/panel.css", cookie=sesion)
    assert css == render.CSS.encode() and r.getheader("Content-Type").startswith("text/css")   # проверки дизайна test_render - и здесь
    st, js, r = pedir(srv, "GET", "/static/panel.js", cookie=sesion)
    assert js.decode().startswith(render.JS) and "sendBeacon" in js.decode()
    st, _, r = pedir(srv, "GET", "/api/estado", cookie=(sesion, llave))
    assert st == 200 and r.getheader("Cache-Control") == "no-store"


def test_cookie_sin_llave_no_basta(srv, ctx):   # другой сервер на 127.0.0.1 получил cookie и повторяет ее сырым клиентом
    galleta, llave = entrar(srv)
    otra = entrar(srv)[1]
    antes = (ctx.tdir / "vocab.db").read_bytes()
    for h in ({}, {"X-Tutor": "1"}, {"X-Tutor": otra}, {"X-Tutor": llave[:-1]}, {"X-Tutor": [llave, llave]}):
        for metodo, ruta, cuerpo in (("GET", "/api/estado", None), ("GET", "/api/palabras", None), ("GET", "/api/palabra/1", None),
                                     ("POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k"}),
                                     ("POST", "/api/palabra/1", {"nota": "x"}), ("POST", "/api/fin", {})):
            st, b, _ = pedir(srv, metodo, ruta, cuerpo, cookie=galleta, h=h)
            assert st == 403 and "ключа" in b["error"], (h, ruta)
    assert (ctx.tdir / "vocab.db").read_bytes() == antes
    assert pedir(srv, "GET", "/api/estado", cookie=(galleta, llave))[0] == 200


def test_panel_js_conexion():   # общий скрипт страницы: ключ, пульс при возврате, обрыв связи - строкой ученику
    js = servidor.PANEL_JS
    for x in ('sessionStorage.setItem("tutor-k"', 'history.replaceState', '"X-Tutor": LLAVE', '"visibilitychange"',
              'addEventListener("focus", pulso)', 'r.status === 403', 'setAttribute("role", "status")', "«открой панель»",
              "sinGuardar.push", "не сохранено ответов", "e.status === 503", "k: LLAVE", "window.tutor"):
        assert x in js, x
    assert "ё" not in js and "—" not in js


def test_token_caduca(srv):
    t = pedir(srv, "POST", "/api/token", {"secreto": srv.secreto})[1]["t"]
    srv.reloj.t += srv.ctx.cfg.SERVIDOR_TOKEN_S + 1
    assert pedir(srv, "GET", "/?t=" + t)[0] == 403
    assert pedir(srv, "POST", "/api/token", {"secreto": "x" + srv.secreto})[0] == 403
    assert pedir(srv, "POST", "/api/token", {})[0] == 403


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example:{p}", "127.0.0.1:{q}", "localhost", "127.0.0.1",
                                  "[::1]:{p}", "0.0.0.0:{p}", "evil.example:{p}", None, ["127.0.0.1:{p}", "evil.example"]])
def test_host_ajeno(srv, host):   # DNS rebinding: и /api/salud, и страница, и токен
    def f(x):
        return x.format(p=srv.port, q=srv.port + 1) if isinstance(x, str) else x
    h = [f(x) for x in host] if isinstance(host, list) else f(host)
    for metodo, ruta in (("GET", "/api/salud"), ("GET", "/"), ("POST", "/api/token")):
        st, b, r = pedir(srv, metodo, ruta, {"secreto": srv.secreto}, host=h)
        assert st == 403 and b == {"error": "неверный адрес сервера"}, (metodo, ruta)


def test_salud_sin_cookie_y_localhost(srv):
    for host in (f"127.0.0.1:{srv.port}", f"localhost:{srv.port}"):
        st, b, _ = pedir(srv, "GET", "/api/salud", host=host)
        assert st == 200 and b["nonce"] == srv.nonce and "secret" not in json.dumps(b)


def test_sin_cookie(srv):
    entrar(srv)
    assert pedir(srv, "GET", "/")[:2] == (403, servidor.SIN_COOKIE.encode())
    for cookie in (None, "otra", "a" * 43):
        assert pedir(srv, "GET", "/api/estado", cookie=cookie)[0] == 403
        assert pedir(srv, "POST", "/api/pulso", {"pagina": "p1"}, cookie=cookie)[0] == 403
        assert pedir(srv, "GET", "/static/panel.js", cookie=cookie)[0] == 403
    sesion, llave = entrar(srv)   # cookie сервера на другом порту того же 127.0.0.1 не подходит
    assert pedir(srv, "GET", "/api/estado", h={"Cookie": f"tutor_{srv.port + 1}={sesion}", "X-Tutor": llave})[0] == 403
    assert pedir(srv, "GET", "/api/estado", h={"Cookie": 'x="\\'})[0] == 403   # кривой Cookie - не 500


@pytest.mark.parametrize("cambio, code", [
    ({"X-Tutor": None}, 403), ({"X-Tutor": "0"}, 403), ({"Content-Type": "text/plain"}, 415),
    ({"Content-Type": None}, 415), ({"Origin": "http://evil.example"}, 403), ({"Origin": "null"}, 403),
    ({"Origin": "http://127.0.0.1:1"}, 403), ({"Sec-Fetch-Site": "cross-site"}, 403), ({"Sec-Fetch-Site": "same-site"}, 403),
    ({"Content-Length": "70000"}, 413), ({"Content-Length": None}, 411), ({"Content-Length": "-1"}, 411),
    ({"Transfer-Encoding": "chunked"}, 411), ({"Origin": "http://{h}", "Sec-Fetch-Site": "same-origin"}, 200), ({}, 200),
])
def test_post_reglas(srv, cambio, code):
    sesion = entrar(srv)
    h = {k: v.format(h=f"127.0.0.1:{srv.port}") if v else v for k, v in cambio.items()}
    st, b, r = pedir(srv, "POST", "/api/pulso", {"pagina": "p1"}, cookie=sesion, h=h)
    assert st == code, b
    assert r.getheader("Access-Control-Allow-Origin") is None


@pytest.mark.parametrize("raw, code", [(b"{", 400), (b"[1]", 400), (b"\xff", 400), (b"[" * 5000, 400), (b'"x"', 400)])
def test_json_malo(srv, raw, code):
    sesion = entrar(srv)
    st, b, _ = pedir(srv, "POST", "/api/responder", raw=raw, cookie=sesion)
    assert st == code and isinstance(b["error"], str)


def test_rutas_fijas(srv):
    sesion = entrar(srv)
    for ruta in ("/dashboard.html", "/../.tutor/servidor.json", "/static/../.tutor/state.json", "/.tutor/vocab.db",
                 "/api/palabra/0", "/api/palabra/x", "/static/"):
        assert pedir(srv, "GET", ruta, cookie=sesion)[0] == 404, ruta
    assert pedir(srv, "PUT", "/api/pulso", cookie=sesion)[0] == 501
    assert pedir(srv, "OPTIONS", "/api/pulso", cookie=sesion)[0] == 501


def test_adios_como_beacon(srv):   # sendBeacon: без X-Tutor, тело text/plain; нужны cookie, ключ в теле и same-origin
    galleta, llave = entrar(srv)
    b = beacon(llave, pagina="p1")
    assert pedir(srv, "POST", "/api/adios", raw=b["raw"], cookie=galleta, h={**b["h"], "Sec-Fetch-Site": None})[0] == 403
    assert pedir(srv, "POST", "/api/adios", **b)[0] == 403   # без cookie
    assert pedir(srv, "POST", "/api/adios", cookie=galleta, raw=b["raw"], h={**b["h"], "Origin": "http://evil.example"})[0] == 403
    assert pedir(srv, "POST", "/api/adios", cookie=galleta, **beacon(None, pagina="p1"))[0] == 403   # повтор cookie без ключа
    assert pedir(srv, "POST", "/api/adios", cookie=galleta, **beacon(llave[:-1], pagina="p1"))[0] == 403
    assert srv.fin_en is None
    st, _, _ = pedir(srv, "POST", "/api/adios", cookie=galleta, **b)
    assert st == 200 and srv.fin_en == srv.reloj.t + srv.ctx.cfg.SERVIDOR_GRACIA_S


# --- API ----------------------------------------------------------------------------------------------------------

def test_sesion_de_repaso(srv, ctx):
    sesion = entrar(srv)
    st, e, _ = pedir(srv, "GET", "/api/estado", cookie=sesion)
    assert st == 200 and e["modo"] == "builtin" and e["respuesta"] == "auto" and e["hoy"]["en_cola"] == 3 and not e["terminado"]
    st, c, _ = pedir(srv, "GET", "/api/cola", cookie=sesion)
    t = c["tarjetas"][0]
    assert st == 200 and c["nuevas"] == 3 and {x["pid"] for x in c["tarjetas"]} == {1, 2, 3}
    assert (t["tarjeta"], t["tipo"], t["escribir"], t["nueva"]) == ("rec", "ES-RU", False, True)
    assert t["frente"] == next(p["es"] for p in vocab_de(ctx.root)["palabras"] if p["id"] == t["pid"]) and t["respuestas"] == ["перевод"]
    pedido = {"pid": t["pid"], "tarjeta": "rec", "r": "ok", "ms": 4200, "clave": "k-1"}
    st, a, _ = pedir(srv, "POST", "/api/responder", pedido, cookie=sesion)
    assert st == 200 and a["practica"] is False and a["rating"] == "good" and a["due"] > "2026-12-11" and a["intervalo_dias"] > 0
    assert pedir(srv, "POST", "/api/responder", pedido, cookie=sesion)[1] == a   # тот же clave: повтор запроса, а не вторая оценка
    filas = [r for r in vocab_de(ctx.root)["repasos"] if r["palabra"] == t["pid"]]
    assert len(filas) == 1 and (filas[0]["src"], filas[0]["ms"], filas[0]["clave"]) == ("panel", 4200, "k-1")
    st, b, _ = pedir(srv, "POST", "/api/responder", {**pedido, "r": "fallo", "clave": "k-2"}, cookie=sesion)
    assert st == 200 and b["practica"] is True   # повтор в тот же день не двигает расписание
    st, b, _ = pedir(srv, "POST", "/api/deshacer", {"pid": t["pid"]}, cookie=sesion)
    assert st == 200 and b["r"] == "ok"
    assert memoria.nueva(next(p for p in vocab_de(ctx.root)["palabras"] if p["id"] == t["pid"]))
    assert pedir(srv, "POST", "/api/deshacer", {"pid": t["pid"]}, cookie=sesion)[0] == 409
    assert srv.sucio


def test_fallidas_vuelven_tras_recargar(srv, ctx):   # перезагрузка страницы: проваленные сегодня - в repetir до успеха
    sesion = entrar(srv)
    for pid, r, k in ((1, "fallo", "a"), (2, "ok", "b"), (3, "fallo", "c"), (3, "ok", "d")):
        assert pedir(srv, "POST", "/api/responder", {"pid": pid, "tarjeta": "rec", "r": r, "clave": k}, cookie=sesion)[0] == 200
    st, c, _ = pedir(srv, "GET", "/api/cola", cookie=sesion)
    assert st == 200 and c["tarjetas"] == [] and [(x["pid"], x["tarjeta"]) for x in c["repetir"]] == [(1, "rec")]


def test_deshacer_repeticion_tras_recargar(srv, ctx):   # отмена верного повтора проваленной карточки доходит до сервера
    sesion = entrar(srv)
    for r, k in (("fallo", "a"), ("ok", "b")):
        assert pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": r, "clave": k}, cookie=sesion)[0] == 200
    assert pedir(srv, "GET", "/api/cola", cookie=sesion)[1]["repetir"] == []
    assert pedir(srv, "POST", "/api/deshacer", {"pid": 1, "clave": "b"}, cookie=sesion)[0] == 200
    assert [(x["pid"], x["tarjeta"]) for x in pedir(srv, "GET", "/api/cola", cookie=sesion)[1]["repetir"]] == [(1, "rec")]
    assert pedir(srv, "POST", "/api/deshacer", {"pid": 1, "clave": "b"}, cookie=sesion)[0] == 409   # повторно нечего отменять
    assert pedir(srv, "POST", "/api/deshacer", {"pid": 1, "clave": "a b"}, cookie=sesion)[0] == 400


@pytest.mark.parametrize("cambio", [{"pid": "1"}, {"pid": True}, {"tarjeta": "x"}, {"r": "bien"}, {"clave": ""},
                                    {"clave": "a b"}, {"clave": None}, {"ms": "5"}, {"ms": -1}, {"resp": 5}, {"resp": "x" * 201}])
def test_responder_valida(srv, cambio):
    sesion = entrar(srv)
    st, b, _ = pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k", **cambio}, cookie=sesion)
    assert st == 400 and b["error"]


def test_responder_errores_de_datos(srv):
    sesion = entrar(srv)
    st, b, _ = pedir(srv, "POST", "/api/responder", {"pid": 99, "tarjeta": "rec", "r": "ok", "clave": "k"}, cookie=sesion)
    assert st == 409 and "99" in b["error"]
    st, b, _ = pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "prod", "r": "ok", "clave": "k"}, cookie=sesion)
    assert st == 400 and "закрыта" in b["error"]


def test_ajustes(srv, ctx):   # настройки повтора из панели: проверки perfil set, только state.json, ответ - новое состояние
    sesion = entrar(srv)
    db = (ctx.tdir / "vocab.db").read_bytes()
    st, e, _ = pedir(srv, "POST", "/api/ajustes", {"respuesta": "escribir", "minutos_dia": 30}, cookie=sesion)
    assert st == 200 and (e["respuesta"], e["minutos_dia"], e["modo"]) == ("escribir", 30, "builtin") and e["hoy"]
    assert json.loads((ctx.tdir / "state.json").read_text("utf-8"))["perfil"].items() >= {"respuesta": "escribir", "minutos_dia": 30}.items()
    assert (ctx.tdir / "vocab.db").read_bytes() == db and srv.sucio
    assert pedir(srv, "POST", "/api/ajustes", {"minutos_dia": "45"}, cookie=sesion)[1]["minutos_dia"] == 45
    assert pedir(srv, "GET", "/api/cola", cookie=sesion)[1]["tarjetas"][0]["escribir"] is True   # ввод и на ES-RU
    for malo in ({}, {"minutos_dia": 4}, {"minutos_dia": 121}, {"minutos_dia": True}, {"minutos_dia": 1.5}, {"minutos_dia": "1e2"},
                 {"minutos_dia": "١٥"}, {"respuesta": "voz"}, {"respuesta": None}, {"respuesta": ["auto"]}, {"vocab_modo": "anki"},
                 {"respuesta": "auto", "nombre": "x"}):
        st, b, _ = pedir(srv, "POST", "/api/ajustes", malo, cookie=sesion)
        assert st == 400 and b["error"], malo
    perfil = json.loads((ctx.tdir / "state.json").read_text("utf-8"))["perfil"]
    assert (perfil["respuesta"], perfil["minutos_dia"], perfil["vocab_modo"]) == ("escribir", 45, "builtin")


@pytest.mark.parametrize("cambio, code", [({"X-Tutor": None}, 403), ({"Origin": "http://evil.example"}, 403),
                                          ({"Sec-Fetch-Site": "cross-site"}, 403), ({"Content-Type": "text/plain"}, 415),
                                          ({"Content-Length": "70000"}, 413), ({}, 200)])
def test_ajustes_seguridad(srv, ctx, cambio, code):
    sesion = entrar(srv)
    st, _, _ = pedir(srv, "POST", "/api/ajustes", {"minutos_dia": 20}, cookie=sesion, h=cambio)
    assert st == code
    assert json.loads((ctx.tdir / "state.json").read_text("utf-8"))["perfil"]["minutos_dia"] == (20 if code == 200 else 15)
    assert pedir(srv, "POST", "/api/ajustes", {"minutos_dia": 20}, cookie=sesion[0])[0] == 403   # cookie без ключа страницы
    assert pedir(srv, "POST", "/api/ajustes", {"minutos_dia": 20})[0] == 403


def test_pagina_servida_con_tarjetas(srv, ctx):
    sesion = entrar(srv)
    st, html, _ = pedir(srv, "GET", "/", cookie=sesion)
    html = html.decode()
    assert st == 200 and '<label for="tab-tarjetas">Карточки</label>' in html and 'id="repaso"' in html and 'id="d-q"' in html
    assert 'id="lista"' not in html and "<style" not in html and "style=" not in html
    js = pedir(srv, "GET", "/static/panel.js", cookie=sesion)[1].decode()
    assert js == servidor.PANEL_JS and "innerHTML" not in js and "insertAdjacentHTML" not in js and "://" not in js
    for x in ('"/api/cola"', '"/api/comprobar"', '"/api/responder"', '"/api/deshacer"', '"/api/fin"', '"/api/ajustes"',
              '"/api/palabras?"', '"/api/palabra/"', '"/api/etiquetas"', "aria-keyshortcuts", "localStorage", 'ancla.get("ir")',
              "e.repeat", "KeyZ", "Digit|Numpad", 'spellcheck: "false"', "ñ", "¿", "¡", "Math.round", "h.res.practica"):
        assert x in js, x
    # смещение страницы словаря - локальное, кнопка «Показать еще» заперта на время запроса; тег без Enter уходит с «Сохранить»;
    # после сохранения фокус на заголовке; строка о прошлой карточке начинается со слова
    assert "D.offset = off;" in js and '$("d-mas").disabled = !!desde' in js and "D.offset = desde" not in js
    assert "async function guardarFicha() {\n    agregar();" in js and "pintarFicha(r, await meta()).focus()" in js
    assert 'palabra(c), ": " + antes' in js
    assert "ё" not in js and "—" not in js and "–" not in js and "осталось" not in js and "просроч" not in js


@pytest.mark.parametrize("ir, ok", [("repaso", True), ("palabras", True), ("palabra:12", True), ("buscar:tag:verbo es:debil", True),
                                    ("buscar:", False), ("palabra:0", False), ("palabra:x", False), ("repasos", False),
                                    ("buscar:" + "x" * 200, False), ("", False)])
def test_ir(ir, ok):
    if ok:
        assert servidor.validar_ir(ir) == ir
    else:
        with pytest.raises(servidor.TutorError):
            servidor.validar_ir(ir)


def test_escribir_perfil_respuesta(ctx):
    p = {"id": 1, "es": "el billete", "ru": ["билет"], "ejemplos": ["Compré el {billete}."], "forma": None}
    for modo, rec, prod in (("auto", False, True), ("botones", False, False), ("escribir", True, True), (None, False, True)):
        assert (servidor.tarjeta_vista(p, "rec", 0, {"respuesta": modo}, False)["escribir"],
                servidor.tarjeta_vista(p, "prod", 0, {"respuesta": modo}, False)["escribir"]) == (rec, prod), modo
    f = {"id": 2, "es": "tuvieron", "ru": ["tener - indefinido (прош. законч.), ellos"], "ejemplos": ["Ellos ___ suerte."],
         "forma": {"inf": "tener", "tiempo": "indefinido", "persona": "ellos"}}
    v = servidor.tarjeta_vista(f, "prod", 0, {}, False)
    assert (v["tipo"], v["escribir"], v["respuestas"], v["forma"]) == ("ФОРМА", True, ["tuvieron"], f["ru"][0])
    # артикль у поля - только без пропуска в примере: в примере он уже стоит перед ___
    art = lambda es, ej: servidor.tarjeta_vista({**p, "es": es, "ejemplos": ej}, "prod", 0, {}, False)["articulo"]
    assert (art("el billete", ["Compré el {billete}."]), art("el billete", []), art("el/la estudiante", []),
            art("acostarse", []), art("un poco de", [])) == (None, "el", "el/la", None, "un")
    assert servidor.tarjeta_vista({**p, "ejemplos": []}, "rec", 0, {}, False)["articulo"] is None


def test_comprobar(srv, ctx):
    sesion = entrar(srv)
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(ejemplos=["Compré el {billete} ayer."], prod_abierta=True))
    casos = {"el billete": "exacto", "billete": "exacto", "  billete ": "exacto", " el billete\t": "exacto", "la billete": "articulo", "el bíllete": "tilde",
             "el bilete": "casi", "el perro": "no", "": "no", "El Billete.": "exacto"}
    for resp, v in casos.items():
        st, b, _ = pedir(srv, "POST", "/api/comprobar", {"pid": 1, "tarjeta": "prod", "resp": resp, "n": 0}, cookie=sesion)
        assert st == 200 and b["veredicto"] == v and b["propuesta"] == {"exacto": "ok", "tilde": "pista"}.get(v, "fallo"), resp
    st, b, _ = pedir(srv, "POST", "/api/comprobar", {"pid": 1, "tarjeta": "rec", "resp": "ПЕРЕВОД"}, cookie=sesion)
    assert b["veredicto"] == "exacto" and b["respuestas"] == ["перевод"]
    assert pedir(srv, "POST", "/api/comprobar", {"pid": 9, "tarjeta": "rec", "resp": "x"}, cookie=sesion)[0] == 404
    assert pedir(srv, "POST", "/api/comprobar", {"pid": 1, "tarjeta": "rec", "resp": None}, cookie=sesion)[0] == 400


def test_veredicto():
    v = textin.veredicto
    assert v("año", ["ano"]) == "tilde" and v("ano", ["año"]) == "tilde" and v("ёж", ["еж"]) == "exacto"
    assert v("banco", ["banco (dinero)"]) == "exacto" and v("los billete", ["el billete"]) == "articulo"
    assert v("una casa", ["la casa"]) == "articulo" and v("casas", ["casa"]) == "casi" and v("cas", ["casa"]) == "casi"
    assert v("caza", ["casa", "caza"]) == "exacto" and v("xyz", ["casa"]) == "no"


def test_palabras_y_filtros(srv, ctx):
    sesion = entrar(srv)
    store.write_cycle(ctx, lambda d: [d.vocab["palabras"][0].update(etiquetas=["marcha3::u5"], tags=["sustantivo", "nivel_a2"], campo=14),
                                      d.vocab["palabras"][1].update(suspendida=True, etiquetas=["marcha3"])])
    def ids(q, **kw):
        st, b, _ = pedir(srv, "GET", "/api/palabras?" + urlencode({"q": q, **kw}), cookie=sesion)
        assert st == 200, b
        return b["total"], [f["id"] for f in b["filas"]]
    assert ids("") == (3, [3, 2, 1])   # новые первыми
    assert ids("bille") == (1, [1]) and ids("BILLÉ") == (1, [1]) and ids("перев") == (3, [3, 2, 1])
    assert ids("et:marcha3") == (2, [2, 1]) and ids("et:marcha3::u5") == (1, [1]) and ids("et:marcha") == (0, [])
    assert ids("tag:sustantivo nivel:a2 campo:14") == (1, [1]) and ids("es:pausa") == (1, [2]) and ids("es:nueva") == (3, [3, 2, 1])
    assert ids("es:hoy") == (2, [3, 1]) and ids("tarjeta:prod") == (0, []) and ids("", limit=1, offset=1) == (3, [2])
    assert ids('- AND : "x') == (0, [])   # знаки FTS5 в тексте ученика - не синтаксис
    assert ids("bil\x00le") == (1, [1]) and ids("\x01") == (3, [3, 2, 1])   # управляющие символы выбрасываются, не 500
    st, b, _ = pedir(srv, "GET", "/api/palabras?q=bille", cookie=sesion)
    f = b["filas"][0]
    assert {k: f[k] for k in ("es", "ru", "campo", "tags", "etiquetas", "estado", "due", "forma")} == {
        "es": "el billete", "ru": ["перевод"], "campo": 14, "tags": ["sustantivo", "nivel_a2"], "etiquetas": ["marcha3::u5"],
        "estado": ["nueva"], "due": None, "forma": False}
    for q in ("tag:nada", "campo:99", "campo:x", "nivel:c1", "es:raro", "tarjeta:x", "orden:x", "et:a::", "et:-"):
        assert pedir(srv, "GET", "/api/palabras?" + urlencode({"q": q}), cookie=sesion)[0] == 400, q
    for kw in ("limit=101", "limit=0", "offset=-1", "limit=x"):
        assert pedir(srv, "GET", "/api/palabras?" + kw, cookie=sesion)[0] == 400, kw


def test_palabra_ficha_y_edicion(srv, ctx):
    sesion = entrar(srv)
    pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "a"}, cookie=sesion)
    fsrs_antes = next(p for p in vocab_de(ctx.root)["palabras"] if p["id"] == 1)["fsrs"]
    st, f, _ = pedir(srv, "GET", "/api/palabra/1", cookie=sesion)
    assert st == 200 and f["palabra"]["es"] == "el billete" and len(f["repasos"]) == 1 and f["tarjetas"]["rec"]["reps"] == 1
    assert f["tarjetas"]["rec"]["hoy"] and not f["tarjetas"]["prod"]["abierta"] and f["estado"] == ["aprendiendo"]
    assert pedir(srv, "GET", "/api/palabra/77", cookie=sesion)[0] == 404
    cambios = {"ru": ["билет", "билёт", "проездной"], "ejemplos": ["Compré el {billete}."], "etiquetas": ["Marcha 3::U5", "viaje"],
               "nota": "на поезд", "suspendida": True, "campo": 14}
    st, f, _ = pedir(srv, "POST", "/api/palabra/1", cambios, cookie=sesion)
    p = f["palabra"]
    assert st == 200 and p["ru"] == ["билет", "проездной"] and p["etiquetas"] == ["marcha_3::u5", "viaje"]
    assert (p["nota"], p["suspendida"], p["campo"], p["fsrs"]) == ("на поезд", True, 14, fsrs_antes)   # расписание не тронуто
    st, f, _ = pedir(srv, "POST", "/api/palabra/1", {"nota": "", "es": "el billete de tren"}, cookie=sesion)
    assert st == 200 and "nota" not in f["palabra"] and f["palabra"]["es"] == "el billete de tren"
    st, b, _ = pedir(srv, "POST", "/api/palabra/1", {"es": "la casa"}, cookie=sesion)
    assert st == 409 and "la casa" in b["error"] and "2" in b["error"]
    for malo in ({"campo": "5"}, {"campo": True}, {"campo": 5.0}, {"campo": 0}, {"suspendida": 1}, {"ru": []}, {"ru": "x"},
                 {"ru": [5]}, {"es": "..."}, {"es": ""}, {"etiquetas": ["a b c::"]}, {"ejemplos": ["dos {a} {b}"]}, {"id": 5},
                 {"fsrs": None}, {"ru": ["x"] * 21}):
        assert pedir(srv, "POST", "/api/palabra/1", malo, cookie=sesion)[0] == 400, malo
    assert next(p for p in vocab_de(ctx.root)["palabras"] if p["id"] == 1)["fsrs"] == fsrs_antes
    st, e, _ = pedir(srv, "GET", "/api/etiquetas", cookie=sesion)
    assert st == 200 and e["etiquetas"] == [{"et": "marcha_3::u5", "n": 1}, {"et": "viaje", "n": 1}] and "verbo" in e["categorias"]


def test_edicion_forma(srv, ctx):
    sesion = entrar(srv)
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][2].update(
        forma={"inf": "tener", "tiempo": "indefinido", "persona": "ellos"}, ejemplos=["Ellos ___ suerte."], es="tuvieron"))
    assert pedir(srv, "POST", "/api/palabra/3", {"ejemplos": ["Sin hueco."]}, cookie=sesion)[0] == 400
    assert pedir(srv, "POST", "/api/palabra/3", {"ejemplos": []}, cookie=sesion)[0] == 400
    assert pedir(srv, "POST", "/api/palabra/3", {"ejemplos": ["Ayer ___ frío."]}, cookie=sesion)[0] == 200
    assert pedir(srv, "POST", "/api/palabra/3", {"ru": ["tener"]}, cookie=sesion)[0] == 400   # метка формы, не перевод


def test_modo_anki(srv, ctx, fake_anki):
    sesion = entrar(srv)
    nid = fake_anki.add_nota({"es": "el billete", "ru": "перевод"})
    store.write_cycle(ctx, lambda d: [d.state["perfil"].update(vocab_modo="anki", anki_perfil="Usuario 1"),
                                      d.vocab["palabras"][0].update(anki_id=nid)])
    st, b, _ = pedir(srv, "GET", "/api/cola", cookie=sesion)
    assert st == 409 and b["error"] == servidor.ANKI
    assert pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k"}, cookie=sesion)[0] == 409
    assert pedir(srv, "POST", "/api/deshacer", {"pid": 1}, cookie=sesion)[0] == 409
    assert pedir(srv, "GET", "/api/estado", cookie=sesion)[1]["modo"] == "anki"
    anki.send_pending(ctx)   # первая сверка: отпечаток отправленного
    fake_anki.calls.clear()
    assert anki.send_pending(ctx) == [] and not fake_anki.calls   # без правок и новых слов Anki не трогаем
    assert pedir(srv, "POST", "/api/palabra/1", {"ru": ["билет"]}, cookie=sesion)[0] == 200
    assert next(p for p in vocab_de(ctx.root)["palabras"] if p["id"] == 1)["anki_cambio"] is True
    anki.send_pending(ctx)   # правка из панели доходит до заметки и снимает пометку
    assert fake_anki.notas[nid]["fields"]["ru"] == "билет"
    assert "anki_cambio" not in next(p for p in vocab_de(ctx.root)["palabras"] if p["id"] == 1)


# --- запись: замок, частичная загрузка ----------------------------------------------------------------------------

def test_replica_toca_una_fila(srv, ctx, monkeypatch):
    sesion = entrar(srv)
    db = ctx.tdir / "vocab.db"
    def filas():
        with closing(sqlite3.connect(db)) as c:
            return dict(c.execute("SELECT id, datos FROM palabras")), c.execute("SELECT COUNT(*) FROM repasos").fetchone()[0]
    real, previos = vocabdb.escribir, []
    monkeypatch.setattr(vocabdb, "escribir", lambda path, v, previo: previos.append(previo) or real(path, v, previo))
    antes, n = filas()
    assert pedir(srv, "POST", "/api/responder", {"pid": 2, "tarjeta": "rec", "r": "ok", "clave": "k"}, cookie=sesion)[0] == 200
    despues, m = filas()
    assert [i for i in antes if antes[i] != despues[i]] == [2] and m == n + 1
    assert previos[0]["parcial"] and set(previos[0]["filas"]) == {2}
    assert not (ctx.root / "dashboard.html").read_text("utf-8").count("Карточки")   # без перерисовки на каждый ответ


def test_escribir_parcial_no_reescribe(ctx):
    sembrar(ctx, ["el uno", "el dos"])
    store.write_cycle(ctx, lambda d: [memoria.review(d, i, "ok", ctx) for i in (1, 2)])
    db = ctx.tdir / "vocab.db"
    v, prev = vocabdb.leer(db, [1])
    assert [p["id"] for p in v["palabras"]] == [1] and [r["palabra"] for r in v["repasos"]] == [1] and prev["parcial"]
    antes = db.read_bytes()
    with pytest.raises(ValueError):
        vocabdb.escribir(db, {**v, "repasos": []}, prev)   # короткий журнал в частичном режиме не стирает таблицу
    with pytest.raises(ValueError):
        vocabdb.escribir(db, {**v, "palabras": v["palabras"] + [{"id": 2, "es": "x"}]}, prev)   # чужой id не затирается
    assert db.read_bytes() == antes and len(vocab_de(ctx.root)["repasos"]) == 2


def test_parcial_tras_base_vieja_hace_ciclo_completo(ctx):   # vocab.json до переноса: первый цикл полный, потом частичные
    sembrar(ctx, ["el uno"])
    v = vocab_de(ctx.root)
    (ctx.tdir / "vocab.db").unlink()
    (ctx.tdir / "vocab.json").write_text(json.dumps(v), "utf-8")
    assert not store.parcial_posible(ctx)
    store.write_cycle(ctx, lambda d: memoria.review(d, 1, "ok", ctx), ids=[1], render=False)
    assert store.parcial_posible(ctx) and not (ctx.tdir / "vocab.json").exists() and len(vocab_de(ctx.root)["repasos"]) == 1


def test_replica_con_candado_ocupado_503(srv, ctx):
    sesion = entrar(srv)
    antes = (ctx.tdir / "vocab.db").read_bytes()
    with store.locked(ctx):
        t = time.monotonic()
        st, b, _ = pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k"}, cookie=sesion)
        assert time.monotonic() - t < 2
    assert st == 503 and b["error"] == store.BUSY and (ctx.tdir / "vocab.db").read_bytes() == antes
    assert pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k"}, cookie=sesion)[0] == 200


def test_fin_dibuja(srv, monkeypatch):
    sesion = entrar(srv)
    dibujos = []
    monkeypatch.setattr(render, "render_all", lambda ctx, d: dibujos.append(len(d.vocab["palabras"])))
    assert pedir(srv, "POST", "/api/fin", cookie=sesion)[0] == 200 and dibujos == [3]   # весь словарь, а не частичный
    srv.cerrar()
    assert dibujos == [3]   # после /api/fin без новых записей выход не рисует второй раз


def test_sin_registro_de_consultas(srv, ctx, capfd):   # адреса с токенами и запросами не пишутся ни в вывод, ни в log.txt
    sesion = entrar(srv)
    pedir(srv, "GET", "/?t=SECRETO-XYZ")
    pedir(srv, "GET", "/api/palabras?q=PALABRA-XYZ", cookie=sesion)
    pedir(srv, "GET", "/no/existe?q=OTRA-XYZ", cookie=sesion)
    with socket.create_connection(("127.0.0.1", srv.port), timeout=5) as k:   # кривой запрос: ответ http.server, без трассировки
        k.sendall(b"GET /?t=MALO-XYZ HTTP/1.1 x\r\nHost: 127.0.0.1\r\n\r\n")
        assert k.recv(200).endswith('{"error": "неверный запрос"}'.encode())   # строка запроса не разобрана: ответ без заголовков
    salida = capfd.readouterr()
    log = (ctx.tdir / "log.txt").read_text("utf-8") if (ctx.tdir / "log.txt").exists() else ""
    assert "XYZ" not in salida.out + salida.err + log


def test_error_interno_500(srv, monkeypatch, ctx):
    sesion = entrar(srv)
    monkeypatch.setattr(servidor.consulta, "etiquetas", lambda ctx: 1 / 0)
    st, b, _ = pedir(srv, "GET", "/api/etiquetas", cookie=sesion)
    assert st == 500 and b == {"error": servidor.INTERNO} and "ZeroDivisionError" in (ctx.tdir / "log.txt").read_text("utf-8")
    assert pedir(srv, "GET", "/api/estado", cookie=sesion)[0] == 200   # сервер жив


# --- жизнь процесса -----------------------------------------------------------------------------------------------

@pytest.fixture
def dibujos(monkeypatch):
    out = []
    monkeypatch.setattr(render, "render_all", lambda ctx, d: out.append(1))
    return out


def test_inactividad(srv, ctx, dibujos):
    cfg = ctx.cfg
    srv.reloj.t += cfg.SERVIDOR_INACTIVO_S - 1
    assert srv.revisar() is None
    sesion = entrar(srv)   # запрос с входом продлевает жизнь
    srv.reloj.t += cfg.SERVIDOR_INACTIVO_S - 1
    assert srv.revisar() is None
    pedir(srv, "GET", "/api/salud")   # без входа - не продлевает
    srv.reloj.t += 2
    assert pedir(srv, "GET", "/api/estado", cookie=sesion)[0] == 200 and srv.revisar() is None
    srv.reloj.t += cfg.SERVIDOR_INACTIVO_S
    # панель и файлы прогресса перерисовываются при выходе и без записей: tutor panel больше не рисует их сам
    assert srv.revisar() == "inactivo" and dibujos == [1] and not (ctx.tdir / servidor.ARCHIVO).exists()


def test_sin_pulso_y_dibujo_final(srv, ctx, dibujos):
    sesion = entrar(srv)
    pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k"}, cookie=sesion)
    assert srv.revisar() is None   # страница еще не приходила: только 30 минут простоя
    pedir(srv, "POST", "/api/pulso", {"pagina": "a"}, cookie=sesion)
    srv.reloj.t += ctx.cfg.SERVIDOR_SIN_PULSO_S - 1
    assert srv.revisar() is None
    srv.reloj.t += 1
    assert srv.revisar() == "sin_pulso" and dibujos == [1] and not (ctx.tdir / servidor.ARCHIVO).exists()
    assert srv.revisar() == "sin_pulso" and dibujos == [1]   # второй раз не рисует


def test_adios_con_gracia_y_recarga(srv, ctx, dibujos):
    sesion = entrar(srv)
    for p in ("a", "b"):
        pedir(srv, "POST", "/api/pulso", {"pagina": p}, cookie=sesion)
    pedir(srv, "POST", "/api/adios", cookie=sesion[0], **beacon(sesion[1], pagina="a"))
    assert srv.fin_en is None   # вторая вкладка открыта
    pedir(srv, "POST", "/api/adios", cookie=sesion[0], **beacon(sesion[1], pagina="b"))
    srv.reloj.t += ctx.cfg.SERVIDOR_GRACIA_S - 1
    pedir(srv, "POST", "/api/pulso", {"pagina": "c"}, cookie=sesion)   # перезагрузка: новая страница отменяет выключение
    srv.reloj.t += ctx.cfg.SERVIDOR_GRACIA_S
    assert srv.revisar() is None
    assert pedir(srv, "POST", "/api/adios", cookie=sesion[0], raw=b"no json", h=beacon(None)["h"])[0] == 403   # без ключа - ничего
    assert srv.fin_en is None
    pedir(srv, "POST", "/api/adios", cookie=sesion[0], **beacon(sesion[1]))   # без номера страницы: прощаются все
    assert srv.revisar() is None
    srv.reloj.t += ctx.cfg.SERVIDOR_GRACIA_S
    assert srv.revisar() == "adios" and not (ctx.tdir / servidor.ARCHIVO).exists()


def test_servidor_json(srv, ctx):
    f = ctx.tdir / servidor.ARCHIVO
    x = json.loads(f.read_text("utf-8"))
    assert set(x) == {"pid", "port", "nonce", "secret", "version"} and x["port"] == srv.port and x["pid"] == os.getpid()
    if sys.platform != "win32":
        assert stat.S_IMODE(f.stat().st_mode) == 0o600   # в файле секрет
    assert servidor.vivo(ctx)["nonce"] == srv.nonce
    servidor.quitar_archivo(ctx, "otro")   # чужой сервер не убирает файл этого
    assert f.exists()
    f.write_text(json.dumps({**x, "nonce": "otro"}), "utf-8")
    assert servidor.vivo(ctx) is None   # на порту другой сервер (или ничего): не наш


# --- tutor panel --------------------------------------------------------------------------------------------------

@pytest.fixture
def panel(ctx, cfg, monkeypatch):
    """tutor panel с сервером в потоке этого процесса вместо отвязанного процесса и без браузера."""
    ctx.cfg = dataclasses.replace(cfg, SERVIDOR_ARRANQUE_S=3.0)
    sembrar(ctx, ["el billete"])
    lanzados, urls, hilos = [], [], []

    def lanzar(c):
        lanzados.append(c.root)
        h = threading.Thread(target=servidor.servir, args=(c,), kwargs={"cada": 0.02}, daemon=True)
        h.start()
        hilos.append(h)
    monkeypatch.setattr(servidor, "lanzar", lanzar)
    monkeypatch.setattr(servidor, "navegador", lambda url: urls.append(url) or True)
    yield lanzados, urls
    x = servidor.leer_archivo(ctx)
    if x:
        servidor._post_secreto(x, "/api/apagar")
    for h in hilos:
        h.join(5)
    assert not any(h.is_alive() for h in hilos)


def test_panel_lanza_y_reutiliza(run, ctx, panel):
    lanzados, urls = panel
    code, out = run("panel")
    x = servidor.leer_archivo(ctx)
    assert code == 0 and lanzados == [ctx.root] and len(urls) == 1 and urls[0].startswith(f"http://127.0.0.1:{x['port']}/?t=")
    assert out == f"Панель открыта в браузере. Если окно не появилось, открой ссылку: {urls[0]}\n" and x["secret"] not in out
    code, out = run("panel", "--ir", "palabra:12")
    assert code == 0 and lanzados == [ctx.root] and urls[1].endswith("&ir=palabra%3A12") and urls[1] != urls[0]   # живой сервер
    assert run("panel", "--ir", "buscar:tag:comida es:debil")[0] == 0 and urls[2].endswith("&ir=buscar%3Atag%3Acomida%20es%3Adebil")
    c = http.client.HTTPConnection("127.0.0.1", x["port"], timeout=5)
    c.request("GET", urls[1].split(str(x["port"]), 1)[1])
    r = c.getresponse()   # ссылка из tutor panel открывает панель на нужном месте
    assert r.status == 303 and r.getheader("Set-Cookie") and r.getheader("Location").endswith("&ir=palabra%3A12")
    assert run("panel", "--ir", "otra")[0] == 10 and len(urls) == 3


def test_panel_cambia_servidor_de_otra_version(run, ctx, panel):
    lanzados, _ = panel
    run("panel")
    f = ctx.tdir / servidor.ARCHIVO
    viejo = json.loads(f.read_text("utf-8"))
    f.write_text(json.dumps({**viejo, "version": "0:viejo"}), "utf-8")
    assert run("panel")[0] == 0 and len(lanzados) == 2
    nuevo = servidor.leer_archivo(ctx)
    assert nuevo["nonce"] != viejo["nonce"] and nuevo["version"] == servidor.version(ctx)


def test_panel_sin_respuesta_abre_la_estatica(run, ctx, cfg, monkeypatch):
    ctx.cfg = dataclasses.replace(cfg, SERVIDOR_ARRANQUE_S=0.2)
    monkeypatch.setattr(servidor, "lanzar", lambda c: None)   # процесс запустился, но не ответил
    monkeypatch.setattr(render, "abrir", lambda p: True)
    code, out = run("panel")
    assert code == 0 and out.startswith("Карточки в панели не запустились: сервер панели не ответил вовремя. Открыта панель без")
    assert (ctx.root / "dashboard.html").exists() and out.count("\n") == 1


def test_panel_espera_otro_arranque(run, ctx, cfg, monkeypatch):
    ctx.cfg = dataclasses.replace(cfg, SERVIDOR_ARRANQUE_S=0.2)
    monkeypatch.setattr(render, "abrir", lambda p: True)
    fd = os.open(ctx.tdir / servidor.CANDADO, os.O_RDWR | os.O_CREAT)
    try:
        store.candado(fd)   # другой tutor panel поднимает сервер
        code, out = run("panel")
    finally:
        os.close(fd)
    assert code == 0 and "другой запуск панели еще не закончился" in out


def test_panel_datos_nuevos_no_crea_nada(run, ctx):   # отказ 12 до замка запуска и servidor.json
    (ctx.tdir / "state.json").write_text(json.dumps({"schema_version": "3.0", "perfil": {}}), "utf-8")
    assert run("panel")[0] == 12 and sorted(p.name for p in ctx.tdir.iterdir()) == ["state.json"]


def test_lanzar_desvinculado(ctx, monkeypatch):
    llamadas = []
    monkeypatch.setattr(servidor.subprocess, "Popen", lambda argv, **kw: llamadas.append((argv, kw)))
    LANZAR(ctx)
    monkeypatch.setattr(servidor.sys, "platform", "win32")
    LANZAR(ctx)
    (argv, kw), (_, kw_w) = llamadas
    assert argv == [sys.executable, str(servidor.TUTOR), "servidor"] and kw["env"]["TUTOR_DIR"] == str(ctx.root)
    assert all(kw[k] is servidor.subprocess.DEVNULL for k in ("stdin", "stdout", "stderr"))   # трубы Codex не наследуются
    assert kw["start_new_session"] and kw["close_fds"] and "creationflags" not in kw
    assert kw_w["creationflags"] == 0x8 | 0x200 and "start_new_session" not in kw_w and kw_w["stdout"] is servidor.subprocess.DEVNULL


def test_navegador(monkeypatch):
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    assert NAVEGADOR("http://127.0.0.1:1/") is True
    monkeypatch.setattr(webbrowser, "open", lambda url: (_ for _ in ()).throw(webbrowser.Error("нет")))
    assert NAVEGADOR("http://127.0.0.1:1/") is False


def test_servidor_oculto(run):
    code, out = run("nada")
    assert code == 10 and "servidor" not in out and "panel" in out
    assert "servidor" in cli._SUBCOMMANDS


# --- скорость -----------------------------------------------------------------------------------------------------

def test_10k_palabras_una_respuesta_rapida(ctx, capsys):
    d = store.blank()
    d.vocab["palabras"] = [{"id": i, "es": f"la cosa{i}", "ru": ["вещь"], "ejemplos": [], "fsrs": None, "fsrs_prod": None,
                            "prod_abierta": False, "primer_repaso": None, "tags": [], "etiquetas": [], "suspendida": False}
                           for i in range(1, 10001)]
    d.vocab["repasos"] = [{"t": "2026-12-10T10:00:00Z", "palabra": i % 10000 + 1, "r": "ok", "rating": "good"} for i in range(30000)]
    d.vocab["next_id"] = 10001
    store.commit(ctx, d)
    store.snapshot(ctx)
    s = servidor.Servidor(ctx, Reloj())
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        sesion = entrar(s)
        ts = []
        for i in range(10):
            t = time.perf_counter()
            assert pedir(s, "POST", "/api/responder", {"pid": 77 + i, "tarjeta": "rec", "r": "ok", "clave": f"k{i}"}, cookie=sesion)[0] == 200
            ts.append(time.perf_counter() - t)
        t = time.perf_counter()
        assert pedir(s, "GET", "/api/palabras?q=cosa77", cookie=sesion)[1]["total"] == 111
        q = time.perf_counter() - t
    finally:
        s.shutdown()
        s.server_close()
    with capsys.disabled():
        print(f"\n10k слов: ответ через HTTP {sorted(ts)[5] * 1000:.1f} мс (медиана), поиск {q * 1000:.1f} мс")
    assert sorted(ts)[5] < 0.1


def test_preparar_sube_base_vieja(ctx):   # первая команда после обновления плагина - «открой панель»
    sembrar(ctx, ["el uno"])
    with closing(sqlite3.connect(ctx.tdir / "vocab.db")) as c, c:
        c.execute("UPDATE meta SET v = '1' WHERE k = 'schema'")
    assert not store.parcial_posible(ctx)
    servidor.preparar(ctx)
    assert store.parcial_posible(ctx) and vocabdb.esquema(ctx.tdir / "vocab.db") == vocabdb.SCHEMA
    assert servidor.consulta.ficha(ctx, 1)["palabra"]["es"] == "el uno"


def test_preparar_alumno_nuevo_no_crea_nada(ctx):
    servidor.preparar(ctx)
    assert sorted(p.name for p in ctx.tdir.iterdir()) == []


def test_navegador_linux_sin_tuberias(monkeypatch):   # xdg-open через render.abrir: без наших труб, как у файла панели
    abiertos = []
    monkeypatch.setattr(servidor.sys, "platform", "linux")
    monkeypatch.setattr(render, "abrir", lambda u: abiertos.append(u) or True)
    assert NAVEGADOR("http://127.0.0.1:1/?t=x") is True and abiertos == ["http://127.0.0.1:1/?t=x"]


# --- ревью этапа 3 ------------------------------------------------------------------------------------------------

def test_cierre_primero_quita_el_archivo(srv, ctx, monkeypatch):   # tutor panel не получает ссылку на уходящий сервер
    visto = []
    def dibujar(c, d):
        visto.append(((ctx.tdir / servidor.ARCHIVO).exists(), pedir(srv, "GET", "/api/salud")[0],
                      pedir(srv, "POST", "/api/token", {"secreto": srv.secreto})[0], servidor.vivo(ctx)))
    monkeypatch.setattr(render, "render_all", dibujar)
    srv.cerrar()
    assert visto == [(False, 503, 503, None)]


def test_token_cancela_el_adios(srv, ctx):
    sesion = entrar(srv)
    pedir(srv, "POST", "/api/pulso", {"pagina": "a"}, cookie=sesion)
    pedir(srv, "POST", "/api/adios", cookie=sesion[0], **beacon(sesion[1], pagina="a"))
    assert srv.fin_en is not None
    srv.reloj.t += 5
    assert pedir(srv, "POST", "/api/token", {"secreto": srv.secreto})[0] == 200
    assert srv.fin_en is None and srv.ultimo == srv.reloj.t
    srv.reloj.t += ctx.cfg.SERVIDOR_GRACIA_S + 1
    assert srv.revisar() is None   # новая ссылка уже у ученика: сервер ее дождется


def test_pulso_tolera_pestana_en_segundo_plano(srv, ctx):   # фоновая вкладка и сон Mac: пульс задерживается на минуты
    sesion = entrar(srv)
    assert ctx.cfg.SERVIDOR_SIN_PULSO_S >= 600 and ctx.cfg.SERVIDOR_INACTIVO_S == 1800
    pedir(srv, "POST", "/api/pulso", {"pagina": "a"}, cookie=sesion)
    srv.reloj.t += 300
    assert srv.revisar() is None


def test_url_panel_relanza_si_el_servidor_se_va(ctx, cfg, monkeypatch):
    ctx.cfg = dataclasses.replace(cfg, SERVIDOR_ARRANQUE_S=0.5)
    sembrar(ctx, [])
    viejo = {"port": 1111, "nonce": "a", "secret": "s", "version": servidor.version(ctx)}
    nuevo = {**viejo, "port": 2222, "nonce": "b"}
    estado = {"actual": viejo, "lanzados": 0}
    def vivo(c, timeout=1.0):
        return estado["actual"]
    def post(x, ruta, timeout=2.0):
        if x is viejo:   # уходит: ответ 503 на токен, потом исчезает
            estado["actual"] = None
            raise servidor.Fallo("сервер панели не выдал ссылку")
        return {"t": "tok"}
    def lanzar(c):
        estado["lanzados"] += 1
        estado["actual"] = nuevo
    monkeypatch.setattr(servidor, "vivo", vivo)
    monkeypatch.setattr(servidor, "_post_secreto", post)
    monkeypatch.setattr(servidor, "lanzar", lanzar)
    assert servidor.url_panel(ctx) == "http://127.0.0.1:2222/?t=tok" and estado["lanzados"] == 1


@pytest.mark.parametrize("cambio", [{"ms": 4200.5}, {"ms": 10**12}, {"ms": True}, {"pid": 10**30}, {"pid": 0}, {"pid": -1}])
def test_numeros_fuera_de_rango_400(srv, cambio):
    sesion = entrar(srv)
    st, b, _ = pedir(srv, "POST", "/api/responder", {"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k", **cambio}, cookie=sesion)
    assert st == 400 and b["error"], cambio


def test_no_finitos_y_desplazamientos_400(srv):
    sesion = entrar(srv)
    for raw in (b'{"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k", "ms": NaN}',
                b'{"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k", "ms": Infinity}',
                b'{"pid": 1, "tarjeta": "rec", "r": "ok", "clave": "k", "ms": 1e999}'):
        assert pedir(srv, "POST", "/api/responder", raw=raw, cookie=sesion)[0] == 400, raw
    for kw in ("offset=10000000", "offset=99999999999999999999999", "limit=99999999999999999999999"):
        assert pedir(srv, "GET", "/api/palabras?" + kw, cookie=sesion)[0] == 400, kw
    assert pedir(srv, "GET", "/api/palabras?offset=1000000", cookie=sesion)[0] == 200
    for n in (10**7, -1, 1.5):
        assert pedir(srv, "POST", "/api/comprobar", {"pid": 1, "tarjeta": "rec", "resp": "x", "n": n}, cookie=sesion)[0] == 400
    assert pedir(srv, "POST", "/api/deshacer", {"pid": 10**30}, cookie=sesion)[0] == 400


def test_veredicto_cirilica_y_pares():
    v = textin.veredicto
    assert v("мои", ["мой"]) == "casi" and v("мой", ["мой"]) == "exacto" and v("ёлка", ["елка"]) == "exacto"
    assert v("пень", ["пёнь"]) == "exacto" and v("ии", ["ий"]) == "casi"   # й - отдельная буква, не и с ударением
    assert v("pinguino", ["pingüino"]) == "tilde" and v("cancion", ["canción"]) == "tilde" and v("ano", ["año"]) == "tilde"
    assert v("el/la estudiante", ["el estudiante", "la estudiante"]) == "exacto"
    assert v("el/la estudiante", ["el/la estudiante"]) == "exacto" and v("la estudiante", ["el/la estudiante"]) == "exacto"
    assert v("el/la libro", ["el libro"]) == "articulo" and v("el/la mesa", ["el billete"]) == "no"


def test_entrada_repetida_no_rompe_primera_vkladka(srv):
    galleta, llave = entrar(srv)
    st, b, _ = pedir(srv, "POST", "/api/token", {"secreto": srv.secreto})
    st, _, r = pedir(srv, "GET", "/?t=" + b["t"], cookie=galleta)
    assert st == 303 and r.getheader("Location") == "/#k=" + llave
    assert pedir(srv, "GET", "/api/estado", cookie=(galleta, llave))[0] == 200
