"""The task editor's recurrence and assignment, as a form shows them and as a task stores them.

Pure: the caller passes the family's `today` and a posted form (anything with `get` and `getlist`).
Problems are returned as field name -> plain-English message, never raised, so the editor can show
every one at once.
"""

from datetime import date

from .recurrence import KINDS, effective_end, first_day

WEEKDAYS = [0, 1, 2, 3, 4]
WEEKEND = [5, 6]
MAX_EVERY = 365
FIXED, ROTATE, ANYONE, EVERYONE = "fixed", "rotate", "anyone", "everyone"
MODES = (FIXED, ROTATE, ANYONE, EVERYONE)
# The modes that name people in order, so a job with nobody listed is skipped.
NAMED_MODES = (FIXED, ROTATE)

# What the editor offers, in order. Weekdays and Weekends are presets of the stored "weekdays" kind.
RECURRENCE_CHOICES = (
    ("daily", "Every day"), ("weekdays", "Weekdays"), ("weekends", "Weekends"),
    ("days", "Chosen days"), ("interval", "Every few days"),
    ("monthly_day", "Monthly, on a date"), ("monthly_nth", "Monthly, on a weekday"),
    ("once", "Once"),
)
MODE_CHOICES = (
    (FIXED, "One person", "Always the first person in the list below."),
    (ROTATE, "Taking turns", "Passes it on each time it comes up, in the order below."),
    (ANYONE, "Anyone", "Shown for the whole family; whoever does it ticks it."),
    (EVERYONE, "Everyone", "Each person has their own tick."),
)
NTH_CHOICES = ((1, "First"), (2, "Second"), (3, "Third"), (4, "Fourth"), (-1, "Last"))
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _int(value):
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _iso(value):
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        return None


def recurrence_state(rec, today):
    """The values the form's recurrence controls start with, for a stored rule (or none)."""
    rec = rec if isinstance(rec, dict) else {}
    kind = rec.get("kind") if rec.get("kind") in KINDS else "daily"
    days = sorted({d for d in rec.get("days") or [] if isinstance(d, int) and 0 <= d <= 6})
    if kind == "weekdays":
        kind = "weekdays" if days == WEEKDAYS else "weekends" if days == WEEKEND else "days"
    every = rec.get("every")
    # A stored interval with no usable number comes up daily; a new one is offered every 2 days.
    fallback = 1 if kind == "interval" else 2
    nth, weekday, day = rec.get("nth"), rec.get("weekday"), rec.get("day")
    return {
        "kind": kind,
        "days": days,
        "every": every if isinstance(every, int) and 1 <= every <= MAX_EVERY else fallback,
        "day": day if isinstance(day, int) and 1 <= day <= 31 else 1,
        "nth": nth if nth in (1, 2, 3, 4, -1) else 1,
        "weekday": weekday if isinstance(weekday, int) and 0 <= weekday <= 6 else 0,
        "date": _iso(rec.get("date") or "") or "",
    }


def recurrence_from_form(form, anchor):
    """The rule a posted form describes, with the problems that stop it being stored.

    `anchor` is the day an "every few days" rule counts from (`interval_anchor`).
    """
    kind = form.get("rec_kind", "")
    if kind == "daily":
        return {"kind": "daily"}, {}
    if kind == "weekdays":
        return {"kind": "weekdays", "days": list(WEEKDAYS)}, {}
    if kind == "weekends":
        return {"kind": "weekdays", "days": list(WEEKEND)}, {}
    if kind == "days":
        days = sorted({d for d in map(_int, form.getlist("rec_days")) if d is not None and 0 <= d <= 6})
        if not days:
            return {}, {"rec_days": "Choose at least one day of the week."}
        return {"kind": "weekdays", "days": days}, {}
    if kind == "interval":
        every = _int(form.get("rec_every", ""))
        if every is None or not 1 <= every <= MAX_EVERY:
            return {}, {"rec_every": f"Choose a number of days from 1 to {MAX_EVERY}."}
        return {"kind": "interval", "every": every, "start": str(anchor)}, {}
    if kind == "monthly_day":
        day = _int(form.get("rec_day", ""))
        if day is None or not 1 <= day <= 31:
            return {}, {"rec_day": "Choose a day of the month from 1 to 31."}
        return {"kind": "monthly_day", "day": day}, {}
    if kind == "monthly_nth":
        nth, weekday = _int(form.get("rec_nth", "")), _int(form.get("rec_weekday", ""))
        if nth not in (1, 2, 3, 4, -1):
            return {}, {"rec_nth": "Choose first, second, third, fourth or last."}
        if weekday is None or not 0 <= weekday <= 6:
            return {}, {"rec_weekday": "Choose a day of the week."}
        return {"kind": "monthly_nth", "nth": nth, "weekday": weekday}, {}
    if kind == "once":
        day = _iso(form.get("rec_date", ""))
        if day is None:
            return {}, {"rec_date": "Choose the day it happens, like 2026-12-24."}
        return {"kind": "once", "date": day}, {}
    return {}, {"rec_kind": "Choose how often it comes up."}


def draft_state(form, today):
    """The recurrence controls as posted, kept as typed so a refused form redisplays unchanged."""
    state = recurrence_state(None, today)
    kind = form.get("rec_kind", "")
    state["kind"] = kind if kind in dict(RECURRENCE_CHOICES) else "daily"
    state["days"] = sorted({d for d in map(_int, form.getlist("rec_days")) if d is not None and 0 <= d <= 6})
    for name, key in (("every", "rec_every"), ("day", "rec_day"), ("date", "rec_date")):
        if key in form:
            state[name] = form.get(key, "").strip()
    for name, key in (("nth", "rec_nth"), ("weekday", "rec_weekday")):
        value = _int(form.get(key, ""))
        if value is not None:
            state[name] = value
    return state


def _day_from_form(form, field, existing, label):
    """An optional day box. A blank box clears the day; a form without the box keeps it."""
    if field not in form:
        return existing, {}
    raw = form.get(field, "").strip()
    if not raw:
        return "", {}
    day = _iso(raw)
    if day is None:
        return raw, {field: f"The {label} should look like 2026-03-15, or leave it empty."}
    return day, {}


def start_from_form(form, today, existing):
    """The task's explicit start for a posted form, with the problem that stops it being stored.

    A blank box clears it, so the creation day applies. A form with no start box leaves the stored
    start alone.
    """
    return _day_from_form(form, "task_start", existing, "start day")


def start_box(task):
    """What the Start day box shows for a stored task.

    That is its explicit start, except for an "every few days" task whose cadence first comes up on
    another day than its effective start: the box then shows that day, the one that matters.
    """
    first = first_day(task)
    if first is not None and first.isoformat() != effective_start(task.get("start"), task.get("created")):
        return first.isoformat()
    return _iso(task.get("start") or "") or ""


def _box_untouched(form, stored):
    return "task_start" not in form or form.get("task_start", "").strip() == start_box(stored)


def _keeps_anchor(form, stored, today):
    """Whether a posted form leaves a stored interval's cadence alone."""
    rec = stored.get("recurrence")
    return bool(isinstance(rec, dict) and rec.get("kind") == "interval"
                and _iso(rec.get("start") or "")
                and _int(form.get("rec_every", "")) == recurrence_state(rec, today)["every"]
                and _box_untouched(form, stored))


def start_to_store(form, kind, stored, start, today):
    """The explicit start to save, given the Start day `start` read from a posted form.

    An untouched box may show a day worked out from an interval's cadence, which nobody chose, so
    the stored start is kept. A new cadence counts from the box, so then its day is stored. A form
    carrying `rec_start` has a Start day box that shows the stored start alone.
    """
    stored = stored or {}
    if "rec_start" in form or not _box_untouched(form, stored):
        return start
    if kind == "interval" and not _keeps_anchor(form, stored, today):
        return start
    return stored.get("start") or ""


def interval_anchor(form, stored, start, created, today):
    """The day an "every few days" rule counts from, for a posted form.

    A stored interval keeps its own while neither the interval nor the Start day box is changed, so
    saving a task never moves its days or turns. Otherwise it counts from the Start day, else the
    creation day, else today. A form carrying `rec_start`, a first-day box of the interval's own,
    says which day itself, so an editor left open across an upgrade saves what it shows.
    """
    stored = stored or {}
    if "rec_start" in form:
        return _iso(form.get("rec_start", "")) or today.isoformat()
    if _keeps_anchor(form, stored, today):
        return _iso(stored["recurrence"]["start"])
    return effective_start(start, created) or today.isoformat()


def end_from_form(form, kind, existing):
    """The task's end day for a posted form, with the problem that stops it being stored.

    `kind` is the recurrence kind the task will have. A `once` task takes no end day, so nothing
    in the box is checked; it is still returned, for a refused form to redisplay.
    """
    if kind == "once":
        return form.get("task_end", existing), {}
    return _day_from_form(form, "task_end", existing, "end day")


def end_problem(end, task):
    """An end day before the task's first day would leave no day it could be due."""
    last, first = _iso(end or ""), first_day(task)
    if last and first and last < first.isoformat():
        words = first.strftime("%-d %B %Y")
        return {"task_end": f"That day is before the task starts on {words}. Choose a later "
                            "day, or leave it empty."}
    return {}


def effective_start(start, created):
    """The ISO day a task starts on: the explicit `start`, else `created`, else None."""
    return _iso(start or "") or _iso(created or "")


def once_problem(rec, first):
    """A one-off scheduled before its effective start can never come up, so it is refused."""
    if rec.get("kind") == "once" and first and rec["date"] < first:
        words = date.fromisoformat(first).strftime("%-d %B %Y")
        return {"rec_date": f"That day is before the task starts on {words}. Choose a later "
                            "day, or move the start day back."}
    return {}


def _ordinal(n):
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def ended_on(task, today):
    """The end day of a task that has finished, or None while it can still come up."""
    last = effective_end(task)
    return last if last and last < today else None


def describe(rec, today):
    """A recurrence in words for the list page: "Every day", "Weekends", "Every 3 days"."""
    state = recurrence_state(rec, today)
    kind = state["kind"]
    if kind == "daily":
        return "Every day"
    if kind == "weekdays":
        return "Weekdays"
    if kind == "weekends":
        return "Weekends"
    if kind == "days":
        return ", ".join(DAY_NAMES[d][:3] for d in state["days"]) or "No days chosen"
    if kind == "interval":
        return "Every day" if state["every"] == 1 else f"Every {state['every']} days"
    if kind == "monthly_day":
        return f"Monthly, on the {_ordinal(state['day'])}"
    if kind == "monthly_nth":
        nth = dict(NTH_CHOICES)[state["nth"]].lower()
        return f"Monthly, on the {nth} {DAY_NAMES[state['weekday']]}"
    return f"Once, {state['date']}" if state["date"] else "Once"
