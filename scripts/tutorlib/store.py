"""Данные ученика: замок, атомарная запись, схема, снимки (дизайн 5.2)."""
from __future__ import annotations

import copy
import errno
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterator, TypeVar

from tutorlib.codigos import INSTALL, REFUSED, TutorError, log_failure

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

if TYPE_CHECKING:
    from tutorlib.ctx import Ctx

T = TypeVar("T")
SCHEMA_VERSION = "1.0"
DEFAULT_DECK = "Espanol"
RESTO_S = 600   # временный файл старше 10 минут - остаток оборванной записи: живая запись столько не длится
NEWER = "Репетитор обновился. Закрой эту сессию и открой новую"
AFTER_FAIL = "записано, но файлы прогресса или блок CLAUDE.md не обновились: если повторится, напиши «диагностика» (подробности в .tutor/log.txt)"
NO_ACCESS = "нет доступа к папке репетитора: проверь, что папка занятий доступна для записи"
BUSY = "репетитор занят другой записью: повтори через несколько секунд"
NO_SPACE = "на диске нет места: освободи место и повтори"
NO_WRITE = "не удалось записать файлы репетитора: повтори, а если не пройдет - напиши «диагностика» (подробности в .tutor/log.txt)"
after_commit: list[Callable[[Ctx, Datos], None]] = []

PERFIL = {
    "nombre": None, "genero": None, "trato": "ty",
    "escuela": None, "nivel_curso": None, "unidad": None, "estudia": None,
    "objetivos": [], "trabajo": None,
    "nivel": None, "espanol": None,
    "vocab_modo": "builtin", "anki_mazo": DEFAULT_DECK, "anki_perfil": None,
    "onboarding": None,
}
SNAP_FMT = "%Y%m%dT%H%M%SZ"
PREMIG = "-premig"
SNAP_RE = re.compile(rf"\d{{8}}T\d{{6}}Z({PREMIG})?")
ICLOUD = ("файлы репетитора выгружены в iCloud: папку занятий нельзя держать в iCloud, "
          "покажи это тому, кто ставил репетитора")


@dataclass
class Datos:
    state: dict
    vocab: dict
    errores: list[dict]
    extra: dict[Path, str] = field(default_factory=dict)
    raw: dict[Path, str] = field(default_factory=dict)  # текст файлов при load: данные не изменились - файл не переписываем


def is_anki(perfil: dict) -> bool:
    return perfil.get("vocab_modo") == "anki"


def blank() -> Datos:
    state = {"schema_version": SCHEMA_VERSION, "perfil": copy.deepcopy(PERFIL), "temas": {},
             "luego": [], "personales": {}, "clases": []}
    return Datos(state, {"palabras": [], "repasos": [], "next_id": 1}, [])


def _paths(ctx: Ctx):
    t = ctx.tdir
    return t / "state.json", t / "vocab.json", t / "errores.jsonl"


def _snaps(ctx: Ctx) -> list[Path]:
    b = ctx.tdir / "backups"
    # чужая папка в backups (old, «untitled folder») - не снимок
    return sorted((p for p in b.iterdir() if p.is_dir() and SNAP_RE.fullmatch(p.name)),
                  key=lambda p: p.name) if b.is_dir() else []


def _incompleto(name: str) -> TutorError:
    return TutorError(REFUSED, f"данные репетитора неполные (нет {name}): ничего не удаляй и покажи это тому, кто ставил репетитора, копии - в .tutor/backups")


def _ilegible(name: str) -> TutorError:
    return TutorError(REFUSED, f"файл .tutor/{name} не читается: ничего не удаляй и покажи это тому, кто ставил репетитора, копии - в .tutor/backups")


def _falta(ctx: Ctx, name: str) -> TutorError:
    # заглушка iCloud вместо файла - не «данных нет»
    if ctx.tdir.is_dir() and any(ctx.tdir.glob(".*.icloud")):
        return TutorError(REFUSED, ICLOUD)
    return _incompleto(name)


def _forma(x, **claves) -> bool:
    """Только верхние ключи: файл после ручной правки дает код 11, а не KeyError глубже."""
    return isinstance(x, dict) and all(isinstance(x.get(k), t) for k, t in claves.items())


def load(ctx: Ctx) -> Datos:
    try:
        return _leer(ctx)
    except PermissionError:   # iCloud или права: та же строка, что при записи, а не код 13
        raise TutorError(REFUSED, NO_ACCESS) from None


def _leer(ctx: Ctx) -> Datos:
    s, v, e = _paths(ctx)
    if not s.exists():
        if v.exists() or e.exists() or _snaps(ctx) or any(ctx.tdir.glob(".*.icloud")):
            raise _falta(ctx, s.name)
        return blank()
    try:
        s_txt = s.read_text(encoding="utf-8-sig")
        state = json.loads(s_txt)
        major = int(str(state["schema_version"]).split(".")[0])
    except (ValueError, TypeError, KeyError):
        raise _ilegible(s.name) from None
    if major > int(SCHEMA_VERSION.split(".")[0]):
        raise TutorError(INSTALL, NEWER)
    if not _forma(state, perfil=dict, temas=dict, luego=list, personales=dict, clases=list):
        raise _ilegible(s.name)
    if not v.exists():
        raise _falta(ctx, v.name)
    if not e.exists():
        raise _falta(ctx, e.name)
    try:
        v_txt = v.read_text(encoding="utf-8-sig")
        vocab = json.loads(v_txt)
        if not _forma(vocab, palabras=list, repasos=list, next_id=int):
            raise ValueError
    except ValueError:
        raise _ilegible(v.name) from None
    try:
        e_txt = e.read_text(encoding="utf-8-sig")
        errores = _jsonl(e_txt)
        if not all(isinstance(x, dict) for x in errores):
            raise ValueError
    except ValueError:
        raise _ilegible(e.name) from None
    return Datos(state, vocab, errores, raw={s: s_txt, v: v_txt, e: e_txt})


def _jsonl(text: str) -> list:
    return [json.loads(ln) for ln in text.splitlines() if ln.strip()]


def _igual(raw: str | None, x, jsonl: bool) -> bool:
    # повторный разбор и сравнение дешевле записи с indent=2 (около 70 мс на большом словаре); чтение за это не платит
    if raw is None:
        return False
    y = _jsonl(raw) if jsonl else json.loads(raw)
    # == не различает 1, True и 1.0: равенство подтверждается текстом (измененный файл до этого не доходит)
    return y == x and json.dumps(y, ensure_ascii=False) == json.dumps(x, ensure_ascii=False)


@contextmanager
def _disco(ctx: Ctx) -> Iterator[None]:
    """Сбои файловой системы в замке и записи: одна русская строка и запись в log.txt, не трассировка."""
    try:
        yield
    except OSError as ex:
        if isinstance(ex, PermissionError) or ex.errno == errno.EROFS:
            raise TutorError(REFUSED, NO_ACCESS) from None
        log_failure(ctx.root, ctx.cmd, REFUSED, ex)
        raise TutorError(REFUSED, NO_SPACE if ex.errno == errno.ENOSPC else NO_WRITE) from None


def candado(fd: int) -> None:
    """Замок без ожидания; занят - BlockingIOError (Windows: PermissionError)."""
    if sys.platform == "win32":
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def locked(ctx: Ctx) -> Iterator[None]:
    with _disco(ctx):
        ctx.tdir.mkdir(parents=True, exist_ok=True)  # TUTOR_DIR на папку без .tutor
        fd = os.open(ctx.tdir / "lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        end = time.monotonic() + ctx.cfg.LOCK_WAIT_S
        while True:
            try:
                candado(fd)
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() >= end:
                    raise TutorError(REFUSED, BUSY) from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)  # закрытие снимает замок


def _modo(path: Path) -> int:
    """Права существующего файла; у нового - 0o666 за вычетом umask (mkstemp дает 0o600)."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        u = os.umask(0)
        os.umask(u)
        return 0o666 & ~u


def _replace(a: Path | str, b: Path) -> None:
    """os.replace; в Windows антивирус и индексатор держат файл доли секунды, поэтому там до 20 попыток за секунду."""
    for i in range(20):
        try:
            return os.replace(a, b)
        except PermissionError:
            if sys.platform != "win32" or i == 19:
                raise
            time.sleep(0.05)


def write_atomic(path: Path, text: str, modo_de: Path | None = None) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        if hasattr(os, "fchmod"):   # в Windows его нет: права наследуются от папки
            os.fchmod(fd, _modo(modo_de or path))
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:   # newline="": Windows не добавляет \r
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise


def dump_json(x) -> str:
    return json.dumps(x, ensure_ascii=False, indent=2) + "\n"


def commit(ctx: Ctx, d: Datos) -> None:
    s, v, e = _paths(ctx)
    pais = {p.parent for p in d.extra}
    viejo = time.time() - RESTO_S
    for dr in {ctx.root, ctx.tdir, *pais}:  # остатки записи, оборванной kill -9 (render пишет в корень)
        for tmp in dr.glob(".tmp-????????"):   # имя от mkstemp; свежий файл - чужая запись без замка (bloque, novedades)
            with suppress(OSError):
                if tmp.stat().st_mtime < viejo:
                    tmp.unlink()
    for p in (s, v, e, *d.extra):   # .new пишет только commit, и мы под замком
        p.with_name(p.name + ".new").unlink(missing_ok=True)
    if s.exists():
        now = ctx.clock()
        # снимок «из будущего» (часы уходили вперед) не останавливает новые снимки
        ult = ultimo_snap(ctx)
        if ult is None or now - ult > timedelta(hours=ctx.cfg.SNAPSHOT_EVERY_H):
            snapshot(ctx)
            rotate(ctx)
    files = list(d.extra.items())
    for p, x in ((e, d.errores), (v, d.vocab), (s, d.state)):
        if not _igual(d.raw.get(p), x, p == e):
            files.append((p, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in x) if p == e else dump_json(x)))
    for p, text in files:
        p.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(p.with_name(p.name + ".new"), text, modo_de=p)
    # state.json последним: при обрыве между replace он остается старым, а errores/vocab уже новые - журнала нет, окно узкое
    for p, _ in files:
        _replace(p.with_name(p.name + ".new"), p)


def _fecha(p: Path) -> datetime:
    return datetime.strptime(p.name[:16], SNAP_FMT).replace(tzinfo=timezone.utc)


def ultimo_snap(ctx: Ctx) -> datetime | None:
    """Время последнего снимка; снимок «из будущего» (часы уходили вперед) не считается."""
    now = ctx.clock()
    ts = [t for t in (_fecha(p) for p in _snaps(ctx)) if t <= now]
    return ts[-1] if ts else None


def snapshot(ctx: Ctx, premig: bool = False) -> Path:
    b = ctx.tdir / "backups"
    name = ctx.clock().astimezone(timezone.utc).strftime(SNAP_FMT) + (PREMIG if premig else "")
    final = b / name
    if final.exists():
        return final
    tmp = b / f".{name}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for p in _paths(ctx):
        if p.exists():
            shutil.copy2(p, tmp / p.name)
    _replace(tmp, final)   # Windows: свежую копию держит антивирус - те же повторы, что у файлов
    if premig:
        for old in _snaps(ctx):
            if old.name.endswith(PREMIG) and old != final:
                shutil.rmtree(old, ignore_errors=True)
    return final


def rotate(ctx: Ctx) -> None:
    now = ctx.clock()
    # снимки «из будущего» не считаются и не вытесняют настоящие
    plain = [p for p in _snaps(ctx) if not p.name.endswith(PREMIG) and _fecha(p) <= now]
    for old in plain[:max(0, len(plain) - ctx.cfg.SNAPSHOT_KEEP)]:
        shutil.rmtree(old, ignore_errors=True)


def write_cycle(ctx: Ctx, mutate: Callable[[Datos], T]) -> tuple[T, list[str]]:
    load(ctx)  # отказ 11/12 до создания lock: «ничего не создано» (9.1); второй load под замком нужен: данные могли измениться за время ожидания
    with locked(ctx):
        d = load(ctx)  # проверка «данных нет» повторяется под замком (5.2)
        result = mutate(d)
        with _disco(ctx):
            commit(ctx, d)
        marks = []
        for f in after_commit:
            try:
                f(ctx, d)
            except Exception as e:
                log_failure(ctx.root, ctx.cmd, 0, e)
                marks = [AFTER_FAIL]
    return result, marks
