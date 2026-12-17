"""Подделки для тестов: AnkiConnect без сети и посев данных ученика."""
import fcntl
import json
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tutorlib import store, vocab
from tutorlib.anki import FIELDS, FIELDS_FORMA, MODEL, MODEL_FORMA, PROD, AnkiError, en_mazo
from conftest import REPO


PROHIBIDAS = ("sync", "updateModelTemplates", "updateModelStyling")


class FakeAnki:
    def __init__(self):
        self.perfil = "Usuario 1"
        self.modo = None
        self.cerrar_tras = None
        self.lock: Path | None = None
        self.mazos = {"Default", "Espanol"}
        self.modelos = {MODEL: [*FIELDS, PROD], MODEL_FORMA: list(FIELDS_FORMA)}
        self.plantillas = {MODEL: ["es-ru", "ru-es"], MODEL_FORMA: ["forma"]}   # имена в порядке ord
        self.notas: dict[int, dict] = {}
        self.tarjetas: list[dict] = []
        self.errores: dict = {}
        self.calls: list[tuple[dict, float]] = []
        self.url: str | None = None   # адрес последнего вызова
        self._next = 1000

    # помощники
    def acciones(self) -> list[str]:
        return [c["action"] for c, _ in self.calls]

    def params(self, accion) -> dict:
        return next(c["params"] for c, _ in reversed(self.calls) if c["action"] == accion)

    def add_nota(self, fields, mazo="Espanol", modelo=MODEL) -> int:
        nid = self._next
        self._next += 1
        nombres = self.modelos.get(modelo) or (FIELDS_FORMA if modelo == MODEL_FORMA else FIELDS)
        full = {f: "" for f in nombres} | dict(fields)
        self.notas[nid] = {"modelo": modelo, "mazo": mazo, "fields": full, "tags": []}
        self.tarjetas.append({"id": nid * 10, "nota": nid, "ord": 0, "mazo": mazo, "due": False,
                              "suspended": False, "buried": False, "lapses": 0, "interval": 0, "reviews": []})
        self._generar(nid)
        return nid

    def _generar(self, nid) -> None:
        """Как Anki: карточка ru-es появляется, когда у заметки заполнено prod и у типа есть шаблон ru-es."""
        n = self.notas[nid]
        if n["modelo"] == MODEL and "ru-es" in self.plantillas.get(MODEL, []) and n["fields"].get(PROD) \
                and not any(c.get("nota") == nid and c.get("ord") == 1 for c in self.tarjetas):
            self.tarjetas.append({"id": nid * 10 + 1, "nota": nid, "ord": 1, "mazo": n["mazo"], "due": False,
                                  "suspended": False, "buried": False, "lapses": 0, "interval": 0, "reviews": []})

    # поиск
    @staticmethod
    def _terms(query: str):
        for quoted, bare in re.findall(r'"((?:[^"\\]|\\.)*)"|(\S+)', query):
            yield re.sub(r"\\(.)", r"\1", quoted or bare)

    def _match_note(self, nid, terms) -> bool:
        n = self.notas.get(nid)
        for t in terms:
            if t.startswith("note:") and (n is None or n["modelo"] != t[5:]):
                return False
            for k in ("es:", "clave:"):
                if t.startswith(k) and (n is None or n["fields"].get(k[:-1]) != t[len(k):]):
                    return False
        return True

    def _find_cards(self, query):
        terms = list(self._terms(query))
        out = []
        for c in self.tarjetas:
            if any(t.startswith("deck:") and not en_mazo(c["mazo"], t[5:]) for t in terms):
                continue
            if ("is:due" in terms and not c["due"]) or ("-is:suspended" in terms and c["suspended"]) \
                    or ("-is:buried" in terms and c["buried"]):
                continue
            if not self._match_note(c.get("nota"), [t for t in terms if t.startswith(("note:", "es:", "clave:"))]):
                continue
            out.append(c["id"])
        return sorted(out)

    def _find_notes(self, query):
        terms = list(self._terms(query))
        return sorted(nid for nid, n in self.notas.items() if self._match_note(nid, terms)
                      and not any(t.startswith("deck:") and not en_mazo(n["mazo"], t[5:]) for t in terms))

    def __call__(self, payload: dict, timeout: float, url: str | None = None) -> dict:
        self.calls.append((payload, timeout))
        self.url = url
        if self.lock is not None and self.lock.exists():
            fd = os.open(self.lock, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            except BlockingIOError:
                raise AssertionError("вызов Anki под замком") from None
            finally:
                os.close(fd)
        a, p = payload["action"], payload.get("params", {})
        if a in PROHIBIDAS:
            raise AssertionError(f"запрещенный вызов Anki: {a}")
        if self.modo in ("cerrado", "timeout"):
            raise AnkiError(self.modo)
        if self.modo == "permiso":
            if a == "requestPermission":
                return {"result": {"permission": "denied"}, "error": None}
            raise AnkiError("permiso")
        if self.modo == "clave":
            if a == "requestPermission":
                return {"result": {"permission": "granted", "requireApikey": True, "version": 6}, "error": None}
            return {"result": None, "error": "valid api key must be provided"}
        if a in self.errores:
            return {"result": None, "error": self.errores[a]}
        try:
            return {"result": self._accion(a, p), "error": None}
        except ValueError as e:
            return {"result": None, "error": str(e)}

    def _accion(self, a, p):
        if a == "requestPermission":
            return {"permission": "granted", "requireApikey": False, "version": 6}
        if a == "getActiveProfile":
            return "Otro" if self.modo == "perfil_ajeno" else self.perfil
        if a == "deckNames":
            return sorted(self.mazos)
        if a == "createDeck":
            self.mazos.add(p["deck"])
            return 1
        if a == "modelNames":
            return sorted(self.modelos)
        if a == "createModel":
            self.modelos[p["modelName"]] = list(p["inOrderFields"])
            self.plantillas[p["modelName"]] = [x["Name"] for x in p["cardTemplates"]]
            return {}
        if a == "modelTemplates":
            return {x: {"Front": "", "Back": ""} for x in self.plantillas[p["modelName"]]}
        if a == "modelFieldAdd":
            assert p["fieldName"] not in self.modelos[p["modelName"]]
            self.modelos[p["modelName"]].insert(p["index"], p["fieldName"])
            for n in self.notas.values():
                if n["modelo"] == p["modelName"]:
                    n["fields"][p["fieldName"]] = ""
            return None
        if a == "modelTemplateAdd":
            assert p["template"]["Name"] not in self.plantillas[p["modelName"]]
            self.plantillas[p["modelName"]].append(p["template"]["Name"])
            for nid in list(self.notas):
                self._generar(nid)
            return None
        if a == "setDueDate":   # строка дней как в Anki: «N» или «N!»
            assert isinstance(p["days"], str)
            for c in self.tarjetas:
                if c["id"] in p["cards"]:
                    c["dias"] = p["days"]
            return True
        if a == "modelFieldNames":
            return list(self.modelos[p["modelName"]])
        if a == "addNote":
            n = p["note"]
            primero = self.modelos[n["modelName"]][0]   # Anki ищет дубли по первому полю типа
            if any(x["modelo"] == n["modelName"] and x["fields"].get(primero) == n["fields"].get(primero)
                   for x in self.notas.values()):
                raise ValueError("cannot create note because it is a duplicate")
            nid = self.add_nota(n["fields"], n["deckName"], n["modelName"])
            self.notas[nid].update(modelo=n["modelName"], tags=list(n.get("tags", [])))
            if self.cerrar_tras is not None:
                self.cerrar_tras -= 1
                if self.cerrar_tras <= 0:
                    self.modo, self.cerrar_tras = "cerrado", None
            return nid
        if a == "findNotes":
            return self._find_notes(p["query"])
        if a == "findCards":
            return self._find_cards(p["query"])
        if a == "notesInfo":
            out = []
            for nid in p["notes"]:
                n = self.notas.get(nid)
                out.append({} if n is None else {
                    "noteId": nid, "modelName": n["modelo"], "tags": n["tags"],
                    "cards": [c["id"] for c in self.tarjetas if c.get("nota") == nid],
                    "fields": {k: {"value": v, "order": i} for i, (k, v) in enumerate(n["fields"].items())}})
            return out
        if a == "deleteNotes":
            for nid in p["notes"]:
                self.notas.pop(nid, None)
            self.tarjetas = [c for c in self.tarjetas if c.get("nota") not in p["notes"]]
            return None
        if a == "guiDeckReview":
            return True
        if a == "cardsInfo":
            por_id = {c["id"]: c for c in self.tarjetas}
            return [{} if i not in por_id else {"cardId": i, "note": por_id[i]["nota"], "deckName": por_id[i]["mazo"],
                                                 "lapses": por_id[i]["lapses"], "interval": por_id[i]["interval"],
                                                 "ord": por_id[i].get("ord", 0)} for i in p["cards"]]
        if a == "getReviewsOfCards":   # ключи - строки, id - момент ответа в мс
            return {str(c["id"]): c["reviews"] for c in self.tarjetas if c["id"] in p["cards"]}
        if a == "changeDeck":
            self.mazos.add(p["deck"])
            for c in self.tarjetas:
                if c["id"] in p["cards"]:
                    c["mazo"] = p["deck"]
                    self.notas[c["nota"]]["mazo"] = p["deck"]
            return None
        if a == "updateNoteFields":
            self.notas[p["note"]["id"]]["fields"].update(p["note"]["fields"])
            self._generar(p["note"]["id"])
            return None
        if a in ("addTags", "removeTags"):
            assert isinstance(p["tags"], str)
            for nid in p["notes"]:
                t = self.notas[nid]["tags"]
                for x in p["tags"].split():
                    if a == "addTags" and x not in t:
                        t.append(x)
                    elif a == "removeTags" and x in t:
                        t.remove(x)
            return None
        raise ValueError(f"unsupported action {a}")


def sembrar(ctx, palabras=(), **perfil) -> list[int]:
    base = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)

    def mutate(d):
        d.state["perfil"].update(perfil)
        ids = []
        for w in palabras:
            extra = {"es": w} if isinstance(w, str) else w
            # схема записи - из add_or_merge; на пустом словаре, чтобы устаревшие пары el/un не склеились
            nuevo = {"palabras": [], "next_id": d.vocab["next_id"]}
            card = vocab.add_or_merge(nuevo, {"es": extra["es"], "ru": ["перевод"]}, "", "clase 2026-12-11", None)
            d.vocab["palabras"].append(card)
            d.vocab["next_id"] = nuevo["next_id"]
            card["t"] = (base + timedelta(seconds=card["id"])).strftime("%Y-%m-%dT%H:%M:%SZ")
            card.update(extra)
            ids.append(card["id"])
        return ids
    return store.write_cycle(ctx, mutate)[0]


# --- поддельный uv и помощники shell-тестов (задача 18) ---

_FAKE_UV = """#!{exe}
import json, os, signal, sys, time
MODE, CODE, MISS, OUT, DELAY = {mode!r}, {code!r}, {miss!r}, {out!r}, {delay!r}
argv = sys.argv[1:]
def log(stdin):
    with open({log!r}, "a", encoding="utf-8") as f:
        f.write(json.dumps({{"argv": argv, "http_timeout": os.environ.get("UV_HTTP_TIMEOUT"), "stdin": stdin, "tz": os.environ.get("TZ"), "conv": os.environ.get("MSYS2_ARG_CONV_EXCL")}}) + "\\n")
def salir(c):
    sys.stdout.flush()
    if c > 128:
        try:
            signal.signal(c - 128, signal.SIG_DFL)
        except (OSError, ValueError):   # SIGKILL и SIGSTOP обработчик не меняют
            pass
        os.kill(os.getpid(), c - 128)
    sys.exit(c)
if MODE == "no_net" or (MODE == "cache_miss" and "--offline" in argv):
    log(None)
    sys.stderr.write("error: Failed to fetch: fsrs==6.3.4 (offline)\\n")
    salir(MISS)
if MODE == "garbage":
    log(sys.stdin.read())
    sys.stdout.write("garbage {{not json")
    salir(0)
if MODE == "slow":
    log(None)
    time.sleep(DELAY)
    sys.stdin.read()
else:
    log(sys.stdin.read())
sys.stdout.write(OUT)
salir(CODE)
"""


def fake_uv(dir: Path, mode: str, *, code: int = 0, miss_code: int = 2, out: str = "", delay: float = 8.0) -> Path:
    assert mode in ("ok", "cache_miss", "garbage", "slow", "no_net"), mode
    dir.mkdir(parents=True, exist_ok=True)
    uv = dir / "uv"
    uv.write_text(_FAKE_UV.format(exe=sys.executable, mode=mode, code=code, miss=miss_code, out=out,
                                  delay=delay, log=str(dir / "uv.log")), encoding="utf-8")
    uv.chmod(0o755)
    return uv


def uv_calls(dir: Path) -> list[dict]:
    log = dir / "uv.log"
    if not log.exists():
        return []
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x]


def copy_plugin(tmp: Path) -> tuple[Path, Path]:
    root, brew = tmp / "Plugin Root", tmp / "brew"
    root.mkdir(parents=True)
    for d in ("bin", "hooks", "rules"):
        if (REPO / d).is_dir():
            shutil.copytree(REPO / d, root / d)
    t = root / "bin/tutor"
    if t.exists():
        txt = t.read_text(encoding="utf-8")
        assert txt.count("/opt/homebrew/bin/uv") == 1
        t.write_text(txt.replace("/opt/homebrew/bin/uv", str(brew / "uv")), encoding="utf-8")
    return root, brew


def shell_env(tmp: Path, *path_dirs: Path) -> dict[str, str]:
    home = tmp / "home"
    home.mkdir(parents=True, exist_ok=True)
    return {"HOME": str(home), "PATH": ":".join([*map(str, path_dirs), "/usr/bin", "/bin"]), "LANG": "en_US.UTF-8"}
