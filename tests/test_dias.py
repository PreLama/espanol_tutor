from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tutorlib.dias import local_day, parse_iso, today, utc_iso

MAD, TOK = ZoneInfo("Europe/Madrid"), ZoneInfo("Asia/Tokyo")
def test_iso():
    assert utc_iso(datetime(2026, 12, 11, 11, 0, tzinfo=MAD)) == "2026-12-11T10:00:00Z"
    t = parse_iso("2026-12-11T10:00:00Z")
    assert t == datetime(2026, 12, 11, 11, 0, tzinfo=MAD) and t.utcoffset() == timedelta(0)
@pytest.mark.parametrize("ts, tz, day", [
    ("2026-12-11T02:59:00Z", MAD, date(2026, 12, 10)),  # 03:59 по Мадриду - еще прошлый день
    ("2026-12-11T03:00:00Z", MAD, date(2026, 12, 11)),  # 04:00 - новый день
    ("2026-12-11T23:30:00Z", MAD, date(2026, 12, 11)),  # занятие в 00:30 12-го - день 11-го
    ("2026-07-01T02:30:00Z", MAD, date(2026, 7, 1)),    # летом UTC+2: 04:30
    ("2026-12-11T02:30:00Z", TOK, date(2026, 12, 11)),  # тот же момент в Токио - 11:30
])
def test_local_day(ts, tz, day):
    assert local_day(parse_iso(ts), tz, 4) == day
def test_today_follows_ctx_tz(ctx):  # смена пояса: день по новому поясу
    ctx.clock = lambda: parse_iso("2026-12-11T02:30:00Z")
    assert today(ctx) == date(2026, 12, 10)
    ctx.tz = TOK
    assert today(ctx) == date(2026, 12, 11)
