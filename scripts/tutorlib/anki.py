"""Клиент AnkiConnect (legacy v6) и подготовка колоды (дизайн 5.6)."""
import hashlib
import html
import json
import re
import subprocess
import time
from typing import Any, Callable

from tutorlib import cli, codigos, lexico, store, textin
from tutorlib.codigos import BAD_CALL, REFUSED, TutorError
from tutorlib.ctx import Config

API_VERSION = 6
MODEL = "Espanol tutor"
FIELDS = ("es", "ru", "ejemplo", "fuente")
TAG = "tutor"
PREFIJO_UNIDAD = "unidad_"
PLANTILLA = {"Name": "es-ru", "Front": "{{es}}", "Back": "{{FrontSide}}<hr id=answer>{{ru}}<br>{{ejemplo}}"}
FALLOS_SEGUIDOS = 3   # столько слов подряд не нашлись поиском - остальные пропавшие не ищем: их заметки удалены
OTRA_MIN = 2          # меньше двух слов пропажа ничего не говорит о коллекции
FORMA_RARA = (TypeError, KeyError, AttributeError, ValueError, IndexError)   # ответ AnkiConnect не той формы
Transport = Callable[[dict, float, str], dict]
KINDS = ("timeout", "permiso", "clave", "accion", "perfil", "sin_addon")  # порядок дает коды A1-A6
LINEAS = {
    "timeout": "Anki не ответил: закрой в нем открытые окна",
    "permiso": "AnkiConnect не дал доступа: разреши его в окне Anki",
    "clave": "в настройках AnkiConnect оставь apiKey пустым",
    "accion": "Anki не принял запрос: закрой в Anki открытые окна и повтори; не помогло - покажи это тому, кто ставил репетитора",
    "perfil": "в Anki открыт другой профиль: переключи его на {perfil} или скажи мне «смени профиль Anki»",
    "sin_addon": "в Anki нет дополнения AnkiConnect: поставь его (Инструменты - Дополнения - Получить дополнения, код 2055492159) и перезапусти Anki",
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
    if e.kind == "accion" and e.detail == "campos":   # причина другая, действие тоже
        return f"в Anki изменили тип заметок «{MODEL}»: верни ему поля {', '.join(FIELDS)} (код A4)"
    return LINEAS[e.kind].format(perfil=e.detail) + f" (код A{KINDS.index(e.kind) + 1})"


def http_transport(payload: dict, timeout: float, url: str) -> dict:
    import http.client   # здесь: нужны не каждой команде
    import socket
    from urllib.parse import urlsplit
    u = urlsplit(url)
    cuerpo = json.dumps(payload).encode("utf-8")
    cabeza = (f"POST {u.path or '/'} HTTP/1.1\r\nHost: {u.netloc}\r\nContent-Type: application/json\r\n"
              f"Content-Length: {len(cuerpo)}\r\nConnection: close\r\n\r\n").encode("ascii")
    fin = time.monotonic() + timeout   # таймаут сокета - на каждую операцию, а нужен предел на весь обмен

    def ajustar() -> None:   # каждому блокирующему шагу - остаток времени
        resto = fin - time.monotonic()
        if resto <= 0:
            raise TimeoutError
        sock.settimeout(resto)
    sock = r = None
    try:
        sock = socket.create_connection((u.hostname, u.port), timeout)
        ajustar()
        sock.sendall(cabeza + cuerpo)
        ajustar()
        r = http.client.HTTPResponse(sock)
        r.begin()
        trozos = []
        while True:
            ajustar()
            trozo = r.read1(65536)
            if not trozo:
                break
            trozos.append(trozo)
    except ConnectionRefusedError:
        raise AnkiError("cerrado") from None
    except (OSError, http.client.HTTPException):   # таймаут, сброс, обрыв: Anki занята, а не закрыта
        raise AnkiError("timeout") from None
    finally:
        for x in (r, sock):
            if x:
                x.close()
    if r.status != 200:
        raise AnkiError("permiso" if r.status == 403 else "accion")
    try:
        return json.loads(b"".join(trozos))
    except ValueError:
        raise AnkiError("accion") from None


def anki_corriendo() -> bool:
    try:
        return subprocess.run(["pgrep", "-ix", "Anki"], capture_output=True, timeout=1).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def en_mazo(mazo: str, base: str) -> bool:   # deck:X в Anki находит и подколоды X::...
    return mazo == base or mazo.startswith(base + "::")


class Anki:
    def __init__(self, transport: Transport, url: str | None = None):
        self.transport = transport
        self.url = url or Config.ANKI_URL

    def call(self, action: str, timeout: float, *, pgrep: bool = True, **params) -> Any:
        try:
            data = self.transport({"action": action, "version": API_VERSION, "params": params}, timeout, self.url)
        except AnkiError as e:
            if pgrep and e.kind == "cerrado" and anki_corriendo():  # имя модуля: тесты подменяют шов
                raise AnkiError("sin_addon") from None
            raise
        if not isinstance(data, dict) or "result" not in data:
            raise AnkiError("accion")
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


def check_perfil(ctx, d, timeout, pgrep=True) -> str:
    name = ctx.anki.call("getActiveProfile", timeout, pgrep=pgrep)
    if name is None:
        raise AnkiError("cerrado")  # Anki открыт без профиля: для ученика это то же, что закрыт
    want = d.state["perfil"].get("anki_perfil")
    if want and want != name:
        raise AnkiError("perfil", want)
    return name


def ensure_ready(ctx, d) -> set[str]:
    """Колода и тип заметок на месте; возвращает имена колод - _enviar не спрашивает их второй раз."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    check_acceso(ctx, t)
    name = check_perfil(ctx, d, t)
    if d.state["perfil"].get("anki_perfil") is None:
        store.write_cycle(ctx, lambda x: x.state["perfil"].update(anki_perfil=name))
    mazos = set(ctx.anki.call("deckNames", t))
    if _mazo(d) not in mazos:
        ctx.anki.call("createDeck", t, deck=_mazo(d))
        mazos.add(_mazo(d))
    if MODEL not in ctx.anki.call("modelNames", t):
        ctx.anki.call("createModel", t, modelName=MODEL, inOrderFields=list(FIELDS), cardTemplates=[PLANTILLA])
    else:
        nombres = ctx.anki.call("modelFieldNames", t, modelName=MODEL)
        # первое поле Anki берет для проверки дублей: es должно остаться первым
        if not set(FIELDS) <= set(nombres) or nombres[0] != FIELDS[0]:
            raise AnkiError("accion", "campos")
    return mazos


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
    for query in (query_es(es) + " " + termino("deck", mazo), query_es(es)):
        ids = ctx.anki.call("findNotes", t, query=query) or []
        infos = ctx.anki.call("notesInfo", t, notes=ids) or [] if ids else []
        hits = [i["noteId"] for i in infos if i and html.unescape(i["fields"]["es"]["value"]) == es]
        if hits:
            return min(hits)
    return None


def pendientes(vocab) -> list[dict]:
    return sorted((p for p in vocab["palabras"] if not p.get("anki_id") and not p.get("anki_borrada")),
                  key=lambda p: -p.get("id", 0))


def linea_pendientes(d) -> str | None:
    if store.is_anki(d.state["perfil"]) and pendientes(d.vocab):
        return "есть слова для Anki: открой Anki и скажи «повторим слова»"
    return None


def _anki(d) -> bool:
    return store.is_anki(d.state["perfil"])


def _mazo(d) -> str:
    return d.state["perfil"].get("anki_mazo") or store.DEFAULT_DECK


def _huella(quiere: dict) -> str:
    return hashlib.sha256(json.dumps(quiere, sort_keys=True).encode()).hexdigest()[:16]


def _tags_base(d) -> list[str]:
    unidad = d.state["perfil"].get("unidad")
    u = re.sub(r"\s+", "_", str(unidad).strip()).replace(":", "") if unidad else ""
    return [TAG] + ([PREFIJO_UNIDAD + u] if u else [])


def _tags(p: dict) -> list[str]:
    return [t for t in p.get("tags") or [] if t in lexico.CERRADAS]


def _enviar(ctx, d, mazos: set[str]) -> tuple[int, int]:
    """Отправлено и оставлено: Anki назвал слово дублем, а поиск его заметку не нашел."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    base = _tags_base(d)
    n = sin_nota = 0
    hechos: dict[int, tuple] = {}   # слово -> (anki_id, anki_borrada, huella)

    def mutate(x):
        for p in x.vocab["palabras"]:
            if p["id"] in hechos:
                p["anki_id"], p["anki_borrada"], huella = hechos[p["id"]]
                if huella:
                    p["anki_huella"] = huella
    try:
        for p in pendientes(d.vocab):
            destino = lexico.mazo(_mazo(d), p)
            if destino not in mazos:   # подколода появляется, только когда в нее приходит слово
                ctx.anki.call("createDeck", t, deck=destino)
                mazos.add(destino)
            quiere = campos(p)
            try:
                nid = ctx.anki.call("addNote", t, note={"deckName": destino, "modelName": MODEL,
                                                        "fields": quiere, "tags": base + _tags(p)})
                huella = _huella(quiere)   # правку ученика до первой сверки не затираем
            except AnkiError as e:
                if "duplicate" not in e.detail:
                    raise
                nid, huella = buscar_nota(ctx, p["es"], _mazo(d)), None
                if nid is None:
                    sin_nota += 1
                    hechos[p["id"]] = (None, True, None)   # больше не «ждет отправки»: иначе напоминание вечно
                    continue
            hechos[p["id"]] = (nid, False, huella)
            n += 1
    finally:   # одна запись на все слова; при обрыве процесса слово вернется как дубль и привяжется
        if hechos:
            store.write_cycle(ctx, mutate)
    return n, sin_nota


def _sincronizar(ctx, d, conocidas: dict | None = None) -> int:
    """Подколода и теги уже отправленных слов - по теме и тегам репетитора; забывания (lapses) - в словарь.
    conocidas: notesInfo по id, уже полученные вызывающим."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    words = [p for p in d.vocab["palabras"] if p.get("anki_id")]
    if not words:
        return 0
    conocidas = dict(conocidas or {})
    faltan = [p["anki_id"] for p in words if p["anki_id"] not in conocidas]
    if faltan:
        conocidas.update(zip(faltan, ctx.anki.call("notesInfo", t, notes=faltan) or [], strict=True))
    notas = [conocidas[p["anki_id"]] for p in words]
    cards = [c for n in notas if n for c in n.get("cards") or []]
    info = {c["cardId"]: c for c in (ctx.anki.call("cardsInfo", t, cards=cards) or []) if c}
    mover, poner, quitar, lapsos, huellas = {}, {}, {}, {}, {}

    def mutate(x):
        for p in x.vocab["palabras"]:
            if p["id"] in lapsos:
                p["anki_lapsos"] = lapsos[p["id"]]
            if p["id"] in huellas:
                p["anki_huella"] = huellas[p["id"]]
    try:
        for p, n in zip(words, notas, strict=True):
            if not n:
                continue   # заметку удалили в Anki: это решает repasar
            mis = [info[c] for c in n.get("cards") or [] if c in info]
            lapsos[p["id"]] = max((c.get("lapses") or 0 for c in mis), default=0)
            # слово изменилось у репетитора (новый перевод, пример) - поля заметки догоняют; правку ученика в Anki
            # при неизменном слове не трогаем: сравниваем с отпечатком того, что отправили в прошлый раз
            quiere_c = campos(p)
            huella = _huella(quiere_c)
            if p.get("anki_huella") != huella:
                if any((n.get("fields", {}).get(k) or {}).get("value") != v for k, v in quiere_c.items()):
                    ctx.anki.call("updateNoteFields", t, note={"id": n["noteId"], "fields": quiere_c})
                huellas[p["id"]] = huella
            destino = lexico.mazo(_mazo(d), p)
            for c in mis:
                # только из своей колоды и ее подколод: колоду, куда ученик сам унес карточку, не трогаем
                if c.get("deckName") != destino and en_mazo(c.get("deckName", ""), _mazo(d)):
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
    finally:   # отпечаток уже переписанных полей не теряем, даже если дальнейший вызов оборвался
        if huellas or any(p.get("anki_lapsos") != lapsos.get(p["id"], p.get("anki_lapsos")) for p in words):
            store.write_cycle(ctx, mutate)
    return len({c for ids in mover.values() for c in ids})


def _cuenta(n: int, sin_nota: int) -> list[str]:
    return ([f"в Anki отправлено слов: {n}"] if n else []) + (
        [f"Anki счел дублями и не принял слов: {sin_nota}; такие слова уже есть в колоде: найди и убери дубли, "
         "потом скажи «отправь слова в Anki заново»"] if sin_nota else [])


def _log(ctx, e) -> None:
    codigos.log_failure(ctx.root, "anki", 0, e)


def send_pending(ctx, siempre: bool = False) -> list[str]:
    """Новые слова - в Anki, затем подколоды, теги и забывания. Без новых слов - только по просьбе (siempre)."""
    d = store.load(ctx)
    if not _anki(d) or not (siempre or pendientes(d.vocab)):
        return []
    try:
        mazos = ensure_ready(ctx, d)
        n, sin_nota = _enviar(ctx, store.load(ctx), mazos)
        movidas = _sincronizar(ctx, store.load(ctx))
    except AnkiError as e:
        _log(ctx, e)
        return [linea(e, "слова отправятся в Anki позже" if pendientes(d.vocab) else "Anki закрыта: данные из нее обновятся позже")]
    except Exception as e:  # занятый замок или нестандартный ответ: урок уже записан, код остается 0
        _log(ctx, e)
        return ["слова отправятся в Anki позже"]
    return _cuenta(n, sin_nota) + ([f"в Anki карточек перенесено в подколоды по темам: {movidas}"] if movidas else [])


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
        mazos = ensure_ready(ctx, d)
        n, sin_nota = _enviar(ctx, store.load(ctx), mazos)
        d = store.load(ctx)
        words = [p for p in d.vocab["palabras"] if p.get("anki_id")]
        infos = ctx.anki.call("notesInfo", t, notes=[p["anki_id"] for p in words]) if words else []
        conocidas, fixes, fallos = {}, {}, 0
        for p, info in zip(words, infos, strict=True):
            if info:
                conocidas[p["anki_id"]] = info
                continue
            # пропали подряд несколько слов: остальные не ищем, иначе три вызова Anki на каждое
            nid = buscar_nota(ctx, p["es"], _mazo(d)) if fallos < FALLOS_SEGUIDOS else None
            fallos = 0 if nid else fallos + 1
            fixes[p["id"]] = (nid, nid is None)
        if (len(words) >= OTRA_MIN and len(fixes) == len(words) and all(b for _, b in fixes.values())
                and not ctx.anki.call("findNotes", t, query=termino("note", MODEL))):
            return OTRA_COLECCION  # пропало все и тип заметок пуст: это другая коллекция, а не удаление слов учеником

        def mutate(x):
            for p in x.vocab["palabras"]:
                if p["id"] in fixes:
                    p["anki_id"], p["anki_borrada"] = fixes[p["id"]]
        if fixes:
            store.write_cycle(ctx, mutate)
        _sincronizar(ctx, store.load(ctx), conocidas)
        ctx.anki.call("guiDeckReview", t, name=_mazo(d))
    except AnkiError as e:
        _log(ctx, e)
        return linea(e, "открой Anki и повтори")
    except TutorError:
        raise
    except FORMA_RARA as e:
        _log(ctx, e)
        return linea(AnkiError("accion"), "")
    return "\n".join([f"открыл повторение колоды {_mazo(d)} в Anki" + (f", отправлено слов: {n}" if n else ""),
                      *_cuenta(0, sin_nota)])


def poll_due(ctx, d, timeout) -> int | None:
    if not _anki(d):
        return None
    fin = time.monotonic() + timeout   # хук ограничен целиком, а не по вызову
    try:
        check_perfil(ctx, d, timeout, pgrep=False)
        resto = fin - time.monotonic()
        if resto <= 0:
            return None
        q = termino("deck", _mazo(d)) + " is:due -is:suspended -is:buried"
        return len(ctx.anki.call("findCards", resto, pgrep=False, query=q) or [])   # pgrep в хуке не нужен: ответ тот же None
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
        raise TutorError(REFUSED, linea(e, "открой Anki и попроси переключить снова")) from None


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


def cmd_actualizar(ctx, _args, _stdin):
    print("\n".join(send_pending(ctx, siempre=True) or ["данные из Anki обновлены"]), file=ctx.out)
    return 0


def _setup(sub):
    g = sub.add_parser("anki").add_subparsers(dest="anki_cmd", required=True)
    g.add_parser("actualizar").set_defaults(_func=cmd_actualizar)
    r = g.add_parser("repasar")
    r.add_argument("--reenviar", action="store_true")
    r.set_defaults(_func=cmd_repasar)


cli.register("anki", _setup)
