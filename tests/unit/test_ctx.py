import dataclasses
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from conftest import REPO
from tutorlib.ctx import find_root, local_tz, make_ctx
from tutorlib.codigos import BAD_CALL, INSTALL, INTERNAL, REFUSED, TutorError

HEADER = '# /// script\n# requires-python = "==3.12.*"\n# dependencies = ["fsrs==6.3.4"]\n# ///\n'
def test_header_and_config(cfg):
    assert (REPO / "scripts/tutor.py").read_text().startswith(HEADER)
    assert all(v is not None for v in dataclasses.asdict(cfg).values())
def test_tutor_error():
    e = TutorError(11, "замок занят")
    assert (e.code, e.line, BAD_CALL, REFUSED, INSTALL, INTERNAL) == (11, "замок занят", 10, 11, 12, 13)
def test_find_root(tdir, tmp_path):
    nested = tdir / "clases" / "a"; nested.mkdir(parents=True)
    assert find_root(nested, {}) == tdir and find_root(Path("/"), {"TUTOR_DIR": str(tdir)}) == tdir
    with pytest.raises(TutorError) as e: find_root(tmp_path, {})
    assert (e.value.code, e.value.line) == (12, "нет папки репетитора: открой Claude в папке занятий")
    with pytest.raises(TutorError) as e: find_root(tdir, {"TUTOR_DIR": str(tmp_path / "nada")})  # TUTOR_DIR без .tutor
    assert e.value.code == 12
def test_make_ctx_and_tz(tdir, cfg):
    c = make_ctx(cfg, {"TUTOR_DIR": str(tdir), "TZ": "Asia/Tokyo"}, Path("/"))
    assert (c.root, c.tdir, c.plugin, c.cfg, c.cmd, c.out) == (tdir, tdir / ".tutor", REPO, cfg, "-", sys.stdout)
    assert c.tz == ZoneInfo("Asia/Tokyo") and c.clock().utcoffset() == timedelta(0)


def test_tz_negodny_se_salta(monkeypatch):   # негодный TZ пропускается: берется пояс системы
    monkeypatch.setattr("os.readlink", lambda p: "/var/db/timezone/zoneinfo/Europe/Madrid")
    assert local_tz({"TZ": "JST-9"}) == local_tz({"TZ": ":Europe/Madrid"}) == ZoneInfo("Europe/Madrid")


def test_dia_segun_TZ_del_entorno(tdir, cfg):   # 9.1: запуск с другим TZ через переменную окружения
    from datetime import date, timezone
    from tutorlib import dias
    hoy = {}
    for tz in ("Pacific/Auckland", "America/Los_Angeles"):
        c = make_ctx(cfg, {"TUTOR_DIR": str(tdir), "TZ": tz}, Path("/"))
        c.clock = lambda: datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
        hoy[tz] = dias.today(c)
    assert hoy == {"Pacific/Auckland": date(2026, 12, 11), "America/Los_Angeles": date(2026, 12, 10)}


def test_local_tz_etc_localtime(monkeypatch):   # без TZ: пояс из ссылки /etc/localtime, иначе системное смещение
    monkeypatch.setattr("os.readlink", lambda p: "/var/db/timezone/zoneinfo/Asia/Tokyo")
    assert local_tz({}) == ZoneInfo("Asia/Tokyo")
    sistema = datetime.now().astimezone().tzinfo
    monkeypatch.setattr("os.readlink", lambda p: "/etc/nada/Asia/Tokyo")
    assert local_tz({}) == sistema
    def boom(p): raise OSError
    monkeypatch.setattr("os.readlink", boom)
    assert local_tz({}) == sistema
