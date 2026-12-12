"""Клиент AnkiConnect (legacy v6) и подготовка колоды (дизайн 5.6)."""
import hashlib
import html
import http.client
import json
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from tutorlib import cli, lexico, store, textin
from tutorlib.errors import BAD_CALL, REFUSED, TutorError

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


OTRA_COLECCION = ("в Anki нет ни одного твоего слова: похоже, открыта другая коллекция или колода удалена. "
                  "Слова в репетиторе целы; чтобы отправить их в открытую коллекцию заново, скажи «отправь слова в Anki заново»")


def linea(e: AnkiError, cerrado: str) -> str:
    if e.kind == "cerrado":
        return cerrado
    return LINEAS[e.kind].format(perfil=e.detail) + f" (код A{KINDS.index(e.kind) + 1})"


def http_transport(payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        fin = time.monotonic() + timeout  # таймаут сокета - на каждое чтение, а нужен предел на весь ответ
        with opener.open(req, timeout=timeout) as r:
            trozos = []
            while trozo := r.read1(65536):
                trozos.append(trozo)
                if time.monotonic() > fin:
                    raise TimeoutError
            body = b"".join(trozos)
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
        return subprocess.run(["pgrep", "-ix", "Anki"], capture_output=True, timeout=1).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Anki:
    def __init__(self, transport: Transport):
        self.transport = transport

    def call(self, action: str, timeout: float, **params) -> Any:
        try:
            data = self.transport({"action": action, "version": 6, "params": params}, timeout)
        except AnkiError as e:
            if e.kind == "cerrado" and anki_corriendo():  # имя модуля: тесты подменяют шов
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
    mazo = _mazo(d)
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
            "ejemplo": e(textin.completar(p["ejemplos"][0], p["es"])) if p.get("ejemplos") else "", "fuente": e(p.get("fuente") or "")}


def termino(campo: str, valor: str) -> str:
    esc = "".join("\\" + c if c in '\\"*_:' else c for c in valor)
    return f'"{campo}:{esc}"'


def query_es(es: str) -> str:
    return termino("note", MODEL) + " " + termino("es", html.escape(es))


def buscar_nota(ctx, es: str, mazo: str) -> int | None:
    t = ctx.cfg.ANKI_TIMEOUT_S
    # сначала своя колода: одноименная заметка из чужой не привяжется; вся коллекция - для слов, отправленных до смены колоды
    ids = (ctx.anki.call("findNotes", t, query=query_es(es) + " " + termino("deck", mazo))
           or ctx.anki.call("findNotes", t, query=query_es(es)) or [])
    if not ids:
        return None
    infos = ctx.anki.call("notesInfo", t, notes=ids) or []
    hits = [i["noteId"] for i in infos if i and html.unescape(i["fields"]["es"]["value"]) == es]
    return min(hits) if hits else None


def pendientes(vocab) -> list[dict]:
    return sorted((p for p in vocab["palabras"] if not p.get("anki_id") and not p.get("anki_borrada")),
                  key=lambda p: -p.get("id", 0))


def linea_pendientes(d) -> str | None:
    if d.state["perfil"].get("vocab_modo") == "anki" and pendientes(d.vocab):
        return "есть слова для Anki: открой Anki и скажи «повторим слова»"
    return None


def _anki(d) -> bool:
    return d.state["perfil"].get("vocab_modo") == "anki"


def _mazo(d) -> str:
    return d.state["perfil"].get("anki_mazo") or "Espanol"


def _guardar_id(ctx, pid: int, nid: int | None, borrada: bool = False) -> None:
    def mutate(x):
        for p in x.vocab["palabras"]:
            if p["id"] == pid:
                p["anki_id"], p["anki_borrada"] = nid, borrada
    store.write_cycle(ctx, mutate)


def _tags_base(d) -> list[str]:
    unidad = d.state["perfil"].get("unidad")
    return ["tutor"] + ([f"unidad_{str(unidad).replace(' ', '_')}"] if unidad else [])


def _tags(p: dict) -> list[str]:
    return [t for t in p.get("tags") or [] if t in lexico.CERRADAS]


def _enviar(ctx, d) -> tuple[int, int]:
    """Отправлено и оставлено: Anki назвал слово дублем, а поиск его заметку не нашел."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    base = _tags_base(d)
    n = sin_nota = 0
    mazos = None
    for p in pendientes(d.vocab):
        destino = lexico.mazo(_mazo(d), p)
        if mazos is None:
            mazos = set(ctx.anki.call("deckNames", t))
        if destino not in mazos:   # подколода появляется, только когда в нее приходит слово
            ctx.anki.call("createDeck", t, deck=destino)
            mazos.add(destino)
        try:
            nid = ctx.anki.call("addNote", t, note={"deckName": destino, "modelName": MODEL,
                                                    "fields": campos(p), "tags": base + _tags(p)})
        except AnkiError as e:
            if "duplicate" not in e.detail:
                raise
            nid = buscar_nota(ctx, p["es"], _mazo(d))
            if nid is None:
                sin_nota += 1
                continue
        _guardar_id(ctx, p["id"], nid)  # каждый id сразу на диск: обрыв не теряет отправленное
        n += 1
    return n, sin_nota


def _sincronizar(ctx, d) -> int:
    """Подколода и теги уже отправленных слов - по теме и тегам репетитора; забывания (lapses) - в словарь."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    words = [p for p in d.vocab["palabras"] if p.get("anki_id")]
    if not words:
        return 0
    notas = ctx.anki.call("notesInfo", t, notes=[p["anki_id"] for p in words]) or []
    cards = [c for n in notas if n for c in n.get("cards") or []]
    info = {c["cardId"]: c for c in (ctx.anki.call("cardsInfo", t, cards=cards) or []) if c}
    mover, poner, quitar, lapsos, huellas = {}, {}, {}, {}, {}
    for p, n in zip(words, notas):
        if not n:
            continue   # заметку удалили в Anki: это решает repasar
        mis = [info[c] for c in n.get("cards") or [] if c in info]
        lapsos[p["id"]] = max((c.get("lapses") or 0 for c in mis), default=0)
        # слово изменилось у репетитора (новый перевод, пример) - поля заметки догоняют; правку ученика в Anki
        # при неизменном слове не трогаем: сравниваем с отпечатком того, что отправили в прошлый раз
        quiere_c = campos(p)
        huella = hashlib.sha256(json.dumps(quiere_c, sort_keys=True).encode()).hexdigest()[:16]
        if p.get("anki_huella") != huella:
            if any((n.get("fields", {}).get(k) or {}).get("value") != v for k, v in quiere_c.items()):
                ctx.anki.call("updateNoteFields", t, note={"id": n["noteId"], "fields": quiere_c})
            huellas[p["id"]] = huella
        destino = lexico.mazo(_mazo(d), p)
        for c in mis:
            # только из своей колоды и ее подколод: колоду, куда ученик сам унес карточку, не трогаем
            if c.get("deckName") != destino and (c.get("deckName") == _mazo(d) or c.get("deckName", "").startswith(_mazo(d) + "::")):
                mover.setdefault(destino, []).append(c["cardId"])
        tiene, quiere = set(n.get("tags") or []), set(_tags(p))
        if quiere - tiene:
            poner.setdefault(" ".join(sorted(quiere - tiene)), []).append(n["noteId"])
        viejos = {x for x in tiene if x in lexico.CERRADAS} - quiere
        if viejos:
            quitar.setdefault(" ".join(sorted(viejos)), []).append(n["noteId"])
    for destino, ids in mover.items():
        ctx.anki.call("changeDeck", t, cards=ids, deck=destino)
    for tags, ids in poner.items():
        ctx.anki.call("addTags", t, notes=ids, tags=tags)
    for tags, ids in quitar.items():
        ctx.anki.call("removeTags", t, notes=ids, tags=tags)

    def mutate(x):
        for p in x.vocab["palabras"]:
            if p["id"] in lapsos:
                p["anki_lapsos"] = lapsos[p["id"]]
            if p["id"] in huellas:
                p["anki_huella"] = huellas[p["id"]]
    if huellas or any(p.get("anki_lapsos") != lapsos.get(p["id"], p.get("anki_lapsos")) for p in words):
        store.write_cycle(ctx, mutate)
    return len({c for ids in mover.values() for c in ids})


def _cuenta(n: int, sin_nota: int) -> list[str]:
    return ([f"в Anki отправлено слов: {n}"] if n else []) + (
        [f"Anki счел дублями и не принял слов: {sin_nota}; найди и убери дубли в Anki"] if sin_nota else [])


def _log(ctx, e) -> None:
    cli.log_failure(ctx.root, "anki", 0, e)


def send_pending(ctx, siempre: bool = False) -> list[str]:
    """Новые слова - в Anki, затем подколоды, теги и забывания. Без новых слов - только по просьбе (siempre)."""
    d = store.load(ctx)
    if not _anki(d) or not (siempre or pendientes(d.vocab)):
        return []
    try:
        ensure_ready(ctx, d)
        n, sin_nota = _enviar(ctx, store.load(ctx))
        movidas = _sincronizar(ctx, store.load(ctx))
    except AnkiError as e:
        _log(ctx, e)
        return [linea(e, "слова отправятся в Anki позже" if pendientes(d.vocab) else "Anki закрыта: данные из нее обновятся позже")]
    except Exception as e:  # занятый замок или нестандартный ответ: урок уже записан, код остается 0
        _log(ctx, e)
        return ["слова отправятся в Anki позже"]
    return _cuenta(n, sin_nota) + ([f"в Anki разложено по темам карточек: {movidas}"] if movidas else [])


def _olvidar_notas(x) -> None:
    for p in x.vocab["palabras"]:
        p["anki_id"], p["anki_borrada"] = None, False


def repasar(ctx, reenviar: bool = False) -> str:
    d = store.load(ctx)
    if not _anki(d):
        # код 10: строка адресована модели, она исправит вызов сама
        raise TutorError(BAD_CALL, "словарь ведется в чате: вместо anki repasar вызови tutor vocab due")
    if reenviar:  # по прямой просьбе ученика: все слова уходят заново, уцелевшие заметки привязываются как дубли
        store.write_cycle(ctx, _olvidar_notas)
        d = store.load(ctx)
    t = ctx.cfg.ANKI_TIMEOUT_S
    try:
        ensure_ready(ctx, d)
        n, sin_nota = _enviar(ctx, store.load(ctx))
        d = store.load(ctx)
        words = [p for p in d.vocab["palabras"] if p.get("anki_id")]
        infos = ctx.anki.call("notesInfo", t, notes=[p["anki_id"] for p in words]) if words else []
        fixes = {}
        for p, info in zip(words, infos):
            if not info:
                nid = buscar_nota(ctx, p["es"], _mazo(d))
                fixes[p["id"]] = (nid, nid is None)
        if len(words) > 1 and len(fixes) == len(words) and all(b for _, b in fixes.values()):
            return OTRA_COLECCION  # пропало все сразу: это другая коллекция, а не удаление слов учеником

        def mutate(x):
            for p in x.vocab["palabras"]:
                if p["id"] in fixes:
                    p["anki_id"], p["anki_borrada"] = fixes[p["id"]]
        if fixes:
            store.write_cycle(ctx, mutate)
        _sincronizar(ctx, store.load(ctx))
        ctx.anki.call("guiDeckReview", t, name=_mazo(d))
    except AnkiError as e:
        _log(ctx, e)
        return linea(e, "открой Anki и повтори")
    except (TypeError, KeyError, AttributeError) as e:  # ответ AnkiConnect не той формы
        _log(ctx, e)
        return linea(AnkiError("accion"), "")
    return "\n".join([f"открыл повторение колоды {_mazo(d)} в Anki" + (f", отправлено слов: {n}" if n else ""),
                      *_cuenta(0, sin_nota)])


def poll_due(ctx, d, timeout) -> int | None:
    if not _anki(d):
        return None
    try:
        check_perfil(ctx, d, timeout)
        q = termino("deck", _mazo(d)) + " is:due -is:suspended -is:buried"
        return len(ctx.anki.call("findCards", timeout, query=q) or [])
    except AnkiError as e:
        if e.kind == "perfil":
            raise
        return None


def precheck_switch(ctx) -> None:
    t = ctx.cfg.ANKI_TIMEOUT_S
    try:
        check_acceso(ctx, t)
        check_perfil(ctx, store.load(ctx), t)
    except AnkiError as e:
        if e.kind in ("cerrado", "timeout"):
            raise TutorError(REFUSED, "открой Anki и попроси переключить снова") from None
        raise TutorError(REFUSED, LINEAS[e.kind].format(perfil=e.detail)) from None


def delete_note(ctx, note_id: int, es: str) -> str | None:
    try:
        check_perfil(ctx, store.load(ctx), ctx.cfg.ANKI_TIMEOUT_S)
        ctx.anki.call("deleteNotes", ctx.cfg.ANKI_TIMEOUT_S, notes=[note_id])
    except AnkiError as e:
        _log(ctx, e)
        return f"удали слово {es} и в Anki"
    return None


def volver_a_builtin(vocab) -> None:
    for p in vocab["palabras"]:
        p.update(fsrs=None, primer_repaso=None, dir="es_ru")


def cmd_repasar(ctx, args, _stdin):
    print(repasar(ctx, args.reenviar), file=ctx.out)
    return 0


def cmd_actualizar(ctx, args, _stdin):
    print("\n".join(send_pending(ctx, siempre=True) or ["данные из Anki обновлены"]), file=ctx.out)
    return 0


def _setup(sub):
    g = sub.add_parser("anki").add_subparsers(dest="anki_cmd", required=True)
    g.add_parser("actualizar").set_defaults(_func=cmd_actualizar)
    r = g.add_parser("repasar")
    r.add_argument("--reenviar", action="store_true")
    r.set_defaults(_func=cmd_repasar)


cli.register("anki", _setup)
