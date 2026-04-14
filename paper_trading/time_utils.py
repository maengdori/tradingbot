from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone


KST = timezone(timedelta(hours=9), name="Asia/Seoul")


def now_kst() -> datetime:
    return datetime.now(KST)


def to_kst_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(KST).isoformat()


def today_kst_iso() -> str:
    return now_kst().date().isoformat()
