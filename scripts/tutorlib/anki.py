"""Клиент AnkiConnect (legacy v6) и подготовка колоды (дизайн 5.6)."""
import contextlib
import hashlib
import html
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from tutorlib import cli, codigos, dias, lexico, store, textin
from tutorlib.codigos import BAD_CALL, INSTALL, REFUSED, TutorError
from tutorlib.ctx import Config

API_VERSION = 6
MODEL = "Espanol tutor"
FIELDS = ("es", "ru", "ejemplo", "fuente")
TAG = "tutor"
PREFIJO_UNIDAD = "unidad_"
PLANTILLA = {"Name": "es-ru", "Front": "{{es}}", "Back": "{{FrontSide}}<hr id=answer>{{ru}}<br>{{ejemplo}}"}
# карточка RU-ES с вводом: Anki создает ее, только когда лицо не пустое, то есть когда prod заполнено (произведение открыто);
# ejemplo только на обороте: completar вписывает в него ответ
PROD = "prod"
PLANTILLA_RUES = {"Name": "ru-es", "Front": "{{#prod}}{{ru}}<br><br>{{type:es}}{{/prod}}",
                  "Back": "{{ru}}<hr id=answer>{{type:es}}<br>{{ejemplo}}"}
SIN_RUES = ("в Anki не добавилась карточка RU-ES (ввод слова по-испански): обнови AnkiConnect "
            "(Инструменты - Дополнения - Проверить обновления) и перезапусти Anki")
# формы глаголов (разбор 2026-12-14): первое поле - ключ, иначе fui ser и fui ir склеились бы как дубли
MODEL_FORMA = "Espanol tutor verbo"
FIELDS_FORMA = ("clave", "etiqueta", "frase", "forma", "nota", "fuente")
PLANTILLA_FORMA = {"Name": "forma", "Front": "{{frase}}<br><br>{{etiqueta}}",
                   "Back": "{{FrontSide}}<hr id=answer>{{forma}}<br>{{nota}}"}
MODELOS = ((MODEL, (*FIELDS, PROD), (PLANTILLA, PLANTILLA_RUES)), (MODEL_FORMA, FIELDS_FORMA, (PLANTILLA_FORMA,)))
EASE = {1: "fallo", 2: "pista", 3: "ok", 4: "facil"}   # кнопки Anki: Снова, Трудно, Хорошо, Легко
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
    "sin_addon": "в Anki нет дополнения AnkiConnect: скажи мне «поставь AnkiConnect» или поставь его сам (Инструменты - Дополнения - Получить дополнения, код 2055492159) и перезапусти Anki",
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
    if e.kind == "accion" and e.detail.startswith("campos"):   # причина другая, действие тоже
        m, f = (MODEL_FORMA, FIELDS_FORMA) if e.detail == "campos_forma" else (MODEL, FIELDS)
        return f"в Anki изменили тип заметок «{m}»: верни ему поля {', '.join(f)} (код A4)"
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
        if sys.platform == "win32":
            return b"anki.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq anki.exe"], capture_output=True, timeout=3).stdout.lower()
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


def _mejorar(ctx, nombres: list[str]) -> str | None:
    """Старый тип заметки слова получает поле prod и шаблон ru-es; шаблоны ученика не переписываются.
    Нет нужного действия в AnkiConnect - строка для ученика, слова отправляются без RU-ES."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    try:
        if PROD not in nombres:
            ctx.anki.call("modelFieldAdd", t, modelName=MODEL, fieldName=PROD, index=len(nombres))
        if PLANTILLA_RUES["Name"] not in (ctx.anki.call("modelTemplates", t, modelName=MODEL) or {}):
            ctx.anki.call("modelTemplateAdd", t, modelName=MODEL, template=PLANTILLA_RUES)
    except AnkiError as e:
        if e.kind != "accion":
            raise
        _log(ctx, e)
        return SIN_RUES
    return None


def ensure_ready(ctx, d, avisos: list[str] | None = None) -> set[str]:
    """Колода и тип заметок на месте; возвращает имена колод - _enviar не спрашивает их второй раз.
    avisos получает SIN_RUES, если тип заметки не обновился: тогда поле prod не отправляется."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    check_acceso(ctx, t)
    name = check_perfil(ctx, d, t)
    if d.state["perfil"].get("anki_perfil") is None:
        store.write_cycle(ctx, lambda x: x.state["perfil"].update(anki_perfil=name))
    mazos = set(ctx.anki.call("deckNames", t))
    if _mazo(d) not in mazos:
        ctx.anki.call("createDeck", t, deck=_mazo(d))
        mazos.add(_mazo(d))
    tipos = ctx.anki.call("modelNames", t)
    for modelo, fields, plantillas in MODELOS:
        if modelo not in tipos:
            ctx.anki.call("createModel", t, modelName=modelo, inOrderFields=list(fields), cardTemplates=list(plantillas))
            continue
        nombres = ctx.anki.call("modelFieldNames", t, modelName=modelo)
        # первое поле Anki берет для проверки дублей: es (clave) должно остаться первым; prod дописывает _mejorar
        if not set(fields) - {PROD} <= set(nombres) or nombres[0] != fields[0]:
            raise AnkiError("accion", "campos" if modelo == MODEL else "campos_forma")
        if modelo == MODEL and (aviso := _mejorar(ctx, nombres)) and avisos is not None:
            avisos.append(aviso)
    return mazos


def modelo(p: dict) -> str:
    return MODEL_FORMA if p.get("forma") else MODEL


def campos(p: dict, prod: bool = True) -> dict[str, str]:
    """Поля заметки; prod - только у слова с открытым произведением: у прочих отпечаток прежний, правки ученика целы."""
    e = html.escape
    if f := p.get("forma"):
        return {"clave": e(textin.clave_forma(f)), "etiqueta": e(p["ru"][0]), "frase": e(p["ejemplos"][0]), "forma": e(p["es"]),
                "nota": e(f.get("nota") or ""), "fuente": e(p.get("fuente") or "")}
    return {"es": e(p["es"]), "ru": e(", ".join(p["ru"])),
            "ejemplo": e(textin.completar(p["ejemplos"][0], p["es"])) if p.get("ejemplos") else "", "fuente": e(p.get("fuente") or ""),
            **({PROD: "1"} if prod and p.get("prod_abierta") else {})}


def termino(campo: str, valor: str) -> str:
    esc = "".join("\\" + c if c in '\\"*_:' else c for c in valor)
    return f'"{campo}:{esc}"'


def _primero(p: dict) -> tuple[str, str]:
    """Первое поле заметки и его значение: по нему Anki ищет дубли."""
    return ("clave", textin.clave_forma(p["forma"])) if p.get("forma") else ("es", p["es"])


def query_es(p: dict) -> str:
    k, v = _primero(p)
    return termino("note", modelo(p)) + " " + termino(k, html.escape(v))


def buscar_nota(ctx, p: dict, mazo: str) -> int | None:
    t = ctx.cfg.ANKI_TIMEOUT_S
    k, v = _primero(p)
    # сначала своя колода: одноименная заметка из чужой не привяжется; вся коллекция - для слов, отправленных до смены колоды
    for query in (query_es(p) + " " + termino("deck", mazo), query_es(p)):
        ids = ctx.anki.call("findNotes", t, query=query) or []
        infos = ctx.anki.call("notesInfo", t, notes=ids) or [] if ids else []
        hits = [i["noteId"] for i in infos if i and html.unescape((i["fields"].get(k) or {}).get("value", "")) == v]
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


def _enviar(ctx, d, mazos: set[str], prod: bool = True) -> tuple[int, int]:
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
            quiere = campos(p, prod)
            try:
                nid = ctx.anki.call("addNote", t, note={"deckName": destino, "modelName": modelo(p),
                                                        "fields": quiere, "tags": base + _tags(p)})
                huella = _huella(quiere)   # правку ученика до первой сверки не затираем
            except AnkiError as e:
                if "duplicate" not in e.detail:
                    raise
                nid, huella = buscar_nota(ctx, p, _mazo(d)), None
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


def _sincronizar(ctx, d, conocidas: dict | None = None, prod: bool = True) -> int:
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
            if p["id"] in lapsos:   # сверено с Anki: правка из панели дошла
                p.pop("anki_cambio", None)
    try:
        for p, n in zip(words, notas, strict=True):
            if not n:
                continue   # заметку удалили в Anki: это решает repasar
            mis = [info[c] for c in n.get("cards") or [] if c in info]
            lapsos[p["id"]] = max((c.get("lapses") or 0 for c in mis), default=0)
            # слово изменилось у репетитора (новый перевод, пример) - поля заметки догоняют; правку ученика в Anki
            # при неизменном слове не трогаем: сравниваем с отпечатком того, что отправили в прошлый раз
            quiere_c = campos(p, prod)
            huella = _huella(quiere_c)
            if p.get("anki_huella") != huella:
                # открылось произведение при прежнем слове: уходит одно поле prod, правки ученика в остальных целы
                base = {k: v for k, v in quiere_c.items() if k != PROD}
                if PROD in quiere_c and p.get("anki_huella") == _huella(base):
                    quiere_c = {PROD: quiere_c[PROD]}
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
        if huellas or any(p.get("anki_lapsos") != lapsos.get(p["id"], p.get("anki_lapsos"))
                          or (p.get("anki_cambio") and p["id"] in lapsos) for p in words):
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
    # anki_cambio - слово правили в панели: заметку надо догнать, даже если новых слов нет
    if not _anki(d) or not (siempre or pendientes(d.vocab) or any(p.get("anki_cambio") for p in d.vocab["palabras"])):
        return []
    avisos: list[str] = []
    try:
        mazos = ensure_ready(ctx, d, avisos)
        n, sin_nota = _enviar(ctx, store.load(ctx), mazos, not avisos)
        movidas = _sincronizar(ctx, store.load(ctx), prod=not avisos)
    except AnkiError as e:
        _log(ctx, e)
        return [linea(e, "слова отправятся в Anki позже" if pendientes(d.vocab) else "Anki закрыта: данные из нее обновятся позже")]
    except Exception as e:  # занятый замок или нестандартный ответ: урок уже записан, код остается 0
        _log(ctx, e)
        return ["слова отправятся в Anki позже"]
    return avisos + _cuenta(n, sin_nota) + ([f"в Anki карточек перенесено в подколоды по темам: {movidas}"] if movidas else [])


def _olvidar_notas(x) -> None:
    for p in x.vocab["palabras"]:
        p["anki_id"], p["anki_borrada"] = None, False


def repasar(ctx, reenviar: bool = False) -> str:
    d = store.load(ctx)
    if not _anki(d):
        # код 10: строка адресована модели, она исправит вызов сама
        raise TutorError(BAD_CALL, "словарь ведется в панели: вместо anki repasar открой панель - tutor panel --ir repaso")
    if reenviar:  # по прямой просьбе ученика: все слова уходят заново, уцелевшие заметки привязываются как дубли
        store.write_cycle(ctx, _olvidar_notas)
        d = store.load(ctx)
    t = ctx.cfg.ANKI_TIMEOUT_S
    avisos: list[str] = []
    try:
        mazos = ensure_ready(ctx, d, avisos)
        n, sin_nota = _enviar(ctx, store.load(ctx), mazos, not avisos)
        d = store.load(ctx)
        words = [p for p in d.vocab["palabras"] if p.get("anki_id")]
        infos = ctx.anki.call("notesInfo", t, notes=[p["anki_id"] for p in words]) if words else []
        conocidas, fixes, fallos = {}, {}, 0
        for p, info in zip(words, infos, strict=True):
            if info:
                conocidas[p["anki_id"]] = info
                continue
            # пропали подряд несколько слов: остальные не ищем, иначе три вызова Anki на каждое
            nid = buscar_nota(ctx, p, _mazo(d)) if fallos < FALLOS_SEGUIDOS else None
            fallos = 0 if nid else fallos + 1
            fixes[p["id"]] = (nid, nid is None)
        if (len(words) >= OTRA_MIN and len(fixes) == len(words) and all(b for _, b in fixes.values())
                and not any(ctx.anki.call("findNotes", t, query=termino("note", m)) for m in (MODEL, MODEL_FORMA))):
            return OTRA_COLECCION  # пропало все и тип заметок пуст: это другая коллекция, а не удаление слов учеником

        def mutate(x):
            for p in x.vocab["palabras"]:
                if p["id"] in fixes:
                    p["anki_id"], p["anki_borrada"] = fixes[p["id"]]
        if fixes:
            store.write_cycle(ctx, mutate)
        _sincronizar(ctx, store.load(ctx), conocidas, not avisos)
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
                      *_cuenta(0, sin_nota), *avisos])


def _leer(ctx, d, historia: bool = True) -> tuple[list[tuple[dict, list[dict]]], dict]:
    """Слова с карточками в Anki: [(слово, cardsInfo его карточек)] и ответы getReviewsOfCards по id карточки (строкой)."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    words = [p for p in d.vocab["palabras"] if p.get("anki_id")]
    notas = ctx.anki.call("notesInfo", t, notes=[p["anki_id"] for p in words]) if words else []
    cards = [c for n in notas if n for c in n.get("cards") or []]
    if not cards:
        return [], {}
    info = {c["cardId"]: c for c in ctx.anki.call("cardsInfo", t, cards=cards) or [] if c}
    hist = (ctx.anki.call("getReviewsOfCards", t, cards=cards) or {}) if historia else {}
    pares = [(p, [info[c] for c in (n or {}).get("cards") or [] if c in info]) for p, n in zip(words, notas, strict=True)]
    return [x for x in pares if x[1]], hist


def _tarjeta(p: dict, c: dict) -> str | None:
    """Карточка репетитора по карточке Anki: у формы одна (prod), у слова es-ru - rec, ru-es - prod."""
    if p.get("forma"):
        return "prod"
    # shortcut: шаблон по номеру ord (0 - es-ru, 1 - ru-es, в порядке, как их ставит репетитор); свой шаблон ученика
    # перед ru-es их спутает - тогда сверять имена из modelTemplates
    return {0: "rec", 1: "prod"}.get(c.get("ord", 0))


def _datos(pares, historia: dict) -> list[tuple[int, str, int, list[dict]]]:
    """(id слова, карточка, интервал Anki в днях, ответы) - простые данные: читаются до замка, применяются под ним."""
    return [(p["id"], tj, c.get("interval") or 0, historia.get(str(c["cardId"])) or [])
            for p, mis in pares for c in mis if (tj := _tarjeta(p, c))]


def _util(e: dict) -> bool:
    """Ответ, который идет в FSRS: кнопка 1-4 (ease) в изучении, повторе или переучивании (type 0, 1, 2).
    Не идут: ease 0, type 3 (фильтрованная колода без переноса), 4 (ручной: setDueDate, сброс), 5 (перенос)."""
    return e.get("ease") in EASE and e.get("type", 0) in (0, 1, 2)


def importar(vocab: dict, datos, ctx, programar: bool) -> dict[str, int]:
    """Ответы Anki - строки журнала src=anki с ключом anki:<id ответа>: повторный импорт их не удваивает.

    В FSRS идет первая оценка карточки за день, остальные - practica, как в панели. Карточка, по которой есть ответы,
    прогоняется по всему своему журналу (панель и Anki вместе): строкам из Anki - rr перед ответом, узнаванию - открытие RU-ES.
    programar (возврат в панель): прогон становится состоянием FSRS, если в журнале есть оценки новее состояния;
    карточка без оценок и без состояния - по интервалу Anki. Иначе (режим anki) FSRS не трогается: расписание ведет Anki."""
    from tutorlib import memoria
    por_id = {p["id"]: p for p in vocab["palabras"]}
    datos = [x for x in datos if x[0] in por_id]
    cartas: dict[int, dict[str, int]] = {}
    for pid, tj, ivl, _ in datos:
        cartas.setdefault(pid, {})[tj] = ivl
    claves = {r["clave"] for r in vocab["repasos"] if r.get("clave")}
    hechos = {(r["palabra"], memoria.de_fila(r, por_id[r["palabra"]]), memoria._dia(r, ctx))
              for r in memoria.vivas(vocab["repasos"]) if r["palabra"] in cartas and memoria._calificada(r)}
    n = {"palabras": len(cartas), "historia": 0, "aprox": 0, "omitidas": 0, "filas": 0, "abiertas": 0}
    nuevas: set[int] = set()
    for pid, tj, _, revlog in datos:
        for e in sorted(revlog, key=lambda e: e["id"]):
            if not _util(e):
                n["omitidas"] += 1
                continue
            clave = f"anki:{e['id']}"
            if clave in claves:
                continue
            cuando = datetime.fromtimestamp(e["id"] / 1000, timezone.utc)
            r = EASE[e["ease"]]
            fila = {"t": dias.utc_iso(cuando), "palabra": pid, "tarjeta": tj, "r": r, "rating": memoria.RATING[r].name.lower(),
                    "src": "anki", "clave": clave}
            k = (pid, tj, dias.local_day(cuando, ctx.tz, ctx.cfg.DAY_START_H))
            if k in hechos:
                fila["practica"] = True
            hechos.add(k)
            claves.add(clave)
            vocab["repasos"].append(fila)
            nuevas.add(pid)
            n["filas"] += 1
    por = memoria.por_palabra([r for r in vocab["repasos"] if r["palabra"] in cartas])

    def abrir(p):
        p["prod_abierta"] = True
        n["abiertas"] += 1
        if not programar:
            p["anki_cambio"] = True   # заметка получит prod при следующей сверке, Anki создаст карточку ru-es
    for pid, tjs in cartas.items():
        if not (programar or pid in nuevas):
            continue
        p = por_id[pid]
        if "prod" in tjs and not memoria.abierta(p):   # на RU-ES в Anki уже отвечали
            abrir(p)
        for tj in ("rec", "prod"):
            if tj not in tjs:
                continue
            card, dias_ = memoria.reconstruir(p, tj, por.get(pid, []), ctx)
            c = p.get(memoria.CAMPO[tj])
            if c and c.get("last_review"):   # состояние без строк журнала за ним (aproximar): полный прогон его затер бы
                corte = dias.parse_iso(c["last_review"])
                previo, _ = memoria.reconstruir(p, tj, [r for r in por.get(pid, []) if dias.parse_iso(r["t"]) <= corte], ctx)
                if not previo or abs(previo["stability"] - c["stability"]) > 1e-6:
                    card, dias_ = memoria.reconstruir(p, tj, por.get(pid, []), ctx, base=c)
            if tj == "rec" and card and not memoria.abierta(p) and memoria.abre_prod(card["stability"], len(dias_)):
                abrir(p)
            if not programar:
                continue
            if card and (not (c or {}).get("last_review")
                         or dias.parse_iso(card["last_review"]) > dias.parse_iso(c["last_review"])):
                p[memoria.CAMPO[tj]] = card
                n["historia"] += 1
            elif card is None and c is None and tjs[tj] > 0:
                p[memoria.CAMPO[tj]] = memoria.aproximar(pid, tjs[tj], ctx.clock())
                n["aprox"] += 1
                dias_ = {dias.today(ctx)}
            else:
                continue
            if not p.get("primer_repaso"):
                p["primer_repaso"] = min(dias_).isoformat()
    return n


def _al_diario(ctx, d, pares, historia) -> None:
    """Режим anki: новые ответы из Anki - в журнал репетитора; сбой записи не мешает ответу команды."""
    datos = _datos(pares, historia)
    claves = {r["clave"] for r in d.vocab["repasos"] if r.get("clave")}
    if not any(_util(e) and f"anki:{e['id']}" not in claves for *_, revlog in datos for e in revlog):
        return
    try:
        store.write_cycle(ctx, lambda x: importar(x.vocab, datos, ctx, programar=False) if _anki(x) else None)
    except TutorError as e:
        _log(ctx, e)


def repaso(ctx) -> str:
    """Что ученик ответил в Anki сегодня, какие слова идут хуже и лучше; новые ответы дописываются в журнал."""
    d = store.load(ctx)
    if not _anki(d):
        raise TutorError(BAD_CALL, "словарь ведется в панели: вместо anki repaso вызови tutor vocab analisis")
    t, cfg = ctx.cfg.ANKI_TIMEOUT_S, ctx.cfg
    hoy = dias.today(ctx)
    desde = hoy - timedelta(days=cfg.ERRORS_DAYS - 1)
    hoy_n, hoy_mal, malas, buenas = 0, [], [], []
    try:
        check_acceso(ctx, t)
        check_perfil(ctx, d, t)
        pares, historia = _leer(ctx, d)
        if not pares:
            return "в Anki не нашлось карточек твоих слов"
        for p, mis in pares:
            # ease 0 - перенос карточки вручную, а не ответ
            res = [(dias.local_day(datetime.fromtimestamp(r["id"] / 1000, timezone.utc), ctx.tz, cfg.DAY_START_H), r["ease"])
                   for c in mis for r in historia.get(str(c["cardId"])) or [] if r["ease"]]
            de_hoy = [e for dia, e in res if dia == hoy]
            rec = [e for dia, e in res if dia >= desde]
            nombre = f"{p['es']} ({p['ru'][0]})"
            hoy_n += bool(de_hoy)
            if k := de_hoy.count(1):
                hoy_mal.append((-k, f"{nombre} - {k}"))
            mal, lapsos = rec.count(1), max(c["lapses"] for c in mis)
            if mal >= 2 or lapsos >= cfg.LAPSOS_DIFICIL:   # одно «Снова» на новом слове - обычное дело
                malas.append((-mal, -lapsos, f"{nombre} - «Снова» {mal} из {len(rec)}, забыто за все время {lapsos}"))
            elif not mal and not lapsos and (ivl := min(c["interval"] for c in mis)) >= cfg.ANKI_MADURA_D:
                buenas.append((-ivl, f"{nombre} - {ivl}"))
    except AnkiError as e:
        _log(ctx, e)
        return linea(e, "Anki закрыта: открой ее и спроси снова")
    except FORMA_RARA as e:
        _log(ctx, e)
        return linea(AnkiError("accion"), "")
    _al_diario(ctx, d, pares, historia)

    def lista(xs) -> str:
        return "; ".join(x[-1] for x in sorted(xs)[:cfg.REPASO_MAX]) or "-"
    return "\n".join([
        f"сегодня повторено слов: {hoy_n}",
        f"сегодня «Снова» (слово - сколько раз): {lista(hoy_mal)}",
        f"хуже всего, ответы за {cfg.ERRORS_DAYS} дней: {lista(malas)}",
        f"лучше всего, без забываний (слово - интервал повтора в днях): {lista(buenas)}",
        *([] if hoy_n else ["если ученик повторял на телефоне: нажать «Синхронизировать» там и в Anki на компьютере"])])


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


def precheck_switch(ctx, leer: bool = False) -> list | None:
    """Anki открыта со своим профилем, иначе отказ смены режима: ничего не меняется.
    leer - возврат в панель: заодно карточки и ответы из Anki (до замка: под ним Anki не вызывается)."""
    t = ctx.cfg.ANKI_TIMEOUT_S
    try:
        d = store.load(ctx)
        check_acceso(ctx, t)
        check_perfil(ctx, d, t)
        return _datos(*_leer(ctx, d)) if leer else None
    except AnkiError as e:
        raise TutorError(REFUSED, linea(e, "открой Anki и попроси переключить снова")) from None
    except FORMA_RARA as e:
        _log(ctx, e)
        raise TutorError(REFUSED, linea(AnkiError("accion"), "")) from None


def exportar(ctx) -> list[str]:
    """Переход в Anki: сроки карточек из панели - в Anki, карта в карту (rec - es-ru, prod - ru-es и форма).
    Интервал - по стабильности FSRS, срок - отдельным вызовом без «!», чтобы зрелая карточка не начинала интервал заново."""
    from tutorlib import memoria
    d = store.load(ctx)
    hoy = dias.today(ctx)
    ivl: dict[str, list[int]] = {}
    grupos: dict[str, list[int]] = {}
    try:
        pares, _ = _leer(ctx, d, historia=False)
        for p, mis in pares:
            for c in mis:
                e = (tj := _tarjeta(p, c)) and p.get(memoria.CAMPO[tj])
                if e:
                    n = max(0, (dias.local_day(dias.parse_iso(e["due"]), ctx.tz, ctx.cfg.DAY_START_H) - hoy).days)
                    ivl.setdefault(f"{max(1, round(e['stability']))}!", []).append(c["cardId"])
                    grupos.setdefault(str(n), []).append(c["cardId"])
        # shortcut: что «N!» ставит интервал N, а «N» оставляет интервал, по живой Anki не проверено; сверить при первой смене режима
        for ruta in (ivl, grupos):
            for cuando, ids in ruta.items():
                ctx.anki.call("setDueDate", ctx.cfg.ANKI_TIMEOUT_S, cards=ids, days=cuando)
    except (AnkiError, *FORMA_RARA) as e:
        _log(ctx, e)
        # shortcut: сбой посреди смены режима не повторяется - карточки без срока Anki покажет новыми; повтор - отдельной командой
        return ["сроки карточек из панели в Anki не перенеслись: " + linea(e if isinstance(e, AnkiError) else AnkiError("accion"),
                                                                             "Anki закрылась")]
    n = sum(map(len, grupos.values()))
    return [f"в Anki перенесены сроки карточек из панели: {n}"] if n else []


def delete_note(ctx, note_id: int, es: str) -> str | None:
    try:
        check_perfil(ctx, store.load(ctx), ctx.cfg.ANKI_TIMEOUT_S)
        ctx.anki.call("deleteNotes", ctx.cfg.ANKI_TIMEOUT_S, notes=[note_id])
    except AnkiError as e:
        _log(ctx, e)
        return f"удали слово {es} и в Anki"
    return None


def volver_a_builtin(vocab, datos, ctx) -> str:
    """Возврат в панель под замком: история и расписание из Anki (datos от precheck_switch) - в журнал и FSRS."""
    n = importar(vocab, datos, ctx, programar=True)
    return (f"из Anki перенесено слов: {n['palabras']}; карточек с историей ответов: {n['historia']}, "
            f"по интервалу Anki без истории: {n['aprox']}; записей Anki без оценки пропущено: {n['omitidas']}")


def cmd_repasar(ctx, args, _stdin):
    print(repasar(ctx, args.reenviar), file=ctx.out)
    return 0


def cmd_repaso(ctx, _args, _stdin):
    print(repaso(ctx), file=ctx.out)
    return 0


def cmd_actualizar(ctx, _args, _stdin):
    out = send_pending(ctx, siempre=True)
    d = store.load(ctx)
    if _anki(d):
        try:
            _al_diario(ctx, d, *_leer(ctx, d))
        except (AnkiError, *FORMA_RARA) as e:   # строку о сбое уже дала send_pending
            _log(ctx, e)
    print("\n".join(out or ["данные из Anki обновлены"]), file=ctx.out)
    return 0


# установка Anki и AnkiConnect по просьбе ученика; пути - швы для тестов
ADDON_ID = "2055492159"
ADDON_URL = "https://ankiweb.net/shared/download/" + ADDON_ID + "?v=2.1&p={p}"
if sys.platform == "win32":
    APPS = (os.path.expandvars(r"%LOCALAPPDATA%\Programs\Anki"), os.path.expandvars(r"%ProgramFiles%\Anki"))
    ADDONS = os.path.expandvars(r"%APPDATA%\Anki2\addons21")
    CURL = "curl"
else:
    APPS = ("/Applications/Anki.app", "~/Applications/Anki.app")
    ADDONS = "~/Library/Application Support/Anki2/addons21"
    CURL = "/usr/bin/curl"
BREWS = ("/opt/homebrew/bin/brew", "/usr/local/bin/brew")
RELEASE_API = "https://api.github.com/repos/ankitects/anki/releases/latest"   # apps.ankiweb.net отвечает не везде, GitHub - да
BREW_S = 540   # меньше 10 минут предела Bash в Claude Code: tutor успевает сказать свою строку
DMG_S = 480    # dmg около 220 МБ
MANUAL = "поставь Anki вручную по памятке «3. Anki» в папке Памятки и попроси снова"


def _app() -> Path | None:
    return next((p for p in map(Path, map(os.path.expanduser, APPS)) if p.is_dir()), None)


def _punto(app: Path) -> str:
    """Версия Anki 26.11 - точка 261100: AnkiWeb отдает ветку дополнения под нее; не прочиталась - 0, последняя ветка."""
    try:
        with open(app / "Contents/Info.plist", "rb") as f:
            v = plistlib.load(f)["CFBundleShortVersionString"].split(".")
        return "".join(f"{int(x):02d}" for x in (v + ["0", "0"])[:3])
    except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
        return "0"


def _bajar(url: str, dest: Path, limite: int = 120) -> bool:
    # системный curl, а не urllib: Python из uv не всегда видит сертификаты macOS
    try:
        return subprocess.run([CURL, "-fsSL", "-m", str(limite), "-o", str(dest), url],
                              capture_output=True, timeout=limite + 30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _run(cmd: list[str], limite: int = 120) -> bool:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=limite).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _dmg() -> bool:
    """Без Homebrew: dmg последнего выпуска с GitHub под процессор этого Mac, Anki.app копируется в Программы."""
    with tempfile.TemporaryDirectory() as t:
        rel, dmg, mnt = Path(t) / "r.json", Path(t) / "anki.dmg", Path(t) / "mnt"
        fin = "-mac-apple.dmg" if platform.machine() == "arm64" else "-mac-intel.dmg"
        try:
            url = next(a["browser_download_url"] for a in json.loads(rel.read_text(encoding="utf-8"))["assets"]
                       if a["name"].endswith(fin)) if _bajar(RELEASE_API, rel, 30) else None
        except (OSError, ValueError, KeyError, TypeError, StopIteration):
            url = None
        if not (url and _bajar(url, dmg, DMG_S)
                and _run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(dmg)])):
            return False
        try:
            for dest in map(Path, map(os.path.expanduser, APPS)):   # /Applications закрыта без прав админа - тогда ~/Applications
                with contextlib.suppress(OSError):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                if _run(["/usr/bin/ditto", str(mnt / "Anki.app"), str(dest)]):
                    return True
                shutil.rmtree(dest, ignore_errors=True)   # недописанная копия не должна выглядеть установленной
            return False
        finally:
            _run(["/usr/bin/hdiutil", "detach", str(mnt), "-force"])


def _addon(app: Path) -> None:
    base = Path(os.path.expanduser(ADDONS))
    with tempfile.TemporaryDirectory() as t:
        z = Path(t) / "a.zip"
        if not _bajar(ADDON_URL.format(p=_punto(app)), z):
            raise TutorError(INSTALL, "AnkiConnect не скачался с ankiweb.net: проверь интернет и попроси снова; "
                                      f"или поставь его в Anki сам: Инструменты - Дополнения - Получить дополнения, код {ADDON_ID}")
        tmp = Path(t) / ADDON_ID
        try:
            with zipfile.ZipFile(z) as zf:
                if any(n.startswith("/") or ".." in Path(n).parts for n in zf.namelist()) or "__init__.py" not in zf.namelist():
                    raise zipfile.BadZipFile
                zf.extractall(tmp)
        except zipfile.BadZipFile:
            raise TutorError(INSTALL, f"ankiweb.net прислал не дополнение: поставь AnkiConnect в Anki сам (код {ADDON_ID})") from None
        # meta.json как у установки из Anki: имя в списке дополнений вместо номера папки
        (tmp / "meta.json").write_text(json.dumps({"name": "AnkiConnect", "mod": int(time.time())}), encoding="utf-8")
        try:
            base.mkdir(parents=True, exist_ok=True)   # Anki еще не открывали - папки нет, Anki подхватит ее при первом запуске
            shutil.rmtree(base / ADDON_ID, ignore_errors=True)
            shutil.move(str(tmp), base / ADDON_ID)
        except OSError:
            raise TutorError(INSTALL, f"не удалось записать дополнение в папку Anki: поставь AnkiConnect в Anki сам, "
                                      f"Инструменты - Дополнения - Получить дополнения, код {ADDON_ID}") from None


def cmd_instalar(ctx, _args, _stdin):
    out, app = [], _app()
    if app:
        out.append("Anki уже стоит")
    else:
        brew = next((b for b in BREWS if os.access(b, os.X_OK)), None)
        if sys.platform == "win32":
            ok, como = _run(["winget", "install", "--id", "Anki.Anki", "-e", "--source", "winget", "--silent",
                             "--accept-source-agreements", "--accept-package-agreements"], BREW_S), "через winget"
        elif brew:
            ok, como = _run([brew, "install", "--cask", "anki"], BREW_S), "через Homebrew"
        else:
            ok, como = _dmg(), "с GitHub"
        app = _app()
        if not (ok and app):
            raise TutorError(INSTALL, f"Anki не поставилась {como}: проверь интернет и {MANUAL}")
        out.append(f"Anki скачана {como} и поставлена")
    if (Path(os.path.expanduser(ADDONS)) / ADDON_ID / "__init__.py").is_file():
        out.append("AnkiConnect уже стоит")
    else:
        _addon(app)
        out.append("AnkiConnect поставлен")
    out.append("перезапусти Anki, чтобы AnkiConnect заработал" if anki_corriendo() else "открой Anki")
    print("\n".join(out), file=ctx.out)
    return 0


def _setup(sub):
    g = sub.add_parser("anki").add_subparsers(dest="anki_cmd", required=True)
    g.add_parser("actualizar").set_defaults(_func=cmd_actualizar)
    g.add_parser("instalar").set_defaults(_func=cmd_instalar)
    g.add_parser("repaso").set_defaults(_func=cmd_repaso)
    r = g.add_parser("repasar")
    r.add_argument("--reenviar", action="store_true")
    r.set_defaults(_func=cmd_repasar)


cli.register("anki", _setup)
