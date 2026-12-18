"""Локальный сервер панели (план карточек, этап 3): повтор и словарь в браузере, только 127.0.0.1.

Модель угроз. (1) Чужие сайты в браузере ученика: DNS rebinding, CSRF, чтение ответов. (2) Другой сервер на 127.0.0.1
(другой порт): браузер шлет ему cookie этого хоста со всех портов, и он может повторить их сырым клиентом без Origin
и Sec-Fetch-Site. (3) Чужие процессы того же пользователя читают .tutor и dashboard.html сами - от них защиты нет.

Защита.
- Host только 127.0.0.1:<порт> или localhost:<порт>, до любого пути (DNS rebinding).
- Вход: tutor panel берет одноразовый токен (POST /api/token с секретом из .tutor/servidor.json, 0600), долгий
  секрет в адрес не попадает. /?t=<токен> меняется на cookie сессии (HttpOnly, SameSite=Strict) и 303 на
  /#k=<ключ страницы>. Ключ - второй секрет сессии: фрагмент не уходит ни на один сервер, токен одноразовый,
  поэтому тот, у кого есть только cookie (угроза 2), ключа не получит. Страница держит его в sessionStorage.
- /api - cookie и X-Tutor: <ключ> на каждом запросе, и GET тоже (hmac.compare_digest). /api/adios (sendBeacon не
  ставит заголовков) - ключ в теле, и только назначает выключение.
- Не GET: JSON, тело до 64 КБ, Origin (если есть) - сам сервер, Sec-Fetch-Site (если есть) - same-origin. CORS нет.
- Страница / и /static - по одной cookie: повтор cookie (угроза 2) читает панель, те же данные, что в dashboard.html.
- CSP без inline (CSS и JS - постоянные адреса /static/...), файлы по пути не раздаются, строки запросов не пишутся.

Жизнь: tutor panel запускает сервер отвязанным процессом или берет живой; сервер выключается через 30 минут без
запросов, через 10 минут без пульса страницы (вкладка закрыта без прощания) или вскоре после прощания последней
страницы. Выход: сначала отказ /api/salud и /api/token и удаление servidor.json (tutor panel не получит ссылку на
уходящий сервер), потом перерисовка панели.
"""
from __future__ import annotations

import dataclasses
import hmac
import http.client
import json
import os
import re
import secrets
import signal
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import timedelta
from contextlib import closing, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from tutorlib import cli, consulta, curriculum, dias, lexico, memoria, perfil, render, store, textin, vocab
from tutorlib.codigos import BAD_CALL, INTERNAL, REFUSED, TutorError, log_failure

API = 3   # растет, когда меняется API: tutor panel заменяет сервер прежней версии
TUTOR = Path(__file__).resolve().parents[1] / "tutor.py"
ARCHIVO = "servidor.json"
CANDADO = "servidor.lock"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SEGURIDAD = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
             "X-Frame-Options": "DENY", "Cross-Origin-Opener-Policy": "same-origin",
             "Cross-Origin-Resource-Policy": "same-origin", "Cache-Control": "no-store"}
PAGINAS_MAX = 64   # вкладок, которые сервер помнит; больше - забываются самые старые
SESIONES_MAX = 32
CLAVE = re.compile(r"[A-Za-z0-9_-]{1,64}")
PALABRA = re.compile(r"/api/palabra/([1-9][0-9]{0,8})")
IR = re.compile(r"repaso|palabras|palabra:[1-9][0-9]{0,8}|buscar:.+", re.S)
PROPUESTA = {"exacto": "ok", "tilde": "pista"}   # остальные вердикты - fallo; повысить можно только точный ответ, до «Легко»
TIPO = {"rec": "ES-RU", "prod": "RU-ES", "gen": "РОД"}

ANKI = "в режиме Anki слова повторяются в Anki: открой Anki"
SIN_COOKIE = "Панель открывается через репетитора: скажи ему «открой панель»"
ENLACE_VIEJO = "Ссылка на панель устарела или уже открыта: скажи репетитору «открой панель»"
INTERNO = "внутренняя ошибка репетитора: подробности в .tutor/log.txt"

# скрипт сервера: ключ страницы, пульс, прощание, обрыв связи; за ним panel.js - вкладки «Карточки» и «Словарь»
PANEL_JS = render.JS + """
const PAGINA = crypto.randomUUID();
const ancla = new URLSearchParams(location.hash.slice(1));
if (ancla.has("k")) {   // ключ страницы приходит один раз во фрагменте после входа: на серверы фрагмент не уходит
  sessionStorage.setItem("tutor-k", ancla.get("k"));
  ancla.delete("k");
  const resto = ancla.toString();
  history.replaceState(null, "", location.pathname + (resto ? "#" + resto : ""));
}
const LLAVE = sessionStorage.getItem("tutor-k") || "";
const sinGuardar = [];   // ответы, не дошедшие до сервера: в памяти, ученик видит, что они не сохранены
let caido = false;
function aviso() {
  let p = document.getElementById("servidor-aviso");
  if (!p) {
    p = document.createElement("p");
    p.id = "servidor-aviso";
    p.className = "net";
    p.setAttribute("role", "status");
    document.querySelector("header").append(p);
  }
  p.textContent = "Панель потеряла связь с репетитором" +
    (sinGuardar.length ? ", не сохранено ответов: " + sinGuardar.length : "") + ". Скажи репетитору «открой панель».";
}
// запрос к API: JSON-ответ; сервер не отвечает или не знает сессию (403) - строка ученику и исключение
async function api(ruta, cuerpo) {
  const op = {credentials: "same-origin", headers: {"X-Tutor": LLAVE}};
  if (cuerpo !== undefined) {
    op.method = "POST";
    op.body = JSON.stringify(cuerpo);
    op.headers["Content-Type"] = "application/json";
  }
  let r;
  try { r = await fetch(ruta, op); } catch (e) { caido = true; aviso(); throw e; }
  if (r.status === 403) { caido = true; aviso(); throw new Error("sesion"); }
  const x = await r.json();
  if (!r.ok) { const e = new Error(x.error || String(r.status)); e.status = r.status; e.linea = x.error; throw e; }
  return x;
}
// запись ответа: 503 (замок занят) - повтор; обрыв связи - очередь в памяти и строка «не сохранено»
async function guardar(ruta, cuerpo) {
  for (let i = 0; i < 5; i++) {
    try { return await api(ruta, cuerpo); } catch (e) {
      if (e.status === 503) { await new Promise((ok) => setTimeout(ok, 1000)); continue; }
      if (e.status) throw e;   // отказ по данным: строку показывает вызывающий
      break;
    }
  }
  sinGuardar.push({ruta, cuerpo});
  aviso();
  return null;
}
function pulso() { if (!caido) api("/api/pulso", {pagina: PAGINA}).catch(() => {}); }
pulso();
setInterval(pulso, 60000);   // фоновая вкладка и сон Mac задерживают таймер: порог сервера 10 минут, плюс пульс при возврате
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") pulso(); });
addEventListener("focus", pulso);
addEventListener("pageshow", (e) => { if (e.persisted) pulso(); });
addEventListener("pagehide", () => navigator.sendBeacon("/api/adios", JSON.stringify({pagina: PAGINA, k: LLAVE})));
window.tutor = {api, guardar, sinGuardar};
api("/api/estado").then((e) => {
  if (!e.hoy || document.getElementById("r-cabecera")) return;   // панель уже пишет счет сама, с повторами проваленных
  const p = document.createElement("p");
  p.className = "cap stat";
  p.id = "r-cabecera";
  p.setAttribute("role", "status");
  p.textContent = "Карточки: " + (e.terminado ? "на сегодня все" : "на сегодня " + e.hoy.en_cola);
  document.querySelector("header").append(p);
}).catch(() => {});
""" + (Path(__file__).with_name("panel.js")).read_text(encoding="utf-8")
ESTATICOS = {"/static/panel.js": ("text/javascript; charset=utf-8", PANEL_JS.encode()),
             "/static/panel.css": ("text/css; charset=utf-8", render.CSS.encode())}


class Fallo(Exception):
    """Сервер панели не запустился или не ответил; line - причина для ученика."""

    def __init__(self, line: str):
        super().__init__(line)
        self.line = line


class Rechazo(Exception):
    def __init__(self, code: int, line: str):
        super().__init__(line)
        self.code, self.line = code, line


def version(ctx) -> str:
    return f"{API}:{ctx.plugin}"


def _archivo(ctx) -> Path:
    return ctx.tdir / ARCHIVO


# --- сервер -------------------------------------------------------------------------------------------------------

class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False   # Windows: с SO_REUSEADDR второй процесс молча занял бы тот же порт

    def __init__(self, ctx, reloj=time.monotonic):
        self.ctx = dataclasses.replace(ctx, cmd="servidor")
        # запись из панели ждет замок недолго: страница повторит после 503
        self.ctx_w = dataclasses.replace(self.ctx, cfg=dataclasses.replace(ctx.cfg, LOCK_WAIT_S=ctx.cfg.SERVIDOR_LOCK_WAIT_S))
        self.reloj = reloj
        self.nonce, self.secreto = secrets.token_hex(16), secrets.token_urlsafe(32)
        self.lock, self.escritura = threading.Lock(), threading.Lock()
        self.sesiones: dict[str, str] = {}   # cookie сессии -> ключ страницы
        self.tokens: dict[str, float] = {}
        self.paginas: dict[str, float] = {}
        self.ultimo = reloj()
        self.fin_en: float | None = None
        # панель и файлы прогресса перерисовываются при выходе, даже без записей: tutor panel больше не рисует их сам
        self.sucio, self.cerrado = True, False
        super().__init__(("127.0.0.1", 0), Manejador)
        self.port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.cookie = f"tutor_{self.port}"

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)   # HTTPServer спросил бы DNS об имени (getfqdn): на Mac это секунды
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def info(self) -> dict:
        return {"pid": os.getpid(), "port": self.port, "nonce": self.nonce, "secret": self.secreto,
                "version": version(self.ctx)}

    # учет страниц и решение о выходе: чистая функция от состояния и часов, тесты подставляют reloj
    def tocar(self) -> None:
        with self.lock:
            self.ultimo = self.reloj()

    def pulso(self, pagina: str) -> None:
        with self.lock:
            self.paginas.pop(pagina, None)
            self.paginas[pagina] = self.reloj()
            while len(self.paginas) > PAGINAS_MAX:
                self.paginas.pop(next(iter(self.paginas)))
            self.fin_en = None   # перезагрузка: новая страница отменяет выключение после прощания

    def despertar(self) -> None:
        with self.lock:
            ahora = self.reloj()
            self.paginas = {p: ahora for p in self.paginas}

    def adios(self, pagina: str | None) -> None:
        with self.lock:
            self.paginas.pop(pagina, None) if pagina else self.paginas.clear()
            if not self.paginas:
                self.fin_en = self.reloj() + self.ctx.cfg.SERVIDOR_GRACIA_S

    def motivo(self, ahora: float) -> str | None:
        cfg = self.ctx.cfg
        with self.lock:
            if self.fin_en is not None and ahora >= self.fin_en:
                return "adios"
            if ahora - self.ultimo >= cfg.SERVIDOR_INACTIVO_S:
                return "inactivo"
            if self.paginas and all(ahora - t >= cfg.SERVIDOR_SIN_PULSO_S for t in self.paginas.values()):
                return "sin_pulso"
        return None

    def revisar(self) -> str | None:
        m = self.motivo(self.reloj())
        if m:
            self.cerrar()
        return m

    def cerrar(self) -> None:
        with self.lock:
            if self.cerrado:
                return
            self.cerrado = True   # с этого момента /api/salud и /api/token отвечают 503
        quitar_archivo(self.ctx, self.nonce)   # до перерисовки: tutor panel не получит ссылку на уходящий сервер
        if self.sucio:
            with suppress(Exception):   # замок занят: тот, кто его держит, перерисует панель сам
                self.render()
        threading.Thread(target=self.shutdown, daemon=True).start()   # shutdown ждет цикл serve_forever

    def render(self) -> None:
        with store.locked(self.ctx_w):
            render.render_all(self.ctx, store.load(self.ctx))
        self.sucio = False

    # токены и сессии
    def token(self) -> str:
        t = secrets.token_urlsafe(24)
        with self.lock:
            ahora = self.reloj()
            self.tokens = {k: v for k, v in self.tokens.items() if v > ahora}
            self.tokens[t] = ahora + self.ctx.cfg.SERVIDOR_TOKEN_S
        return t

    def canjear(self, t: str, cookie: str | None = None) -> tuple[str, str] | None:
        """Токен - в (cookie сессии, ключ страницы); второй раз и после срока - None.
        Браузер с живой сессией получает ее же: новая пара затерла бы cookie и убила бы ключ уже открытой вкладки."""
        with self.lock:
            ahora = self.reloj()
            k = next((k for k in self.tokens if hmac.compare_digest(k.encode(), t.encode())), None)
            if k is None or self.tokens.pop(k) <= ahora:
                return None
            if cookie:
                for s, llave in self.sesiones.items():
                    if hmac.compare_digest(s.encode(), cookie.encode()):
                        return s, llave
            s, llave = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.sesiones[s] = llave
            while len(self.sesiones) > SESIONES_MAX:
                self.sesiones.pop(next(iter(self.sesiones)))
            return s, llave

    def llave(self, s: str | None) -> str | None:
        """Ключ страницы сессии по cookie; чужая или старая cookie - None."""
        if not s:
            return None
        with self.lock:
            return next((v for k, v in self.sesiones.items() if hmac.compare_digest(k.encode(), s.encode())), None)

    def secreto_valido(self, s: object) -> bool:
        return isinstance(s, str) and hmac.compare_digest(s.encode(), self.secreto.encode())


def _escribir_archivo(ctx, info: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=ctx.tdir, prefix=".tmp-")   # mkstemp - права 0600: в файле секрет
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(info, f)
        store._replace(tmp, _archivo(ctx))
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise


def leer_archivo(ctx) -> dict | None:
    try:
        x = json.loads(_archivo(ctx).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(x, dict) and type(x.get("port")) is int and 0 < x["port"] < 65536 and all(
        isinstance(x.get(k), str) for k in ("nonce", "secret", "version"))
    return x if ok else None


def quitar_archivo(ctx, nonce: str) -> None:
    """Только свой файл: другой сервер этой папки мог уже записать свой."""
    x = leer_archivo(ctx)
    if x and hmac.compare_digest(x["nonce"].encode(), nonce.encode()):
        with suppress(OSError):
            _archivo(ctx).unlink()


# --- запросы ------------------------------------------------------------------------------------------------------

ENTERO_MAX = 10**6   # смещения и номера примеров; больше - не от страницы (и SQLite не переполняется)


def _int(x: object, name: str, lo: int = 0, hi: int = 2**31 - 1) -> int:
    if type(x) is not int or not lo <= x <= hi:
        raise Rechazo(400, f"{name}: нужно целое число от {lo} до {hi}")
    return x


def _no_numero(c: str):
    raise ValueError(c)   # NaN и Infinity json принимает по умолчанию


def _uno_de(x: object, name: str, opciones) -> str:
    if not isinstance(x, str) or x not in opciones:
        raise Rechazo(400, f"{name}: допустимо {', '.join(opciones)}")
    return x


class Manejador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"   # без keep-alive: одна пара запрос-ответ на соединение
    timeout = 15   # зависший клиент не держит поток вечно
    server_version = "tutor"
    sys_version = ""
    server: Servidor

    def log_message(self, *_a):   # адреса с токенами и запросами не пишутся никуда
        pass

    def send_error(self, code, message=None, explain=None):   # ответ http.server на кривой запрос - без HTML и с заголовками защиты
        with suppress(Exception):
            self._enviar(code, "application/json; charset=utf-8",
                         json.dumps({"error": "неверный запрос"}, ensure_ascii=False).encode())

    def do_GET(self):
        self._atender("GET")

    def do_POST(self):
        self._atender("POST")

    def _enviar(self, code: int, tipo: str, cuerpo: bytes, extra: dict | None = None) -> None:
        self.send_response(code)
        for k, v in {**SEGURIDAD, "Content-Type": tipo, "Content-Length": str(len(cuerpo)), **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)

    def _json(self, code: int, x) -> None:
        self._enviar(code, "application/json; charset=utf-8", json.dumps(x, ensure_ascii=False).encode())

    def _texto(self, code: int, s: str) -> None:
        self._enviar(code, "text/plain; charset=utf-8", s.encode())

    def _cookie(self) -> str | None:
        from http.cookies import CookieError, SimpleCookie
        c = SimpleCookie()
        try:
            for h in self.headers.get_all("Cookie") or []:
                c.load(h)
        except CookieError:
            return None
        m = c.get(self.server.cookie)
        return m.value if m else None

    def _host(self) -> str:
        h = self.headers.get_all("Host") or []
        if len(h) != 1 or h[0] not in self.server.hosts:
            raise Rechazo(403, "неверный адрес сервера")
        return h[0]

    def _origen(self, host: str, sitio_obligatorio: bool = False) -> None:
        o = self.headers.get_all("Origin") or []
        if len(o) > 1 or (o and o[0] != f"http://{host}"):
            raise Rechazo(403, "запрос с чужой страницы")
        s = self.headers.get_all("Sec-Fetch-Site") or []
        if len(s) > 1 or (s and s[0] != "same-origin") or (sitio_obligatorio and not s):
            raise Rechazo(403, "запрос с чужой страницы")

    def _cuerpo(self, json_obligatorio: bool = True):
        if self.headers.get("Transfer-Encoding"):
            raise Rechazo(411, "нужна длина тела")
        n = self.headers.get_all("Content-Length") or []
        if len(n) != 1 or not n[0].isdigit():
            raise Rechazo(411, "нужна длина тела")
        if int(n[0]) > self.server.ctx.cfg.SERVIDOR_CUERPO_MAX:
            raise Rechazo(413, "запрос слишком большой")
        raw = self.rfile.read(int(n[0]))
        if not json_obligatorio:
            return raw
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise Rechazo(415, "нужен JSON")
        try:
            x = json.loads(raw.decode("utf-8"), parse_constant=_no_numero)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise Rechazo(400, "тело запроса - не JSON") from None
        if not isinstance(x, dict):
            raise Rechazo(400, "тело запроса - не объект JSON")
        return x

    def _atender(self, metodo: str) -> None:
        srv = self.server
        try:
            host = self._host()   # до любого пути, и до /api/salud
            url = urlsplit(self.path)
            ruta, q = url.path, parse_qs(url.query, keep_blank_values=True)
            if ruta in ("/api/salud", "/api/token") and srv.cerrado:   # уходящий сервер не выдает ни nonce, ни ссылок
                raise Rechazo(503, "сервер панели выключается")
            if metodo == "GET" and ruta == "/api/salud":
                return self._json(200, {"nonce": srv.nonce, "version": version(srv.ctx)})
            if metodo == "POST" and ruta in ("/api/token", "/api/apagar"):
                self._origen(host)
                if self.headers.get("X-Tutor") != "1":
                    raise Rechazo(403, "нет заголовка X-Tutor")
                b = self._cuerpo()
                if not srv.secreto_valido(b.get("secreto")):
                    raise Rechazo(403, "неверный секрет")
                srv.tocar()
                with srv.lock:   # новая ссылка отменяет выключение после прощания, apagar - выключает
                    srv.fin_en = None if ruta == "/api/token" else srv.reloj()
                return self._json(200, {"t": srv.token()} if ruta == "/api/token" else {"ok": True})
            if metodo == "GET" and ruta == "/" and "t" in q:
                return self._canje(q)
            llave = srv.llave(self._cookie())
            if llave is None:
                if metodo == "GET" and not ruta.startswith("/api/"):
                    return self._texto(403, SIN_COOKIE)
                raise Rechazo(403, "нет входа: открой панель через репетитора")
            if metodo == "POST" and ruta == "/api/adios":   # sendBeacon не ставит заголовков: ключ в теле, same-origin
                self._origen(host, sitio_obligatorio=True)
                raw = self._cuerpo(json_obligatorio=False)
                try:
                    b = json.loads(raw.decode("utf-8"), parse_constant=_no_numero)
                    pagina, k = b.get("pagina"), b.get("k")
                except (ValueError, UnicodeDecodeError, AttributeError, RecursionError):
                    pagina = k = None
                if not isinstance(k, str) or not hmac.compare_digest(k.encode(), llave.encode()):
                    raise Rechazo(403, "нет ключа страницы")
                srv.adios(pagina if isinstance(pagina, str) else None)
                return self._json(200, {"ok": True})
            if ruta.startswith("/api/"):
                k = self.headers.get_all("X-Tutor") or []
                if len(k) != 1 or not hmac.compare_digest(k[0].encode(), llave.encode()):
                    raise Rechazo(403, "нет ключа страницы: открой панель через репетитора")
            srv.tocar()
            if metodo == "POST":
                self._origen(host)
                cuerpo = self._cuerpo()
            if metodo == "GET" and ruta == "/":
                return self._pagina()
            if metodo == "GET" and ruta in ESTATICOS:
                tipo, data = ESTATICOS[ruta]
                return self._enviar(200, tipo, data)
            m = PALABRA.fullmatch(ruta)
            if m and metodo == "GET":
                return self._json(*api_palabra(srv, int(m[1])))
            if m and metodo == "POST":
                return self._json(*api_editar(srv, int(m[1]), cuerpo))
            fn = (GET if metodo == "GET" else POST).get(ruta)
            if fn is None:
                raise Rechazo(404, "нет такого адреса")
            return self._json(*(fn(srv, q) if metodo == "GET" else fn(srv, cuerpo)))
        except Rechazo as e:
            self._json(e.code, {"error": e.line})
        except TutorError as e:
            code = 503 if e.line == store.BUSY else 400 if e.code == BAD_CALL else 409
            self._json(code, {"error": e.line})
        except Exception as e:   # сбой одного запроса не роняет сервер
            log_failure(srv.ctx.root, "servidor", INTERNAL, e)
            with suppress(Exception):
                self._json(500, {"error": INTERNO})

    def _canje(self, q: dict) -> None:
        r = self.server.canjear(q["t"][-1], self._cookie())
        if r is None and self.server.llave(self._cookie()) is None:
            return self._texto(403, ENLACE_VIEJO)
        # ключ страницы - только при обмене токена: повтор старой ссылки с cookie ключа не выдает
        frag = [f"k={r[1]}"] if r else []
        ir = (q.get("ir") or [""])[-1]
        if IR.fullmatch(ir) and len(ir) <= 200:
            frag.append("ir=" + quote(ir, safe=""))
        extra = {"Location": "/" + ("#" + "&".join(frag) if frag else "")}
        if r:
            extra["Set-Cookie"] = f"{self.server.cookie}={r[0]}; HttpOnly; SameSite=Strict; Path=/"
        self._enviar(303, "text/plain; charset=utf-8", b"", extra)

    def _pagina(self) -> None:
        ctx = self.server.ctx
        html = render.dashboard_html(ctx, store.load(ctx), curriculum.load(ctx.curriculum_path), servido=True)
        self._enviar(200, "text/html; charset=utf-8", html.encode())


# --- API ----------------------------------------------------------------------------------------------------------

def _escribir(srv: Servidor, mutate, ids: list[int] | None):
    """Запись из панели: тот же замок, что у CLI, частичная загрузка слова, без перерисовки панели на каждый ответ."""
    with srv.escritura:
        res, _ = store.write_cycle(srv.ctx_w, mutate, ids=ids, render=False)
        srv.sucio = True
    return res


def _sin_anki(d) -> None:
    if store.is_anki(d.state["perfil"]):
        raise Rechazo(409, ANKI)


def _respuesta(perfil: dict, t: str) -> bool:
    """Ввод ответа: auto - на RU-ES (и у форм), кнопки - на узнавании."""
    modo = perfil.get("respuesta") or "auto"
    if t == "gen":
        return False   # род - выбор из el и la, без ввода
    return modo == "escribir" or (modo == "auto" and t == "prod")


def _dia(ctx, iso: str | None) -> str | None:
    return dias.local_day(dias.parse_iso(iso), ctx.tz, ctx.cfg.DAY_START_H).isoformat() if iso else None


def tarjeta_vista(p: dict, t: str, n: int, perfil: dict, nueva: bool) -> dict:
    c = vocab._tarjeta(p, t, n)
    return {"pid": p["id"], "tarjeta": t, "tipo": "ФОРМА" if p.get("forma") else TIPO[t], "nueva": nueva,
            "frente": c["pregunta"], "reverso": c["respuesta"], "ejemplo": c["ejemplo"], "n": n,
            "escribir": _respuesta(perfil, t), "respuestas": vocab.respuestas(p, t, n),
            # в примере с пропуском артикль уже стоит перед ___, иначе панель пишет его перед полем ввода
            "articulo": textin.articulo(p["es"]) if t == "prod" and "___" not in c["ejemplo"] else None,
            "forma": vocab.etiqueta(p["forma"]) if p.get("forma") else None, "nota": p.get("nota"),
            "traduccion": ", ".join(p["ru"]) if t == "gen" else None}


def api_estado(srv: Servidor, _q) -> tuple[int, dict]:
    ctx = srv.ctx
    d = store.load(ctx)
    perfil = d.state["perfil"]
    out = {"modo": "anki" if store.is_anki(perfil) else "builtin", "respuesta": perfil.get("respuesta") or "auto",
           "minutos_dia": perfil.get("minutos_dia") or store.PERFIL["minutos_dia"], "palabras": len(d.vocab["palabras"]),
           "hoy": None, "terminado": None}
    if out["modo"] == "builtin":
        c = memoria.cola(d, ctx)
        hechas, nuevas, _ = memoria._hoy(d, ctx)
        out["hoy"] = {"en_cola": len(c), "repaso": sum(not e["nueva"] for e in c), "nuevas": sum(e["nueva"] for e in c),
                      "hechas": sum(map(len, hechas.values())), "nuevas_hechas": nuevas["pal"] + nuevas["prod"],
                      "nuevas_max": ctx.cfg.NUEVAS_MAX}
        out["terminado"] = not c
        out["nuevas_pendientes"] = memoria.nuevas_pendientes(d)
    return 200, out


def api_cola(srv: Servidor, _q) -> tuple[int, dict]:
    ctx = srv.ctx
    d = store.load(ctx)
    _sin_anki(d)
    vistos = Counter(r["palabra"] for r in d.vocab["repasos"])   # пример по очереди: слово не запоминается одной фразой
    perfil = d.state["perfil"]
    cards = [tarjeta_vista(e["p"], e["tarjeta"], vistos[e["p"]["id"]], perfil, e["nueva"]) for e in memoria.cola(d, ctx)]
    por_id = {p["id"]: p for p in d.vocab["palabras"]}
    repetir = [tarjeta_vista(por_id[pid], t, vistos[pid], perfil, False) for pid, t in fallidas_hoy(d, ctx)
               if pid in por_id and t in memoria.tarjetas(por_id[pid])]
    return 200, {"tarjetas": cards, "repetir": repetir,
                 "repaso": sum(not c["nueva"] for c in cards), "nuevas": sum(c["nueva"] for c in cards)}


def fallidas_hoy(d, ctx) -> list[tuple[int, str]]:
    """Карточки, проваленные сегодня и еще не отвеченные верно: сессия возвращает их в конце до успеха, и после
    перезагрузки страницы тоже (в очереди дня их уже нет: оценка дня записана)."""
    hoy, ult = dias.today(ctx), {}
    corte = (hoy - timedelta(days=2)).isoformat()
    por_id = {p["id"]: p for p in d.vocab["palabras"]}
    for r in memoria.vivas(d.vocab["repasos"]):
        if r["t"][:10] >= corte and r.get("r") in memoria.RATING and (p := por_id.get(r["palabra"])) \
                and dias.local_day(dias.parse_iso(r["t"]), ctx.tz, ctx.cfg.DAY_START_H) == hoy:
            k = (p["id"], memoria.de_fila(r, p))
            ult.pop(k, None)
            ult[k] = r["r"]
    return [k for k, r in ult.items() if r == "fallo"]


def api_responder(srv: Servidor, b: dict) -> tuple[int, dict]:
    ctx = srv.ctx
    pid = _int(b.get("pid"), "pid", 1)
    t = _uno_de(b.get("tarjeta"), "tarjeta", tuple(memoria.CAMPO))
    r = _uno_de(b.get("r"), "r", tuple(memoria.RATING))
    clave = b.get("clave")
    if not isinstance(clave, str) or not CLAVE.fullmatch(clave):
        raise Rechazo(400, "clave: нужна строка из букв, цифр, - и _ до 64 символов")
    ms = b.get("ms")
    if ms is not None:
        ms = _int(ms, "ms", 0, 10**9)
    resp = b.get("resp")
    if resp not in (None, ""):
        try:
            resp = textin.field(resp, "resp", ctx.cfg.FIELD_MAX)
        except textin.Invalid as e:
            raise Rechazo(400, e.msg) from None
    else:
        resp = None

    def mutate(d):
        _sin_anki(d)
        f = memoria.review(d, pid, r, ctx, tarjeta=t, src="panel", ms=ms, resp=resp, clave=clave)
        c = memoria.estado(memoria._palabra(d, pid), f["tarjeta"]) or {}
        due = dias.parse_iso(c["due"]) if c.get("due") else None
        return {"tarjeta": f["tarjeta"], "rating": f["rating"], "practica": bool(f.get("practica")),
                "abrio_prod": bool(f.get("abrio")), "due": _dia(ctx, c.get("due")),
                "intervalo_dias": round((due - dias.parse_iso(f["t"])).total_seconds() / 86400, 1) if due else None}
    return 200, _escribir(srv, mutate, [pid])


def api_comprobar(srv: Servidor, b: dict) -> tuple[int, dict]:
    pid = _int(b.get("pid"), "pid", 1)
    t = _uno_de(b.get("tarjeta"), "tarjeta", tuple(memoria.CAMPO))
    resp = b.get("resp")
    if not isinstance(resp, str) or len(resp) > srv.ctx.cfg.FIELD_MAX:
        raise Rechazo(400, f"resp: нужен текст до {srv.ctx.cfg.FIELD_MAX} символов")
    d = _leer_palabra(srv, pid)
    p = d.vocab["palabras"][0]
    n = b["n"] if "n" in b else len(d.vocab["repasos"])   # n из карточки: после оценки строк больше, пример был другой
    esperadas = vocab.respuestas(p, t, _int(n, "n", 0, ENTERO_MAX))
    v = textin.veredicto(resp, esperadas)
    if t == "prod" and (a := textin.articulo(p["es"])) and resp.strip():   # артикль дан на карточке: слово без него верно
        v = min(v, textin.veredicto(f"{a} {resp}", esperadas), key=textin.VEREDICTOS.index)
    return 200, {"veredicto": v, "propuesta": PROPUESTA.get(v, "fallo"), "respuestas": esperadas}


def _leer_palabra(srv: Servidor, pid: int):
    ctx = srv.ctx
    if store.parcial_posible(ctx):
        d = store.load(ctx, [pid])
    else:
        d = store.load(ctx)
        d.vocab["palabras"] = [p for p in d.vocab["palabras"] if p["id"] == pid]
        d.vocab["repasos"] = [r for r in d.vocab["repasos"] if r["palabra"] == pid]
    if not d.vocab["palabras"]:
        raise Rechazo(404, f"слова с номером {pid} нет в словаре")
    return d


def api_deshacer(srv: Servidor, b: dict) -> tuple[int, dict]:
    pid = _int(b.get("pid"), "pid", 1)
    clave = b.get("clave")   # с clave - отмена повтора проваленной карточки, без него - оценки дня
    if clave is not None and not (isinstance(clave, str) and CLAVE.fullmatch(clave)):
        raise Rechazo(400, "clave: нужна строка из букв, цифр, - и _ до 64 символов")

    def mutate(d):
        _sin_anki(d)
        f = memoria.deshacer(d, pid, srv.ctx) if clave is None else memoria.deshacer_practica(d, pid, clave, srv.ctx)
        return {"tarjeta": f["tarjeta"], "r": f["r"], "t": f["t"]}
    return 200, _escribir(srv, mutate, [pid])


def api_palabras(srv: Servidor, q: dict) -> tuple[int, dict]:
    ctx = srv.ctx
    try:
        offset = int((q.get("offset") or ["0"])[-1])
        limite = int((q.get("limit") or ["50"])[-1])
    except ValueError:
        raise Rechazo(400, "offset и limit - целые числа") from None
    if not 0 < limite <= consulta.LIMITE or not 0 <= offset <= ENTERO_MAX:
        raise Rechazo(400, f"limit от 1 до {consulta.LIMITE}, offset от 0 до {ENTERO_MAX}")
    try:
        return 200, consulta.buscar(ctx, (q.get("q") or [""])[-1], offset, limite,
                                    hoy=lambda: {e["p"]["id"] for e in memoria.cola(store.load(ctx), ctx)})
    except textin.Invalid as e:
        raise Rechazo(400, e.msg) from None


def api_palabra(srv: Servidor, pid: int) -> tuple[int, dict]:
    if not store.parcial_posible(srv.ctx):
        raise Rechazo(404, f"слова с номером {pid} нет в словаре")
    f = consulta.ficha(srv.ctx, pid)
    if f is None:
        raise Rechazo(404, f"слова с номером {pid} нет в словаре")
    return 200, f


EDITABLES = ("es", "ru", "ejemplos", "etiquetas", "nota", "suspendida", "campo")
LISTA_MAX = 20
ETIQUETAS_MAX = 30


def _lista(x: object, name: str, cada, vacia: bool, maximo: int = LISTA_MAX) -> list:
    if not isinstance(x, list) or len(x) > maximo or (not x and not vacia):
        raise textin.Invalid(f"{name}: нужен список" + ("" if vacia else " хотя бы из одного элемента") + f", не длиннее {maximo}")
    return [cada(v) for v in x]


def edicion(b: dict, cfg) -> dict:
    """Правка слова из панели теми же проверками, что у CLI; ошибка - textin.Invalid."""
    if extra := [k for k in b if k not in EDITABLES]:
        raise textin.Invalid(f"неизвестное поле: {extra[0]}; можно {', '.join(EDITABLES)}")
    out = {}
    if "es" in b:
        out["es"] = textin.field(b["es"], "es", cfg.FIELD_MAX)
        textin.dup_key(out["es"])   # в слове нет букв - отказ
    if "ru" in b:
        ru = _lista(b["ru"], "ru", lambda v: textin.field(v, "ru", cfg.FIELD_MAX), vacia=False)
        out["ru"] = list({textin.ru_key(r): r for r in reversed(ru)}.values())[::-1]   # из дублей, различных только «йо», остается первый

    def ejemplo(v):
        s = textin.field(v, "ejemplos", cfg.FIELD_MAX)
        if ("{" in s or "}" in s) and not textin.con_forma(s):
            raise textin.Invalid("ejemplos: форма в {} - одна на пример и без ___")
        return s
    if "ejemplos" in b:
        out["ejemplos"] = list(dict.fromkeys(_lista(b["ejemplos"], "ejemplos", ejemplo, vacia=True)))
    if "etiquetas" in b:
        out["etiquetas"] = list(dict.fromkeys(_lista(b["etiquetas"], "etiquetas", lexico.etiqueta, vacia=True, maximo=ETIQUETAS_MAX)))
    if "nota" in b:
        if b["nota"] not in (None, ""):
            textin.field(b["nota"], "nota", cfg.FIELD_MAX, multiline=True)
        out["nota"] = b["nota"]
    if "suspendida" in b:
        if type(b["suspendida"]) is not bool:
            raise textin.Invalid("suspendida: true или false")
        out["suspendida"] = b["suspendida"]
    if "campo" in b:
        if not lexico.es_campo(b["campo"]):
            raise textin.Invalid(f"campo: номер темы 1-{len(lexico.CAMPOS)}, список - tutor vocab campos")
        out["campo"] = b["campo"]
    return out


ANKI_CAMPOS = ("es", "ru", "ejemplos", "campo")   # что уходит в заметку Anki или в выбор подколоды


def api_editar(srv: Servidor, pid: int, b: dict) -> tuple[int, dict]:
    ctx = srv.ctx
    try:
        cambios = edicion(b, ctx.cfg)
    except textin.Invalid as e:
        raise Rechazo(400, e.msg) from None

    def mutate(d):
        p = next((x for x in d.vocab["palabras"] if x["id"] == pid), None)
        if p is None:
            raise Rechazo(404, f"слова с номером {pid} нет в словаре")
        if p.get("forma") and "ru" in cambios:
            raise Rechazo(400, "ru: у формы глагола вместо перевода - метка формы, она не правится")
        if p.get("forma") and "ejemplos" in cambios and (not cambios["ejemplos"] or any(
                e.count("___") != 1 for e in cambios["ejemplos"])):
            raise Rechazo(400, "ejemplos: у формы глагола нужна хотя бы одна фраза, в каждой один ___ на месте формы")
        if "es" in cambios and not p.get("forma"):
            otras = [x for x in vocab.find(d.vocab, cambios["es"]) if x is not p]
            if otras:
                raise Rechazo(409, f"слово «{otras[0]['es']}» уже есть в словаре (номер {otras[0]['id']}): "
                                   "два слова с одним написанием не нужны")
        for k, v in cambios.items():
            if k == "nota":
                vocab.poner_nota(p, v, ctx.cfg)
            elif k == "suspendida":
                vocab.suspender(p, v)
            else:
                p[k] = v
        if store.is_anki(d.state["perfil"]) and p.get("anki_id") and any(k in cambios for k in ANKI_CAMPOS):
            p["anki_cambio"] = True   # anki.send_pending догонит заметку при следующем вызове
    # написание сверяется со всем словарем (дубли), остальное - частичная загрузка одного слова
    _escribir(srv, mutate, None if "es" in cambios else [pid])
    return api_palabra(srv, pid)


def api_etiquetas(srv: Servidor, _q) -> tuple[int, dict]:
    return 200, consulta.etiquetas(srv.ctx)


AJUSTES = ("respuesta", "minutos_dia")


def api_ajustes(srv: Servidor, b: dict) -> tuple[int, dict]:
    """Настройки повтора из панели: проверки perfil set, запись только state.json, без перерисовки."""
    if not b or (extra := [k for k in b if k not in AJUSTES]):
        raise Rechazo(400, f"можно поля {', '.join(AJUSTES)}" + (f", а не {extra[0]}" if b else ""))
    vals = {}
    for k, v in b.items():
        if type(v) is int:
            v = str(v)
        if not isinstance(v, str):
            raise Rechazo(400, f"{k}: нужна строка или целое число")
        try:
            vals[k] = perfil.FIELDS[k](textin.field(v, k, srv.ctx.cfg.FIELD_MAX))
        except textin.Invalid as e:
            raise Rechazo(400, e.msg if e.msg.startswith(k) else f"{k}: {e.msg}") from None
    _escribir(srv, lambda d: d.state["perfil"].update(vals), [])   # без слов: база не трогается
    return api_estado(srv, None)


def api_fin(srv: Servidor, _b) -> tuple[int, dict]:
    srv.render()
    return 200, {"ok": True}


def api_pulso(srv: Servidor, b: dict) -> tuple[int, dict]:
    pagina = b.get("pagina")
    if not isinstance(pagina, str) or not CLAVE.fullmatch(pagina):
        raise Rechazo(400, "pagina: нужна строка до 64 символов")
    srv.pulso(pagina)
    return 200, {"ok": True}


GET = {"/api/estado": api_estado, "/api/cola": api_cola, "/api/palabras": api_palabras, "/api/etiquetas": api_etiquetas}
POST = {"/api/responder": api_responder, "/api/comprobar": api_comprobar, "/api/deshacer": api_deshacer,
        "/api/fin": api_fin, "/api/pulso": api_pulso, "/api/ajustes": api_ajustes}


# --- процесс сервера ----------------------------------------------------------------------------------------------

def vivo(ctx, timeout: float = 1.0) -> dict | None:
    """servidor.json этой папки, если по его порту отвечает этот же сервер (nonce); http.client - без прокси из окружения."""
    x = leer_archivo(ctx)
    if not x:
        return None
    try:
        with closing(http.client.HTTPConnection("127.0.0.1", x["port"], timeout=timeout)) as c:
            c.request("GET", "/api/salud", headers={"Host": f"127.0.0.1:{x['port']}"})
            r = c.getresponse()
            data = json.loads(r.read()) if r.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    if isinstance(data, dict) and isinstance(data.get("nonce"), str) and hmac.compare_digest(
            data["nonce"].encode(), x["nonce"].encode()):
        return x
    return None


def _post_secreto(x: dict, ruta: str, timeout: float = 2.0) -> dict:
    with closing(http.client.HTTPConnection("127.0.0.1", x["port"], timeout=timeout)) as c:
        c.request("POST", ruta, body=json.dumps({"secreto": x["secret"]}),
                  headers={"Host": f"127.0.0.1:{x['port']}", "X-Tutor": "1", "Content-Type": "application/json"})
        r = c.getresponse()
        data = json.loads(r.read())
    if r.status != 200 or not isinstance(data, dict):
        raise Fallo("сервер панели не выдал ссылку")
    return data


def lanzar(ctx) -> None:
    """Отвязанный процесс: не наследует трубы вызывающего (Codex ждет конца вывода tutor) и переживает его выход."""
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                "close_fds": True, "cwd": ctx.root, "env": {**os.environ, "TUTOR_DIR": str(ctx.root)}}
    if sys.platform == "win32":
        # getattr: константы есть только в Windows, ветку проверяют и на Mac
        kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, str(TUTOR), "servidor"], **kw)


def _esperar(cond, plazo: float, paso: float = 0.05):
    fin = time.monotonic() + plazo
    while True:
        x = cond()
        if x or time.monotonic() >= fin:
            return x
        time.sleep(paso)


def url_panel(ctx, destino: str | None = None) -> str:
    """Адрес панели с одноразовым токеном: живой сервер этой папки или новый. Не вышло - Fallo с причиной."""
    cfg = ctx.cfg
    fd = os.open(ctx.tdir / CANDADO, os.O_RDWR | os.O_CREAT, 0o600)
    try:   # замок запуска: два tutor panel подряд не поднимут два сервера
        if not _esperar(lambda: _tomar(fd), cfg.SERVIDOR_ARRANQUE_S * 2):
            raise Fallo("другой запуск панели еще не закончился")
        t = None
        for _ in range(2):   # сервер мог уйти между проверкой и ссылкой (выход по простою): тогда новый
            x = vivo(ctx)
            if x and x["version"] != version(ctx):   # сервер прежней версии плагина: его страница и API устарели
                with suppress(Fallo, OSError, ValueError, http.client.HTTPException):
                    _post_secreto(x, "/api/apagar")
                _esperar(lambda: not vivo(ctx, 0.3), 3.0)
                x = None
            if not x:
                try:
                    lanzar(ctx)
                except OSError as e:
                    log_failure(ctx.root, "panel", REFUSED, e)
                    raise Fallo("не удалось запустить сервер панели") from None
                x = _esperar(lambda: vivo(ctx, 0.5), cfg.SERVIDOR_ARRANQUE_S)
                if not x:
                    raise Fallo("сервер панели не ответил вовремя")
            try:
                t = _post_secreto(x, "/api/token").get("t")
            except (Fallo, OSError, ValueError, http.client.HTTPException):
                t = None
            if isinstance(t, str):
                break
            _esperar(lambda: not vivo(ctx, 0.3), 3.0)
        if not isinstance(t, str):
            raise Fallo("сервер панели не выдал ссылку")
    finally:
        os.close(fd)
    # destino - в запросе: сервер кладет его во фрагмент рядом с ключом страницы (свой фрагмент 303 заменил бы наш)
    return f"http://127.0.0.1:{x['port']}/?t={t}" + (f"&ir={quote(destino, safe='')}" if destino else "")


def _tomar(fd: int) -> bool:
    try:
        store.candado(fd)
        return True
    except (BlockingIOError, PermissionError):
        return False


def navegador(url: str) -> bool:
    if sys.platform.startswith("linux"):   # webbrowser там запускает xdg-open с нашими трубами: Codex ждал бы закрытия браузера
        return render.abrir(url)
    import webbrowser
    try:
        return bool(webbrowser.open(url))
    except Exception:   # webbrowser.Error и сбой запуска программы: адрес все равно печатается
        return False


def preparar(ctx) -> None:
    """Поиск, карточка слова и частичная запись читают базу текущей схемы: vocab.json или база старой схемы
    (первая команда после обновления плагина - «открой панель») переносятся одним полным циклом до первого запроса."""
    store.load(ctx)
    if ((ctx.tdir / "vocab.db").exists() or (ctx.tdir / "vocab.json").exists()) and not store.parcial_posible(ctx):
        store.write_cycle(ctx, lambda _d: None, render=False)


def servir(ctx, reloj=time.monotonic, cada: float = 1.0) -> int:
    """Сервер на переднем плане (tutor servidor): пишет servidor.json, работает до выхода по правилам жизни."""
    if vivo(ctx):
        return 0   # у папки уже есть сервер
    preparar(ctx)
    srv = Servidor(ctx, reloj)
    try:
        _escribir_archivo(ctx, srv.info())

        def vigilar():
            antes = reloj()
            while not srv.cerrado:
                time.sleep(cada)
                ahora = reloj()
                if ahora - antes > 30 * cada + 30:   # сон машины (на Windows часы идут и во сне): страницам время дойти с пульсом
                    srv.tocar()
                    srv.despertar()
                else:
                    srv.revisar()
                antes = ahora
        threading.Thread(target=vigilar, daemon=True).start()
        if threading.current_thread() is threading.main_thread():   # kill и выход из системы: панель перерисована, файл убран
            signal.signal(signal.SIGTERM, lambda *_: srv.cerrar())
        srv.serve_forever(poll_interval=0.5)
    finally:
        srv.server_close()
        quitar_archivo(ctx, srv.nonce)
    return 0


def cmd_servidor(ctx, _args, _stdin):
    try:
        return servir(ctx)
    except OSError as e:   # порт не открылся или папка недоступна: причина - в log.txt, tutor panel покажет запасную панель
        log_failure(ctx.root, "servidor", REFUSED, e)
        return REFUSED


def validar_ir(destino: str | None) -> str | None:
    if destino is None:
        return None
    if not IR.fullmatch(destino) or len(destino) > 200:
        raise TutorError(BAD_CALL, "--ir: repaso, palabras, palabra:<номер> или buscar:<запрос>")
    return destino


cli.register("servidor", lambda sub: sub.add_parser("servidor").set_defaults(_func=cmd_servidor))
