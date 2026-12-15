"""Schedule maths (all in IST). The scheduler 'ticks' often (every hour on GitHub Actions,
every minute locally); a run is due when the most recent scheduled slot is newer than the
last slot we already ran. Missed slots (laptop asleep, Actions delayed) run once on the next
tick - never twice."""
from __future__ import annotations

from datetime import datetime, timedelta

from .config import IST

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _slots_for_day(day: datetime, sched: dict) -> list[datetime]:
    freq = sched["frequency"]
    hh, mm = (int(x) for x in sched["time_ist"].split(":"))
    base = day.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if freq == "manual":
        return []
    if freq == "weekdays" and day.weekday() >= 5:
        return []
    if freq == "weekly" and DAYS[day.weekday()] != sched.get("weekly_day", "mon"):
        return []
    if freq == "twice_daily":
        return [base, base + timedelta(hours=12)] if hh < 12 else [base - timedelta(hours=12), base]
    return [base]


def last_slot(sched: dict, now: datetime | None = None) -> datetime | None:
    now = (now or datetime.now(IST)).astimezone(IST)
    for back in range(0, 8):
        day = now - timedelta(days=back)
        slots = [s for s in _slots_for_day(day, sched) if s <= now]
        if slots:
            return max(slots)
    return None


def next_slot(sched: dict, now: datetime | None = None) -> datetime | None:
    now = (now or datetime.now(IST)).astimezone(IST)
    for ahead in range(0, 8):
        day = now + timedelta(days=ahead)
        slots = [s for s in _slots_for_day(day, sched) if s > now]
        if slots:
            return min(slots)
    return None


def is_due(sched: dict, last_ran_slot_iso: str | None, now: datetime | None = None,
           max_lateness: timedelta = timedelta(hours=20)) -> datetime | None:
    """Return the slot to run now, or None. Slots older than max_lateness are skipped
    (e.g. laptop was off for days) - the next 'Get latest' still catches up on papers."""
    now = (now or datetime.now(IST)).astimezone(IST)
    slot = last_slot(sched, now)
    if slot is None or now - slot > max_lateness:
        return None
    if last_ran_slot_iso and datetime.fromisoformat(last_ran_slot_iso) >= slot:
        return None
    return slot
