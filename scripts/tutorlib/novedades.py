"""Обновление по согласию ученика (дизайн 7): хук сообщает о новой версии в stable, ставит ее кнопка.

С GitHub берется только SHA вершины ветки: текст с ветки в контекст модели не попадает, подмененный stable
не может ничего сказать ученику до нажатия кнопки. «Что нового» после обновления берется из уже
поставленного плагина.
"""
import contextlib
import json
import re
import threading
import urllib.request
from datetime import timedelta

from tutorlib import dias, store

ARCHIVO = "actualizacion.json"
HAY = "Вышло обновление репетитора: чтобы поставить, дважды щелкни «Обновить репетитора» в папке занятий"
HECHO = "Репетитор обновлен"
SHA_RE = re.compile(r"[0-9a-f]{40}")
VER_RE = re.compile(r"[0-9a-f]{12}")   # каталог версии - первые 12 знаков SHA (опыт 9.3)
NOMBRE_RE = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)
REF_RE = re.compile(r"[\w./-]+", re.ASCII)


def bajar_sha(repo: str, ref: str, timeout: float) -> str | None:
    """SHA вершины ref; поток с join, потому что timeout urllib не ограничивает DNS (лимит хука 5 с)."""
    res = []

    def _get():
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/commits/{ref}",
                                         headers={"Accept": "application/vnd.github.sha"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res.append(r.read(100).decode("ascii", "replace").strip())
        except Exception:
            pass

    t = threading.Thread(target=_get, daemon=True)
    t.start()
    t.join(timeout)
    return res[0] if res and SHA_RE.fullmatch(res[0]) else None


def en_cache(ctx) -> bool:
    """Плагин лежит в кеше Claude или в папке версий для Codex; вне их (dev, --plugin-dir) версии нет."""
    parts = ctx.plugin.parts
    return en_codex(ctx) or any(parts[i:i + 2] == ("plugins", "cache") for i in range(len(parts)))


def en_codex(ctx) -> bool:   # ~/.local/share/espanol/<версия>, кладет instalar_codex.py
    return ctx.plugin.parts[-3:-1] == ("share", "espanol")


def _version(ctx) -> str | None:
    return ctx.plugin.name if en_cache(ctx) and VER_RE.fullmatch(ctx.plugin.name) else None


def _fuente(ctx) -> tuple[str, str] | None:
    try:
        s = json.loads((ctx.root / ".claude/settings.local.json").read_text(encoding="utf-8-sig"))
        src = s["extraKnownMarketplaces"]["espanol"]["source"]
        repo, ref = src["repo"], src.get("ref", "stable")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if (isinstance(repo, str) and isinstance(ref, str) and NOMBRE_RE.fullmatch(repo) and REF_RE.fullmatch(ref)
            and ".." not in repo + ref):
        return repo, ref
    return None


def _secciones(ctx) -> list[tuple[str, list[str]]]:
    """Записи NOVEDADES.md поставленной версии сверху вниз: (заголовок, строки)."""
    try:
        t = (ctx.plugin / "NOVEDADES.md").read_text(encoding="utf-8")
    except OSError:
        return []
    return [(s.split("\n", 1)[0].strip(), s.splitlines()[1:]) for s in t.split("\n## ")[1:]]


def nota_local(ctx, visto: str | None = None) -> str | None:
    """Записи новее уже виденного заголовка одной строкой; без него (или он пропал) - первая запись."""
    secs = _secciones(ctx)
    cabs = [c for c, _ in secs]
    n = cabs.index(visto) if visto in cabs else 1
    cuerpo = [ln.strip().lstrip("-").strip() for _, lineas in secs[:n] for ln in lineas]
    nota = "; ".join(x.rstrip(".") for x in cuerpo if x).replace("«", "").replace("»", "")
    if len(nota) > ctx.cfg.NOTA_MAX:   # длинная запись режется по границе пункта, а не посреди слова
        nota = nota[:ctx.cfg.NOTA_MAX].rsplit("; ", 1)[0]
    return nota or None


def linea(ctx, bajar=None) -> str | None:
    bajar = bajar or bajar_sha   # по имени в момент вызова: тесты подменяют сеть
    ver = _version(ctx)
    if not ver:
        return None
    f = ctx.tdir / ARCHIVO
    try:
        c = json.loads(f.read_text(encoding="utf-8-sig"))
        c = c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        c = {}
    c0 = dict(c)
    out = None
    if c.get("visto") not in (None, ver):
        nota = nota_local(ctx, c.get("nota"))
        out = HECHO + (": " + nota if nota else "")
        c.pop("sha", None)   # SHA прошлой проверки сравнивался со старой версией: проверить заново
        c.pop("t", None)
    c["visto"] = ver
    secs = _secciones(ctx)
    if secs:   # верхняя запись этой версии: после следующего обновления покажутся все записи новее нее
        c["nota"] = secs[0][0]
    now = ctx.clock()
    try:
        paso = now - dias.parse_iso(c["t"])
        viejo = paso < timedelta(0) or paso >= timedelta(hours=ctx.cfg.UPDATE_CHECK_H)   # дата из будущего (сбой часов) - тоже устарела
    except (KeyError, TypeError, ValueError):
        viejo = True
    fuente = _fuente(ctx)
    if viejo and fuente:
        sha = bajar(*fuente, ctx.cfg.UPDATE_TIMEOUT_S)
        if sha:   # сбой не стирает известный SHA
            c["sha"] = sha
        c["t"] = dias.utc_iso(now)   # и сбой в кеше: без сети не ждем каждую сессию
    sha = c.get("sha")
    if out is None and isinstance(sha, str) and SHA_RE.fullmatch(sha) and not sha.startswith(ver):
        out = HAY
    if c != c0:
        with contextlib.suppress(OSError):
            store.write_atomic(f, json.dumps(c, ensure_ascii=False) + "\n")
    return out
