"""Поиск по словарю: свободный текст через FTS5 и фильтры (панель - GET /api/palabras, CLI vocab buscar и para_ejercicio).

Запрос - слова через пробел: текст ищется по началу слов в es, ru и примерах без учета ударений и «йо»;
фильтры tag:verbo et:marcha3 campo:5 nivel:a2 es:debil tarjeta:prod orden:debil (одинаковые ключи - все сразу).
"""
from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path
from typing import Callable

from tutorlib import dias, lexico, memoria, textin, vocabdb

ESTADOS = {"nueva": "новое", "aprendiendo": "учится", "madura": "прочное", "debil": "слабое",
           "sanguijuela": "пиявка", "pausa": "на паузе", "hoy": "сегодня в повторе"}
FILTROS = ("tag", "et", "campo", "nivel", "es", "tarjeta", "orden")
ORDEN = ("id", "debil")
LIMITE = 100
_POR_LOG = ("debil", "sanguijuela")   # нужны строки журнала


def analizar(q: str) -> tuple[list[str], dict[str, list]]:
    """Текст и фильтры запроса; неверный фильтр - textin.Invalid с русской строкой."""
    texto, f = [], {k: [] for k in FILTROS}
    q = "".join(ch for ch in (q or "") if ch.isprintable() or ch.isspace())   # NUL и прочие управляющие ломают FTS5: 500 в панели
    for tok in q.split():
        k, sep, v = tok.partition(":")
        k = k.casefold()
        if not sep or k not in FILTROS:
            texto.append(tok)
            continue
        v = v.strip()
        if k == "tag":
            if v not in lexico.CERRADAS:
                raise textin.Invalid(f"tag:{v} - такого тега нет, есть: {', '.join(lexico.CERRADAS)}")
        elif k == "et":
            v = lexico.etiqueta(v)
        elif k == "campo":
            if not (v.isdigit() and lexico.es_campo(int(v))):
                raise textin.Invalid(f"campo:{v} - номер темы 1-{len(lexico.CAMPOS)}")
            v = int(v)
        elif k == "nivel":
            v = "nivel_" + v.casefold().removeprefix("nivel_")
            if v not in lexico.NIVELES:
                raise textin.Invalid(f"nivel:{v} - уровни a1, a2, b1, b2")
        elif k == "es":
            v = {"pausa": "pausa", "en_pausa": "pausa"}.get(v, v)
            if v not in ESTADOS:
                raise textin.Invalid(f"es:{v} - состояния: {', '.join(ESTADOS)}")
        elif k == "tarjeta" and v not in memoria.CAMPO:
            raise textin.Invalid(f"tarjeta:{v} - карточки rec, prod и gen")
        elif k == "orden" and v not in ORDEN:
            raise textin.Invalid(f"orden:{v} - порядок id или debil")
        f[k].append(v)
    return texto, f


def _fts(texto: list[str]) -> str | None:
    """Каждое слово - фраза в кавычках с поиском по началу: знаки FTS5 (-, :, AND) в тексте ученика не синтаксис."""
    out = []
    for t in texto:
        t = t.replace("ё", "е").replace("Ё", "Е")
        if any(c.isalnum() for c in t):
            out.append('"' + t.replace('"', '""') + '"*')
    return " ".join(out) or None


def _sql(texto: list[str], f: dict) -> tuple[str, list]:
    w, a = [], []
    if (m := _fts(texto)) is not None:
        w.append("p.id IN (SELECT rowid FROM buscar WHERE buscar MATCH ?)")
        a.append(m)
    for t in f["tag"] + f["nivel"]:
        w.append("EXISTS (SELECT 1 FROM json_each(p.datos, '$.tags') WHERE value = ?)")
        a.append(t)
    for e in f["et"]:   # тег и его подуровни: marcha3 находит marcha3::u5
        w.append("EXISTS (SELECT 1 FROM json_each(p.datos, '$.etiquetas') WHERE value = ? OR substr(value, 1, ?) = ?)")
        a += [e, len(e) + 2, e + "::"]
    for c in f["campo"]:
        w.append("json_type(p.datos, '$.campo') = 'integer' AND json_extract(p.datos, '$.campo') = ?")
        a.append(c)
    for t in f["tarjeta"]:
        abierta = "(json_extract(p.datos, '$.forma') IS NOT NULL OR json_extract(p.datos, '$.prod_abierta') = 1)"
        w.append(abierta if t == "prod" else "json_extract(p.datos, '$.genero') = 1" if t == "gen"
                 else "json_extract(p.datos, '$.forma') IS NULL")
    if "pausa" in f["es"]:
        w.append("json_extract(p.datos, '$.suspendida') = 1")
    # предварительный отбор в SQL, точная проверка - в Python (memoria): без него 50 тысяч слов разбираются целиком
    nueva = "(json_extract(p.datos, '$.fsrs') IS NULL AND json_extract(p.datos, '$.fsrs_prod') IS NULL)"
    if "nueva" in f["es"]:
        w.append(nueva)
    if any(e in f["es"] for e in ("aprendiendo", "madura")):
        w.append("NOT " + nueva)
    if any(e in f["es"] for e in _POR_LOG):
        w.append("p.id IN (SELECT palabra FROM repasos WHERE json_extract(datos, '$.r') = 'fallo')")
    return (" WHERE " + " AND ".join(w)) if w else "", a


def _filas_log(con, ids: list[int] | None) -> dict[int, list[dict]]:
    """Журнал слов: ids None - только слова с провалом (слабым без провала слово не бывает)."""
    if ids is None:
        sql = ("SELECT palabra, datos FROM repasos WHERE palabra IN "
               "(SELECT palabra FROM repasos WHERE json_extract(datos, '$.r') = 'fallo') ORDER BY n")
        cur = con.execute(sql)
    else:
        cur = con.execute(f"SELECT palabra, datos FROM repasos WHERE palabra IN ({','.join('?' * len(ids))}) ORDER BY n", ids)
    out: dict[int, list[dict]] = {}
    for pid, txt in cur:
        out.setdefault(pid, []).append(json.loads(txt))
    return out


def _due(p: dict, ctx) -> str | None:
    ds = [c["due"] for t in memoria.tarjetas(p) if (c := memoria.estado(p, t)) and c.get("due")]
    return dias.local_day(dias.parse_iso(min(ds)), ctx.tz, ctx.cfg.DAY_START_H).isoformat() if ds else None


def etiquetas_de(p: dict, rows: list[dict], ahora, cfg, hoy: set[int] = frozenset()) -> list[str]:
    tags = memoria.analisis_palabra(p, rows, ahora, cfg)["tags"] if rows else [memoria.etapa(p, cfg)] + (
        ["en_pausa"] if p.get("suspendida") else [])
    tags = ["pausa" if t == "en_pausa" else t for t in tags]
    return tags + (["hoy"] if p["id"] in hoy else [])


def fila(p: dict, tags: list[str], ctx) -> dict:
    return {"id": p["id"], "es": p["es"], "ru": p["ru"], "campo": p.get("campo") if lexico.es_campo(p.get("campo")) else None,
            "tags": [t for t in p.get("tags") or [] if t in lexico.CERRADAS], "etiquetas": p.get("etiquetas") or [],
            "estado": tags, "due": _due(p, ctx), "forma": bool(p.get("forma"))}


def _db(ctx) -> Path:
    return ctx.tdir / "vocab.db"


def buscar(ctx, q: str, offset: int = 0, limite: int = 50, hoy: Callable[[], set[int]] = set, tope: int = LIMITE) -> dict:
    """Страница результатов: {total, filas}; по умолчанию новые слова первыми (id по убыванию).
    hoy - номера слов в очереди дня (нужен полный словарь, поэтому его дает вызывающий и только для es:hoy)."""
    texto, f = analizar(q)
    limite = max(1, min(tope, limite))   # tope больше LIMITE - для агента, которому нужны все слова запроса
    offset = max(0, offset)
    if not _db(ctx).exists():
        return {"total": 0, "filas": []}
    ahora, cfg = ctx.clock(), ctx.cfg
    donde, args = _sql(texto, f)
    en_py = [e for e in f["es"] if e != "pausa"]
    debil = "debil" in f["orden"]
    with closing(vocabdb._con(_db(ctx))) as con:
        con.execute("BEGIN")   # одна транзакция чтения: запись не вклинится между запросами
        if not en_py and not debil:
            total = con.execute("SELECT COUNT(*) FROM palabras p" + donde, args).fetchone()[0]
            pal = [json.loads(t) for (t,) in con.execute(
                "SELECT p.datos FROM palabras p" + donde + " ORDER BY p.id DESC LIMIT ? OFFSET ?", [*args, limite, offset])]
            rows = _filas_log(con, [p["id"] for p in pal])
            con.execute("COMMIT")
            return {"total": total, "filas": [fila(p, etiquetas_de(p, rows.get(p["id"], []), ahora, cfg), ctx) for p in pal]}
        pal = [json.loads(t) for (t,) in con.execute("SELECT p.datos FROM palabras p" + donde + " ORDER BY p.id DESC", args)]
        rows = _filas_log(con, None) if debil or any(e in _POR_LOG for e in en_py) else {}
        con.execute("COMMIT")
    h = hoy() if "hoy" in en_py else frozenset()
    con_tags = []
    for p in pal:
        tags = etiquetas_de(p, rows.get(p["id"], []), ahora, cfg, h)
        if all(e in tags for e in en_py):
            con_tags.append((p, tags))
    if debil:   # самые неожиданные провалы первыми, остальные - по id
        pv = {p["id"]: min(c["p"] for c in memoria.analisis_palabra(p, rows[p["id"]], ahora, cfg)["tarjetas"].values())
              for p, _ in con_tags if p["id"] in rows}
        con_tags.sort(key=lambda x: pv.get(x[0]["id"], 2.0))
    pagina = con_tags[offset:offset + limite]
    return {"total": len(con_tags), "filas": [fila(p, tags, ctx) for p, tags in pagina]}


def ficha(ctx, pid: int, ultimas: int = 20) -> dict | None:
    """Слово целиком: карточка, разбор по карточкам, последние строки журнала (без погашенных), сестринская карточка."""
    if not _db(ctx).exists():
        return None
    vocab, _ = vocabdb.leer(_db(ctx), [pid])
    if not vocab["palabras"]:
        return None
    p, rows = vocab["palabras"][0], vocab["repasos"]
    ahora, cfg, hoy = ctx.clock(), ctx.cfg, dias.today(ctx)
    a = memoria.analisis_palabra(p, rows, ahora, cfg)
    vivas = memoria.vivas(rows)
    hoy_t = {memoria.de_fila(r, p) for r in vivas if r.get("r") in memoria.RATING and not r.get("practica")
             and dias.local_day(dias.parse_iso(r["t"]), ctx.tz, cfg.DAY_START_H) == hoy}
    tarjetas = {}
    for t in ("rec", "prod", "gen"):
        c = memoria.estado(p, t)
        due = dias.local_day(dias.parse_iso(c["due"]), ctx.tz, cfg.DAY_START_H).isoformat() if c and c.get("due") else None
        tarjetas[t] = {"abierta": t in memoria.tarjetas(p), "due": due, "hoy": t in hoy_t, **a["tarjetas"].get(t, {})}
    return {"palabra": p, "tarjetas": tarjetas, "brecha_s": a["brecha_s"],
            "estado": ["pausa" if x == "en_pausa" else x for x in a["tags"]],
            # в один день две карточки слова не идут: оцененная сегодня держит сестру до завтра
            "hermana_manana": bool(hoy_t) and len(memoria.tarjetas(p)) >= 2,
            "repasos": vivas[-ultimas:], "fila": fila(p, etiquetas_de(p, rows, ahora, cfg), ctx)}


def etiquetas(ctx) -> dict:
    """Свободные теги со счетом (для подсказки ввода) и закрытые списки."""
    libres = []
    if _db(ctx).exists():
        with closing(vocabdb._con(_db(ctx))) as con:
            libres = [{"et": v, "n": n} for v, n in con.execute(
                "SELECT j.value, COUNT(*) FROM palabras p, json_each(p.datos, '$.etiquetas') j GROUP BY j.value ORDER BY j.value")]
    return {"etiquetas": libres, "categorias": list(lexico.CATEGORIAS), "dificultades": list(lexico.DIFICULTADES),
            "niveles": list(lexico.NIVELES), "campos": {str(k): {"es": es, "ru": ru} for k, (es, ru) in lexico.CAMPOS.items()},
            "estados": ESTADOS}
