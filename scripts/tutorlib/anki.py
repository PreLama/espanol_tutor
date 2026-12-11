"""Клиент AnkiConnect (legacy v6) и подготовка колоды (дизайн 5.6)."""
import html
import http.client
import json
import subprocess
import urllib.error
import urllib.request
from typing import Any, Callable

from tutorlib import store

URL = "http://127.0.0.1:8765/"
MODEL = "Espanol tutor"
FIELDS = ("es", "ru", "ejemplo", "fuente")
Transport = Callable[[dict, float], dict]
KINDS = ("timeout", "permiso", "clave", "accion", "perfil", "sin_addon")  # порядок дает коды A1-A6
LINEAS = {
    "timeout": "Anki не ответил: закрой в нем открытые окна",
    "permiso": "AnkiConnect не дал доступа: разреши его в окне Anki",
    "clave": "в настройках AnkiConnect оставь apiKey пустым",
    "accion": "Anki не принял запрос",
    "perfil": "в Anki открыт другой профиль: переключи его на {perfil} или скажи сменить профиль в настройках",
    "sin_addon": "в Anki нет дополнения AnkiConnect: поставь его (код дополнения 2055492159) и перезапусти Anki",
}


class AnkiError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(kind)
        self.kind = kind
        self.detail = detail


def linea(e: AnkiError, cerrado: str) -> str:
    if e.kind == "cerrado":
        return cerrado
    return LINEAS[e.kind].format(perfil=e.detail) + f" (код A{KINDS.index(e.kind) + 1})"


def http_transport(payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        raise AnkiError("permiso" if e.code == 403 else "accion") from None
    except urllib.error.URLError as e:
        raise AnkiError("timeout" if isinstance(e.reason, TimeoutError) else "cerrado") from None
    except TimeoutError:
        raise AnkiError("timeout") from None
    except (OSError, http.client.HTTPException):
        raise AnkiError("cerrado") from None
    try:
        data = json.loads(body)
    except ValueError:
        raise AnkiError("accion") from None
    if not isinstance(data, dict) or "result" not in data or "error" not in data:
        raise AnkiError("accion")
    return data


def anki_corriendo() -> bool:
    try:
        return subprocess.run(["pgrep", "-x", "Anki"], capture_output=True, timeout=1).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Anki:
    def __init__(self, transport: Transport):
        self.transport = transport

    def call(self, action: str, timeout: float, **params) -> Any:
        import tutorlib.anki as mod  # шов anki_corriendo подменяется в тестах
        try:
            data = self.transport({"action": action, "version": 6, "params": params}, timeout)
        except AnkiError as e:
            if e.kind == "cerrado" and mod.anki_corriendo():
                raise AnkiError("sin_addon") from None
            raise
        err = data.get("error")
        if err:
            raise AnkiError("clave" if "api key" in str(err).lower() else "accion", str(err))
        return data.get("result")


def check_acceso(ctx, timeout) -> None:
    r = ctx.anki.call("requestPermission", timeout) or {}
    if r.get("permission") != "granted":
        raise AnkiError("permiso")
    if r.get("requireApikey"):
        raise AnkiError("clave")


def check_perfil(ctx, d, timeout) -> str:
    name = ctx.anki.call("getActiveProfile", timeout)
    if name is None:
        raise AnkiError("cerrado")  # Anki открыт без профиля: для ученика это то же, что закрыт
    want = d.state["perfil"].get("anki_perfil")
    if want and want != name:
        raise AnkiError("perfil", want)
    return name


def ensure_ready(ctx, d) -> None:
    t = ctx.cfg.ANKI_TIMEOUT_S
    check_acceso(ctx, t)
    name = check_perfil(ctx, d, t)
    if d.state["perfil"].get("anki_perfil") is None:
        store.write_cycle(ctx, lambda x: x.state["perfil"].update(anki_perfil=name))
    mazo = d.state["perfil"].get("anki_mazo") or "Espanol"
    if mazo not in ctx.anki.call("deckNames", t):
        ctx.anki.call("createDeck", t, deck=mazo)
    if MODEL not in ctx.anki.call("modelNames", t):
        ctx.anki.call("createModel", t, modelName=MODEL, inOrderFields=list(FIELDS), cardTemplates=[
            {"Name": "es-ru", "Front": "{{es}}", "Back": "{{FrontSide}}<hr id=answer>{{ru}}<br>{{ejemplo}}"}])
    elif not set(FIELDS) <= set(ctx.anki.call("modelFieldNames", t, modelName=MODEL)):
        raise AnkiError("accion", "campos")


def campos(p: dict) -> dict[str, str]:
    e = html.escape
    return {"es": e(p["es"]), "ru": e(", ".join(p["ru"])),
            "ejemplo": e(p["ejemplos"][0]) if p.get("ejemplos") else "", "fuente": e(p.get("fuente") or "")}


def termino(campo: str, valor: str) -> str:
    esc = "".join("\\" + c if c in '\\"*_:' else c for c in valor)
    return f'"{campo}:{esc}"'


def query_es(es: str) -> str:
    return termino("note", MODEL) + " " + termino("es", html.escape(es))


def buscar_nota(ctx, es: str) -> int | None:
    t = ctx.cfg.ANKI_TIMEOUT_S
    ids = ctx.anki.call("findNotes", t, query=query_es(es)) or []
    if not ids:
        return None
    infos = ctx.anki.call("notesInfo", t, notes=ids) or []
    hits = [i["noteId"] for i in infos if i and html.unescape(i["fields"]["es"]["value"]) == es]
    return min(hits) if hits else None
