"""Подделки для тестов: AnkiConnect без сети и посев данных ученика."""
import fcntl
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tutorlib import store
from tutorlib.anki import FIELDS, MODEL, AnkiError

PROHIBIDAS = ("sync", "updateModelTemplates", "updateModelStyling")


class FakeAnki:
    def __init__(self):
        self.perfil = "Usuario 1"
        self.modo = None
        self.cerrar_tras = None
        self.lock: Path | None = None
        self.mazos = {"Default", "Espanol"}
        self.modelos = {MODEL: list(FIELDS)}
        self.notas: dict[int, dict] = {}
        self.tarjetas: list[dict] = []
        self.respuestas: dict = {}
        self.errores: dict = {}
        self.calls: list[tuple[dict, float]] = []
        self._next = 1000

    # помощники
    def acciones(self) -> list[str]:
        return [c["action"] for c, _ in self.calls]

    def params(self, accion) -> dict:
        return next(c["params"] for c, _ in reversed(self.calls) if c["action"] == accion)

    def add_nota(self, fields, mazo="Espanol") -> int:
        nid = self._next
        self._next += 1
        full = {f: "" for f in FIELDS} | dict(fields)
        self.notas[nid] = {"modelo": MODEL, "mazo": mazo, "fields": full, "tags": []}
        self.tarjetas.append({"id": nid * 10, "nota": nid, "mazo": mazo, "due": False,
                              "suspended": False, "buried": False})
        return nid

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
            if t.startswith("es:") and (n is None or n["fields"].get("es") != t[3:]):
                return False
        return True

    def _find_cards(self, query):
        terms = list(self._terms(query))
        out = []
        for c in self.tarjetas:
            if any(t.startswith("deck:") and c["mazo"] != t[5:] for t in terms):
                continue
            if ("is:due" in terms and not c["due"]) or ("-is:suspended" in terms and c["suspended"]) \
                    or ("-is:buried" in terms and c["buried"]):
                continue
            if not self._match_note(c.get("nota"), [t for t in terms if t.startswith(("note:", "es:"))]):
                continue
            out.append(c["id"])
        return sorted(out)

    def _find_notes(self, query):
        terms = list(self._terms(query))
        return sorted(nid for nid, n in self.notas.items() if self._match_note(nid, terms)
                      and not any(t.startswith("deck:") and n["mazo"] != t[5:] for t in terms))

    def __call__(self, payload: dict, timeout: float) -> dict:
        self.calls.append((payload, timeout))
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
        if a in self.respuestas:
            return {"result": self.respuestas[a], "error": None}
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
            return {}
        if a == "modelFieldNames":
            return list(self.modelos[p["modelName"]])
        if a == "addNote":
            n = p["note"]
            if any(x["modelo"] == n["modelName"] and x["fields"].get("es") == n["fields"].get("es")
                   for x in self.notas.values()):
                raise ValueError("cannot create note because it is a duplicate")
            nid = self.add_nota(n["fields"], n["deckName"])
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
                    "fields": {k: {"value": v, "order": i} for i, (k, v) in enumerate(n["fields"].items())}})
            return out
        if a == "deleteNotes":
            for nid in p["notes"]:
                self.notas.pop(nid, None)
            self.tarjetas = [c for c in self.tarjetas if c.get("nota") not in p["notes"]]
            return None
        if a == "guiDeckReview":
            return True
        raise ValueError(f"unsupported action {a}")


def sembrar(ctx, palabras=(), **perfil) -> list[int]:
    base = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)

    def mutate(d):
        d.state["perfil"].update(perfil)
        ids = []
        for w in palabras:
            pid = d.vocab["next_id"]
            card = {"id": pid, "es": w if isinstance(w, str) else w["es"], "ru": ["перевод"], "ejemplos": [],
                    "fuente": "clase 2026-12-11", "tags": [],
                    "t": (base + timedelta(seconds=pid)).strftime("%Y-%m-%dT%H:%M:%SZ"), "clase_id": None,
                    "fsrs": None, "dir": "es_ru", "primer_repaso": None, "anki_id": None, "anki_borrada": False}
            if isinstance(w, dict):
                card.update(w)
            d.vocab["palabras"].append(card)
            d.vocab["next_id"] = pid + 1
            ids.append(pid)
        return ids
    return store.write_cycle(ctx, mutate)[0]
