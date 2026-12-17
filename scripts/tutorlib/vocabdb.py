"""Словарь в SQLite (.tutor/vocab.db): чтение в прежний словарь {palabras, repasos, next_id} и запись разницы."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Callable

from tutorlib.ctx import Config


def _dos_tarjetas(v: dict) -> None:
    """Схема 2: у слова узнавание (fsrs) и произведение (fsrs_prod), dir уходит; у формы прежнее состояние - произведение.

    RU-ES открыта, если узнавание прочное и проверено в разные дни (как memoria.abre_prod); старые строки журнала не меняются."""
    # shortcut: день строки - по UTC (пояса у шага нет); у слова без строк решает одна стабильность
    dias: dict[int, set] = {}
    for r in v["repasos"]:
        if r.get("r") in ("ok", "pista", "fallo", "facil"):
            dias.setdefault(r.get("palabra"), set()).add(str(r.get("t"))[:10])
    for p in v["palabras"]:
        p.pop("dir", None)
        if p.get("forma"):
            p["fsrs_prod"], p["fsrs"], p["prod_abierta"] = p.get("fsrs"), None, True
        else:
            s = (p.get("fsrs") or {}).get("stability") if isinstance(p.get("fsrs"), dict) else None
            p["fsrs_prod"] = None
            n = len(dias.get(p["id"], ())) if p.get("id") in dias else Config.PROD_ABRE_DIAS
            p["prod_abierta"] = isinstance(s, (int, float)) and s >= Config.PROD_ABRE_S and n >= Config.PROD_ABRE_DIAS
        p.setdefault("etiquetas", [])
        p.setdefault("suspendida", False)


# шаг i переводит словарь со схемы i + 1 на i + 2; шаги идут в памяти при чтении, запись сохраняет результат
PASOS: list[Callable[[dict], None]] = [_dos_tarjetas]
SCHEMA = 1 + len(PASOS)
CLAVES = ("palabras", "repasos", "next_id")
TABLAS = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS palabras(id INTEGER PRIMARY KEY, datos TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS repasos(n INTEGER PRIMARY KEY, palabra INTEGER, t TEXT, datos TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS repasos_palabra ON repasos(palabra);
CREATE VIRTUAL TABLE IF NOT EXISTS buscar USING fts5(es, ru, ejemplos, tokenize='unicode61 remove_diacritics 2');
"""


def _txt(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def _con(path: Path) -> sqlite3.Connection:
    # mode=rw, а не ro: читатель без права записи не откатит горячий журнал после обрыва и отказывал бы до следующей записи; файл не создается
    # журнал по умолчанию (DELETE), не WAL: рядом с данными не остается -wal и -shm, писатели и так идут по одному под .tutor/lock
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=rw", uri=True, isolation_level=None)


def subir(vocab: dict, desde: int) -> dict:
    for paso in PASOS[desde - 1:]:
        paso(vocab)
    return vocab


def leer(path: Path, ids: list[int] | None = None) -> tuple[dict, dict]:
    """Словарь и previo для escribir; одна транзакция чтения: писатель не вклинится между таблицами.

    ids - частичная загрузка (сервер панели): только эти слова и их повторы; escribir с таким previo трогает только их
    и только дописывает журнал. Схема старше SCHEMA частично не читается: шаги PASOS идут по всему словарю."""
    with closing(_con(path)) as con:
        con.execute("BEGIN")
        meta = dict(con.execute("SELECT k, v FROM meta"))
        if ids is None:
            filas = dict(con.execute("SELECT id, datos FROM palabras ORDER BY id"))
            reps = [t for (t,) in con.execute("SELECT datos FROM repasos ORDER BY n")]
        else:
            q = ",".join("?" * len(ids))
            filas = dict(con.execute(f"SELECT id, datos FROM palabras WHERE id IN ({q}) ORDER BY id", ids))
            reps = [t for (t,) in con.execute(f"SELECT datos FROM repasos WHERE palabra IN ({q}) ORDER BY n", ids)]
        con.execute("COMMIT")
    schema = int(meta["schema"])
    if ids is not None and schema < SCHEMA:
        raise ValueError("parcial: schema")   # write_cycle сначала смотрит esquema; новее SCHEMA - отказ NEWER в store
    # один разбор склеенного массива вчетверо быстрее разбора по строке
    vocab = {"palabras": json.loads("[" + ",".join(filas.values()) + "]"), "repasos": json.loads("[" + ",".join(reps) + "]"),
             "next_id": int(meta["next_id"]), **json.loads(meta.get("resto", "{}"))}
    previo = {"filas": filas, "n": len(reps), "next_id": vocab["next_id"], "resto": meta.get("resto", "{}"), "schema": schema,
              "parcial": ids is not None}
    return (subir(vocab, schema) if schema < SCHEMA else vocab), previo


def _buscar(p: dict) -> tuple[str, str, str]:
    def plano(x) -> str:
        s = " ; ".join(map(str, x)) if isinstance(x, list) else str(x or "")
        return s.replace("\u0451", "е").replace("\u0401", "Е")   # unicode61 не сворачивает русскую «йо» в «е»
    return plano(p.get("es")), plano(p.get("ru")), plano(p.get("ejemplos"))


def escribir(path: Path, vocab: dict, previo: dict | None) -> int:
    """Пишет разницу с previo одной транзакцией; previo None - пустая база. Возвращает число записанных и удаленных слов."""
    filas = {}
    for p in vocab["palabras"]:
        i = p.get("id") if isinstance(p, dict) else None
        if type(i) is not int or i in filas:   # слово без id или повтор id потерялось бы в базе
            raise ValueError("palabras: id")
        filas[i] = _txt(p)
    viejas = previo["filas"] if previo else {}
    n0 = previo["n"] if previo else 0
    reps = vocab["repasos"]
    if previo and previo.get("parcial") and (len(reps) < n0 or any(i not in viejas for i in filas)):
        # частичная загрузка не видит остальных слов и строк: новый id затер бы чужую строку, короткий журнал стер бы таблицу
        raise ValueError("parcial: solo se anade")
    poner = [i for i, t in filas.items() if viejas.get(i) != t]
    quitar = [(i,) for i in viejas if i not in filas]   # частичная загрузка: удаляются только прочитанные id
    # shortcut: журнал только дописывается (правок старых повторов в коде нет), поэтому сравнивается длина, а не содержимое; правка старых строк - сравнивать префикс
    rehacer = len(reps) < n0
    nuevos = reps if rehacer else reps[n0:]
    resto = _txt({k: v for k, v in vocab.items() if k not in CLAVES})
    meta = [("next_id", str(vocab["next_id"]))] if not previo or previo["next_id"] != vocab["next_id"] else []
    meta += [("resto", resto)] if not previo or previo["resto"] != resto else []
    meta += [("schema", str(SCHEMA))] if not previo or previo["schema"] != SCHEMA else []
    if not (poner or quitar or nuevos or rehacer or meta):
        return 0
    por_id = {p["id"]: p for p in vocab["palabras"]} if poner else {}
    with closing(_con(path)) as con:   # закрытие без COMMIT откатывает транзакцию
        con.execute("BEGIN IMMEDIATE")
        if not previo or previo["schema"] != SCHEMA:   # новые таблицы шага доходят и до прежней базы
            for sql in TABLAS.split(";"):
                if sql.strip():
                    con.execute(sql)
        con.executemany("INSERT OR REPLACE INTO palabras(id, datos) VALUES (?, ?)", [(i, filas[i]) for i in poner])
        con.executemany("DELETE FROM palabras WHERE id = ?", quitar)
        con.executemany("DELETE FROM buscar WHERE rowid = ?", [(i,) for i in poner] + quitar)
        con.executemany("INSERT INTO buscar(rowid, es, ru, ejemplos) VALUES (?, ?, ?, ?)", [(i, *_buscar(por_id[i])) for i in poner])
        if rehacer:
            con.execute("DELETE FROM repasos")
        con.executemany("INSERT INTO repasos(palabra, t, datos) VALUES (?, ?, ?)",
                        [(r.get("palabra"), r.get("t"), _txt(r)) for r in nuevos])
        con.executemany("INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)", meta)
        con.execute("COMMIT")
    return len(poner) + len(quitar)


def esquema(path: Path) -> int:
    with closing(_con(path)) as con:
        return int(con.execute("SELECT v FROM meta WHERE k = 'schema'").fetchone()[0])


def copiar(path: Path, dest: Path) -> None:
    with closing(_con(path)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
