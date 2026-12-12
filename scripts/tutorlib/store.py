"""Данные ученика: замок, атомарная запись, схема, снимки (дизайн 5.2)."""
import copy
import fcntl
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator, TypeVar

from tutorlib.cli import log_failure
from tutorlib.errors import INSTALL, REFUSED, TutorError

T = TypeVar("T")
SCHEMA_VERSION = "1.0"
NEWER = "Репетитор обновился. Закрой эту сессию и открой новую"
AFTER_FAIL = "записано, но файлы прогресса или блок CLAUDE.md не обновились (подробности в .tutor/log.txt)"
NO_ACCESS = "нет доступа к папке репетитора: проверь, что папка Espanol доступна для записи"
BUSY = "репетитор занят другой записью: повтори через несколько секунд"
after_commit: list[Callable] = []

PERFIL = {
    "nombre": None, "genero": None, "trato": "ty",
    "escuela": None, "nivel_curso": None, "unidad": None, "estudia": None,
    "objetivos": [], "trabajo": None,
    "nivel": None, "espanol": None,
    "vocab_modo": "builtin", "anki_mazo": "Espanol", "anki_perfil": None,
    "onboarding": None,
}
SNAP_FMT = "%Y%m%dT%H%M%SZ"
SNAP_RE = re.compile(r"\d{8}T\d{6}Z(-premig)?")
ICLOUD = ("файлы репетитора выгружены в iCloud: папку Espanol нельзя держать в iCloud, "
          "покажи это тому, кто ставил репетитора")


@dataclass
class Datos:
    state: dict
    vocab: dict
    errores: list[dict]
    nuevo: bool = False
    extra: dict[Path, str] = field(default_factory=dict)


def blank() -> Datos:
    state = {"schema_version": SCHEMA_VERSION, "perfil": copy.deepcopy(PERFIL), "temas": {},
             "luego": [], "personales": {}, "clases": []}
    return Datos(state, {"palabras": [], "repasos": [], "next_id": 1}, [], nuevo=True)


def _paths(ctx):
    t = ctx.tdir
    return t / "state.json", t / "vocab.json", t / "errores.jsonl"


def _snaps(ctx) -> list[Path]:
    b = ctx.tdir / "backups"
    # чужая папка в backups (old, «untitled folder») - не снимок
    return sorted((p for p in b.iterdir() if p.is_dir() and SNAP_RE.fullmatch(p.name)),
                  key=lambda p: p.name) if b.is_dir() else []


def _incompleto(name: str) -> TutorError:
    return TutorError(REFUSED, f"данные репетитора неполные (нет {name}): их восстанавливают вручную из .tutor/backups")


def _ilegible(name: str) -> TutorError:
    return TutorError(REFUSED, f"файл .tutor/{name} не читается: его восстанавливают вручную из .tutor/backups")


def _forma(x, **claves) -> bool:
    """Только верхние ключи: файл после ручной правки дает код 11, а не KeyError глубже."""
    return isinstance(x, dict) and all(isinstance(x.get(k), t) for k, t in claves.items())


def load(ctx) -> Datos:
    s, v, e = _paths(ctx)
    if not s.exists():
        if ctx.tdir.is_dir() and any(ctx.tdir.glob(".*.icloud")):  # заглушка вместо файла - не «данных нет»
            raise TutorError(REFUSED, ICLOUD)
        if v.exists() or e.exists() or _snaps(ctx):
            raise _incompleto("state.json")
        return blank()
    try:
        state = json.loads(s.read_text(encoding="utf-8"))
        major = int(str(state["schema_version"]).split(".")[0])
    except (ValueError, TypeError, KeyError):
        raise _ilegible("state.json") from None
    if not isinstance(state, dict):
        raise _ilegible("state.json")
    if major > int(SCHEMA_VERSION.split(".")[0]):
        raise TutorError(INSTALL, NEWER)
    if not _forma(state, perfil=dict, temas=dict, luego=list, personales=dict, clases=list):
        raise _ilegible("state.json")
    for p in (v, e):
        if not p.exists():
            raise _incompleto(p.name)
    try:
        vocab = json.loads(v.read_text(encoding="utf-8"))
        if not _forma(vocab, palabras=list, repasos=list, next_id=int):
            raise ValueError
    except ValueError:
        raise _ilegible("vocab.json") from None
    try:
        errores = [json.loads(l) for l in e.read_text(encoding="utf-8").splitlines() if l.strip()]
        if not all(isinstance(x, dict) for x in errores):
            raise ValueError
    except ValueError:
        raise _ilegible("errores.jsonl") from None
    return Datos(state, vocab, errores)


@contextmanager
def locked(ctx) -> Iterator[None]:
    fd = os.open(ctx.tdir / "lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        end = time.monotonic() + ctx.cfg.LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise TutorError(REFUSED, BUSY) from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)  # закрытие снимает замок


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dump(x) -> str:
    return json.dumps(x, ensure_ascii=False, indent=2) + "\n"


def commit(ctx, d: Datos, extra: dict[Path, str] | None = None) -> None:
    s, v, e = _paths(ctx)
    for tmp in ctx.tdir.glob(".tmp-*"):  # остатки записи, оборванной kill -9; мы под замком
        tmp.unlink(missing_ok=True)
    if s.exists():
        now = ctx.clock()
        # снимок «из будущего» (часы уходили вперед) не останавливает новые снимки
        ult = ultimo_snap(ctx)
        if ult is None or now - ult > timedelta(hours=ctx.cfg.SNAPSHOT_EVERY_H):
            snapshot(ctx)
            rotate(ctx)
    files = list((extra or {}).items()) + [
        (e, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in d.errores)),
        (v, _dump(d.vocab)), (s, _dump(d.state))]
    for p, text in files:
        p.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(p.with_name(p.name + ".new"), text)
    for p, _ in files:
        os.replace(p.with_name(p.name + ".new"), p)


def ultimo_snap(ctx) -> datetime | None:
    """Время последнего снимка; снимок «из будущего» (часы уходили вперед) не считается."""
    now = ctx.clock()
    ts = [t for t in (datetime.strptime(p.name[:16], SNAP_FMT).replace(tzinfo=timezone.utc) for p in _snaps(ctx)) if t <= now]
    return ts[-1] if ts else None


def snapshot(ctx, premig: bool = False) -> Path:
    b = ctx.tdir / "backups"
    name = ctx.clock().astimezone(timezone.utc).strftime(SNAP_FMT) + ("-premig" if premig else "")
    final = b / name
    if final.exists():
        return final
    tmp = b / f".{name}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for p in _paths(ctx):
        if p.exists():
            shutil.copy2(p, tmp / p.name)
    os.rename(tmp, final)
    if premig:
        for old in _snaps(ctx):
            if old.name.endswith("-premig") and old != final:
                shutil.rmtree(old)
    return final


def rotate(ctx) -> None:
    plain = [p for p in _snaps(ctx) if not p.name.endswith("-premig")]
    for old in plain[:-ctx.cfg.SNAPSHOT_KEEP]:
        shutil.rmtree(old)


def write_cycle(ctx, mutate: Callable[[Datos], T]) -> tuple[T, list[str]]:
    try:
        load(ctx)  # отказ 11/12 до создания lock: «ничего не создано» (9.1)
        with locked(ctx):
            d = load(ctx)  # проверка «данных нет» повторяется под замком (5.2)
            result = mutate(d)
            commit(ctx, d, d.extra)
            marks = []
            for f in after_commit:
                try:
                    f(ctx, d)
                except Exception as e:
                    log_failure(ctx.root, ctx.cmd, 0, e)
                    marks = [AFTER_FAIL]
    except PermissionError:  # замок, снимок или запись: не код 13 и не трассировка
        raise TutorError(REFUSED, NO_ACCESS) from None
    return result, marks
