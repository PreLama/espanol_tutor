"""Общий справочник тем: загрузка, старые id и поиск (дизайн 5.3)."""
import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from tutorlib.textin import search_key


@dataclass(frozen=True)
class Tema:
    id: str
    es: str
    ru: str
    nivel: str
    tipo: str
    suma: str
    fuente: str
    alias: tuple[str, ...] = ()
    requiere: tuple[str, ...] = ()
    ru_trampas: str | None = None
    deprecated: bool = False
    reemplazo: str | None = None


def load(path: Path) -> dict[str, Tema]:
    out = {}
    for raw in json.loads(Path(path).read_text(encoding="utf-8")):
        raw = dict(raw)
        for k in ("alias", "requiere"):
            raw[k] = tuple(raw.get(k, ()))
        t = Tema(**raw)  # неизвестный ключ - TypeError: опечатка не проходит тихо
        out[t.id] = t
    return out


def resolve(cur: dict[str, Tema], tid: str) -> str | None:
    seen = set()
    while tid in cur and tid not in seen:
        seen.add(tid)
        t = cur[tid]
        if not t.deprecated:
            return tid
        tid = t.reemplazo
    return None


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFD", search_key(s))
    return "".join(c for c in s if not unicodedata.combining(c))


def _score(names, q: str) -> int | None:
    best = None
    for name in names:
        n = _fold(name)
        sc = 0 if n == q else 1 if n.startswith(q) else 2 if all(w in n for w in q.split()) else None
        if sc is not None and (best is None or sc < best):
            best = sc
    return best


def buscar(cur: dict[str, Tema], personales: dict, text: str, limit: int) -> list[str]:
    q = _fold(text)
    if not q.split():
        return []
    found = []
    for k, t in enumerate(cur.values()):
        if not t.deprecated:
            sc = _score((t.es, t.ru, *t.alias), q)
            if sc is not None:
                found.append((sc, 0, k, t.id))
    for k, (pid, p) in enumerate(personales.items()):
        sc = _score([x for x in (p.get("es"), p.get("ru")) if x], q)
        if sc is not None:
            found.append((sc, 1, k, pid))
    return [x[3] for x in sorted(found)[:limit]]
