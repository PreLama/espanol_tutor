import dataclasses
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from conftest import REPO
from tutorlib.ctx import find_root, local_tz, make_ctx
from tutorlib.errors import BAD_CALL, INSTALL, INTERNAL, REFUSED, TutorError

CONSTANTS = {
    "LOCK_WAIT_S": 5, "SNAPSHOT_EVERY_H": 6, "SNAPSHOT_KEEP": 10, "DAY_START_H": 4,
    "FIELD_MAX": 200, "RESUMEN_MAX": 3000, "CLASE_MAX": 9000, "SEARCH_LIMIT": 5,
    "PRACTICANDO_MIN": 2, "DOMINADO_LAST": 5, "DOMINADO_OK": 4, "DOMINADO_DAYS": 2, "DOMINADO_GAP_H": 168,
    "ROLLBACK_LAST": 3, "ROLLBACK_FAIL": 2, "LEVEL_MIN_CHECKED": 10, "LEVEL_UP_PCT": 70,
    "ERRORS_DAYS": 14, "OLD_TOPIC_DAYS": 21, "NEW_PER_DAY": 10, "SESSION_MAX": 15,
    "OPENING_CAP": 10, "ANKI_TIMEOUT_S": 3, "ANKI_HOOK_TIMEOUT_S": 1, "CONTEXT_MAX": 8300,
    "LOG_TAIL": 20, "UPDATE_CHECK_H": 24, "UPDATE_TIMEOUT_S": 1.5, "APERTURA_CANAL": "contexto", "APERTURA_SOURCES": ("startup", "resume"),
}
HEADER = '# /// script\n# requires-python = "==3.12.*"\n# dependencies = ["fsrs==6.3.4"]\n# ///\n'
def test_header_and_constants(cfg):
    import tutor
    assert (REPO / "scripts/tutor.py").read_text().startswith(HEADER)
    assert {n: v for n, v in vars(tutor).items() if n.isupper()} == CONSTANTS == dataclasses.asdict(cfg)
def test_tutor_error():
    e = TutorError(11, "замок занят")
    assert (e.code, e.line, BAD_CALL, REFUSED, INSTALL, INTERNAL) == (11, "замок занят", 10, 11, 12, 13)
def test_find_root(tdir, tmp_path):
    nested = tdir / "clases" / "a"; nested.mkdir(parents=True)
    assert find_root(nested, {}) == tdir and find_root(Path("/"), {"TUTOR_DIR": str(tdir)}) == tdir
    with pytest.raises(TutorError) as e: find_root(tmp_path, {})
    assert (e.value.code, e.value.line) == (12, "нет папки репетитора: открой Claude в папке Espanol")
def test_make_ctx_and_tz(tdir, cfg):
    c = make_ctx(cfg, {"TUTOR_DIR": str(tdir), "TZ": "Asia/Tokyo"}, Path("/"))
    assert (c.root, c.tdir, c.plugin, c.cfg, c.cmd, c.out) == (tdir, tdir / ".tutor", REPO, cfg, "-", sys.stdout)
    assert c.tz == ZoneInfo("Asia/Tokyo") and c.clock().utcoffset() == timedelta(0)
    assert local_tz({}).utcoffset(datetime.now()) is not None
    assert local_tz({"TZ": "JST-9"}).utcoffset(datetime.now()) is not None  # негодный TZ пропускается


def test_dia_segun_TZ_del_entorno(tdir, cfg):   # 9.1: запуск с другим TZ через переменную окружения
    from datetime import date, timezone
    from tutorlib import dias
    hoy = {}
    for tz in ("Pacific/Auckland", "America/Los_Angeles"):
        c = make_ctx(cfg, {"TUTOR_DIR": str(tdir), "TZ": tz}, Path("/"))
        c.clock = lambda: datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
        hoy[tz] = dias.today(c)
    assert hoy == {"Pacific/Auckland": date(2026, 12, 11), "America/Los_Angeles": date(2026, 12, 10)}
