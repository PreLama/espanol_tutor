"""Константы, контекст вызова и поиск папки ученика."""
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable, Mapping, TextIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tutorlib.errors import INSTALL, TutorError


@dataclass(frozen=True)
class Config:
    LOCK_WAIT_S: float
    SNAPSHOT_EVERY_H: int
    SNAPSHOT_KEEP: int
    DAY_START_H: int
    FIELD_MAX: int
    RESUMEN_MAX: int
    CLASE_MAX: int
    SEARCH_LIMIT: int
    PRACTICANDO_MIN: int
    DOMINADO_LAST: int
    DOMINADO_OK: int
    DOMINADO_DAYS: int
    DOMINADO_GAP_H: int
    ROLLBACK_LAST: int
    ROLLBACK_FAIL: int
    LEVEL_MIN_CHECKED: int
    LEVEL_UP_PCT: int
    ERRORS_DAYS: int
    OLD_TOPIC_DAYS: int
    NEW_PER_DAY: int
    SESSION_MAX: int
    OPENING_CAP: int
    ANKI_TIMEOUT_S: float
    ANKI_HOOK_TIMEOUT_S: float
    CONTEXT_MAX: int
    LOG_TAIL: int
    UPDATE_CHECK_H: int
    UPDATE_TIMEOUT_S: float
    APERTURA_CANAL: str
    APERTURA_SOURCES: tuple[str, ...]


@dataclass
class Ctx:
    root: Path
    plugin: Path
    cfg: Config
    clock: Callable[[], datetime]
    tz: tzinfo
    anki: Any
    curriculum_path: Path
    out: TextIO
    cmd: str = "-"

    @property
    def tdir(self) -> Path:
        return self.root / ".tutor"


def find_root(cwd: Path, env: Mapping[str, str]) -> Path:
    if env.get("TUTOR_DIR"):
        return Path(env["TUTOR_DIR"])
    for p in (cwd, *cwd.parents):
        if (p / ".tutor").is_dir():
            return p
    raise TutorError(INSTALL, "нет папки репетитора: открой Claude в папке Espanol")


def _zone(name: str) -> tzinfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def local_tz(env: Mapping[str, str]) -> tzinfo:
    # нужен пояс с правилами перехода: с текущим смещением летний момент, прочитанный зимой, попадет не в тот день
    z = _zone(env.get("TZ", "").removeprefix(":"))
    if z:
        return z
    try:
        link = os.readlink("/etc/localtime")
        if "zoneinfo/" in link:
            z = _zone(link.split("zoneinfo/", 1)[1])
            if z:
                return z
    except OSError:
        pass
    return datetime.now().astimezone().tzinfo


def make_ctx(cfg: Config, env: Mapping[str, str], cwd: Path) -> Ctx:
    from tutorlib.anki import Anki, http_transport  # внутри функции: anki импортирует store, тот - cli
    plugin = Path(__file__).resolve().parents[2]
    return Ctx(root=find_root(cwd, env), plugin=plugin, cfg=cfg,
               clock=lambda: datetime.now(timezone.utc), tz=local_tz(env), anki=Anki(http_transport),
               curriculum_path=plugin / "curriculum/temas.json", out=sys.stdout)
