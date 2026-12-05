"""Which days a task occurs on, and which occurrence a day is.

Pure functions of a task dict and a calendar date. The caller works out "today" in the family's
timezone and passes the date in, so a daylight-saving change cannot move or skip a day: nothing
here reads a clock or does arithmetic on instants.

A task's `recurrence` holds a `kind` and the fields that kind uses (see doc/prd-household-modules.md
section 4.1). The occurrence index counts occurrences, never days of the year: it is the number of
occurrences in the half-open span from the anchor up to the day. The anchor is `recurrence.start`
when set (the task editor writes it for "every few days" tasks, from the Start day), otherwise a
fixed date, so an index never depends on the year boundary.

A task also has an effective start, `start` else `created` (both on the task, not the recurrence),
and is never due before it. That boundary only filters days: it never moves the anchor, so rotation
and interval cadence are the same with or without it.

A repeating task may also have an `end` (on the task), the last day it is due. It filters days in
the same way. A `once` task has a single day already, so no `end` applies to it.
"""

import calendar
from datetime import date, datetime, timedelta

KINDS = ("daily", "weekdays", "interval", "monthly_day", "monthly_nth", "once")

# Fixed anchor for kinds with no start date. Any date works; it only has to never change.
EPOCH = date(2000, 1, 1)


def _as_date(value) -> date | None:
    """A date from a `date`, a timestamp or an ISO string (YAML gives any); else None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _month_last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _monthly_date(rec: dict, year: int, month: int) -> date | None:
    """The one occurrence in a month, or None when the rule is malformed.

    A day number the month lacks falls on the month's last day.
    """
    last = _month_last_day(year, month)
    if rec["kind"] == "monthly_day":
        day = rec.get("day")
        if not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 31:
            return None
        return date(year, month, min(day, last))
    nth, weekday = rec.get("nth"), rec.get("weekday")
    if nth not in (1, 2, 3, 4, -1) or not isinstance(weekday, int) or not 0 <= weekday <= 6:
        return None
    if nth == -1:
        end = date(year, month, last)
        return end - timedelta(days=(end.weekday() - weekday) % 7)
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))


def _weekdays(rec: dict) -> frozenset[int]:
    days = rec.get("days") or ()
    return frozenset(d for d in days if isinstance(d, int) and 0 <= d <= 6)


def _every(rec: dict) -> int:
    every = rec.get("every")
    return every if isinstance(every, int) and not isinstance(every, bool) and every >= 1 else 1


def effective_start(task: dict) -> date | None:
    """The first day the task may be due: its explicit `start`, else its `created` day.

    None for a task with neither, which stays due on every day its rule allows. An unreadable
    `start` counts as unset, so a bad value never hides a task.
    """
    return _as_date(task.get("start")) or _as_date(task.get("created"))


def _rule(task: dict) -> dict:
    """The task's recurrence; empty when it is missing or not a mapping."""
    rec = task.get("recurrence")
    return rec if isinstance(rec, dict) else {}


def first_day(task: dict) -> date | None:
    """The first day the task could be due: its effective start, or for an interval the first day
    on its cadence from then. None for an interval whose next day is beyond the calendar.
    """
    first, rec = effective_start(task), _rule(task)
    anchor = _as_date(rec.get("start")) if rec.get("kind") == "interval" else None
    if anchor is None:
        return first
    if first is None or first <= anchor:
        return anchor
    every = _every(rec)
    try:
        return anchor + timedelta(days=((first - anchor).days + every - 1) // every * every)
    except OverflowError:
        return None


def effective_end(task: dict) -> date | None:
    """The last day the task may be due, or None when it does not end.

    None too for a `once` task, and for an unreadable `end`, so a bad value never hides a task.
    """
    if _rule(task).get("kind") == "once":
        return None
    return _as_date(task.get("end"))


def occurs_on(task: dict, day: date) -> bool:
    """Whether the task is due on `day`. A malformed rule never occurs."""
    first = effective_start(task)
    if first is not None and day < first:
        return False
    last = effective_end(task)
    if last is not None and day > last:
        return False
    rec = _rule(task)
    kind = rec.get("kind")
    if kind == "daily":
        return True
    if kind == "weekdays":
        return day.weekday() in _weekdays(rec)
    if kind == "interval":
        start = _as_date(rec.get("start"))
        return start is not None and day >= start and (day - start).days % _every(rec) == 0
    if kind in ("monthly_day", "monthly_nth"):
        return _monthly_date(rec, day.year, day.month) == day
    if kind == "once":
        return _as_date(rec.get("date")) == day
    return False


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def _count_before(rec: dict, anchor: date, day: date) -> int:
    """Occurrences d with anchor <= d < day, for anchor <= day."""
    span = (day - anchor).days
    kind = rec["kind"]
    if kind == "daily":
        return span
    if kind == "weekdays":
        chosen = _weekdays(rec)
        whole, rest = divmod(span, 7)
        partial = sum(1 for i in range(rest) if (anchor + timedelta(days=whole * 7 + i)).weekday() in chosen)
        return whole * len(chosen) + partial
    if kind == "interval":
        every = _every(rec)
        return (span + every - 1) // every
    # Monthly kinds have exactly one occurrence per month.
    months = _months_between(anchor, day) + 1
    first = _monthly_date(rec, anchor.year, anchor.month)
    last = _monthly_date(rec, day.year, day.month)
    if first is None or last is None:
        return 0
    return months - (first < anchor) - (last >= day)


def occurrence_index(task: dict, day: date) -> int:
    """How many occurrences come before `day`, counted from the recurrence's anchor.

    On an occurrence day this is that occurrence's zero-based number, so it is what rotation
    divides. A `once` task has one occurrence, so its index is 0. A day before the anchor counts
    backwards, so the sequence stays consistent either side of it.
    """
    rec = task.get("recurrence") or {}
    if rec.get("kind") == "once" or rec.get("kind") not in KINDS:
        return 0
    anchor = _as_date(rec.get("start")) or EPOCH
    if day >= anchor:
        return _count_before(rec, anchor, day)
    return -_count_before(rec, day, anchor)
