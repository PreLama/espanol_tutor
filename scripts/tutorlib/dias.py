"""Моменты в UTC и день ученика с границей в DAY_START_H (дизайн 5.2)."""
from datetime import date, datetime, timedelta, timezone, tzinfo


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def local_day(ts: datetime, tz: tzinfo, start_hour: int) -> date:
    return (ts.astimezone(tz) - timedelta(hours=start_hour)).date()


def now_iso(ctx) -> str:
    return utc_iso(ctx.clock())


def today(ctx) -> date:
    return local_day(ctx.clock(), ctx.tz, ctx.cfg.DAY_START_H)
