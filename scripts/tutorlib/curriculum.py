"""Общий справочник тем: загрузка, старые id и поиск (дизайн 5.3)."""
import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from tutorlib.textin import search_key

LEVELS = ("A1", "A2", "B1", "B2")
TIPOS = ("tiempo", "gramatica", "contraste", "funcion", "lectura")
RAIZ_DESDE = 5   # русские слова длиннее этого теряют окончание при поиске
RAIZ_QUITA = 3   # сколько букв окончания отбрасывается
RAIZ_MIN = 4     # основа не короче этого
SUBSTR_MIN = 3   # подстрока короче трех букв не совпадение: «ya» не находит «haya»
SERVICIO_MAX = 3  # слова не длиннее этого (con, en, el) одни не дают совпадения
SC_TODAS = 2    # база оценки, когда нашлись все слова запроса (0 и 1 - имя целиком и его начало)


@dataclass(frozen=True)
class Tema:
    id: str
    es: str
    ru: str
    nivel: str
    tipo: str
    suma: str
    alias: tuple[str, ...] = ()
    requiere: tuple[str, ...] = ()
    ru_trampas: str | None = None
    deprecated: bool = False
    reemplazo: str | None = None


def load(path: Path) -> dict[str, Tema]:
    out = {}
    for fila in json.loads(Path(path).read_text(encoding="utf-8")):
        raw = dict(fila)
        raw.pop("fuente", None)   # заметка об источнике для человека, код ее не читает
        for k in ("alias", "requiere"):
            raw[k] = tuple(raw.get(k, ()))
        t = Tema(**raw)  # неизвестный ключ - TypeError: опечатка не проходит тихо
        if t.tipo not in TIPOS or t.nivel not in LEVELS:
            raise ValueError(f"{t.id}: tipo {t.tipo} или nivel {t.nivel} вне списка")
        out[t.id] = t
    return out


def vivos(cur: dict[str, Tema], nivel: str | None = None, tipo: str | None = None) -> list[Tema]:
    return [t for t in cur.values() if not t.deprecated and nivel in (None, t.nivel) and tipo in (None, t.tipo)]


def resolve(cur: dict[str, Tema], tid: str) -> str | None:
    if tid not in cur:
        tid = tid.strip().casefold()   # «Presente » от модели - та же тема
    seen = set()
    while tid in cur and tid not in seen:
        seen.add(tid)
        t = cur[tid]
        if not t.deprecated:
            return tid
        tid = t.reemplazo
    return None


def canonical(cur: dict[str, Tema], tid: str) -> str:
    """Живой id темы справочника; личный и неизвестный id остаются как есть."""
    return resolve(cur, tid) or tid


def _fold(s: str) -> str:
    """Без ударений, пунктуации и подчеркиваний: «¿por qué?», «Ser, estar» и id ищутся как слова."""
    s = unicodedata.normalize("NFD", search_key(s))
    s = "".join(" " if c == "_" or unicodedata.category(c)[0] in "PS" else c for c in s if not unicodedata.combining(c))
    return " ".join(s.split())


def _raiz(w: str) -> str:
    # падежи: «артиклей» находит «артикли», «условного» - «условное»
    return w[:max(RAIZ_MIN, len(w) - RAIZ_QUITA)] if len(w) > RAIZ_DESDE and "а" <= w[0] <= "я" else w


def _palabra(w: str, ns: list[str]) -> int | None:
    """0 - целое слово, 1 - начало слова или общая основа, 2 - подстрока (не короче SUBSTR_MIN букв)."""
    if w in ns:
        return 0
    r = _raiz(w)
    if any(x.startswith(r) for x in ns):
        return 1
    return 2 if len(w) >= SUBSTR_MIN and any(w in x for x in ns) else None


def _score(names, q: str, parcial: bool = False) -> int | None:
    """Меньше - лучше: 0 точное имя, 1 начало имени, 2-4 все слова запроса; parcial - минус длина найденных слов."""
    best, qs = None, list(dict.fromkeys(q.split()))   # повтор слова не удваивает вес
    for name in names:
        n = _fold(name)
        ps = [_palabra(w, n.split()) for w in qs]
        if parcial:
            hay = [len(w) for w, x in zip(qs, ps, strict=True) if x is not None]
            # длинное слово весомее («прошедшее» против «время»); одни служебные con, en, el - не совпадение
            sc = -sum(hay) if hay and max(hay) > SERVICIO_MAX else None
        else:
            sc = 0 if n == q else 1 if n.startswith(q) else None if None in ps else SC_TODAS + max(ps)
        if sc is not None and (best is None or sc < best):
            best = sc
    return best


def buscar(cur: dict[str, Tema], personales: dict, text: str, limit: int) -> list[str]:
    q = _fold(text)
    if not q:
        return []
    for parcial in (False, True):  # все слова запроса; если пусто - любое («ser vs estar», «прошедшее время»)
        found = []
        for k, t in enumerate(cur.values()):
            if not t.deprecated:
                sc = _score((t.id, t.es, t.ru, *t.alias), q, parcial)
                if sc is not None:
                    found.append((sc, 0, k, t.id))
        for k, (pid, p) in enumerate(personales.items()):
            sc = _score([x for x in (p.get("es"), p.get("ru")) if x], q, parcial)
            if sc is not None:
                found.append((sc, 1, k, pid))
        if found:
            break
    return [x[3] for x in sorted(found)[:limit]]
