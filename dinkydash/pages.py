"""The dashboard's pages, and how one screen is set up to show them.

Pure: the registry, a setup read from a link's query, and the choice of page.
Nothing here reads a clock or a file.

A screen's setup lives in its own link and in that screen's browser, so two
screens showing one household cannot change each other and there are no device
accounts to manage. The one thing stored is the household's `screen_defaults`
in `config.yaml` (`mode`, `page`, `rotate`, `every`): what a screen does when its
link says nothing. A link's own value always wins, and `link_query` writes a
value only when it differs from the default, so a saved link follows the
default for everything it leaves out. A page is added by appending a
`Page` to `REGISTRY`; the navigation, rotation and availability rules follow
without further change, and a page with nothing registered does not exist.
"""

from dataclasses import dataclass
from typing import Callable, Optional

from dinkydash.config import (DEFAULT_INTERVAL, MAX_INTERVAL, MIN_INTERVAL, SCREEN_DEFAULTS,
                              feature_on, screen_defaults)

MAIN = "main"


@dataclass(frozen=True)
class Page:
    """One dashboard page.

    `feature` ties it to a feature switch and `when` to any other condition on
    the config; either one failing makes the page unavailable. `template` is
    the partial that draws it, rendered inside the page's own section.
    """

    key: str
    label: str
    feature: Optional[str] = None
    when: Optional[Callable[[dict], bool]] = None
    template: Optional[str] = None


def _has_calendar(config):
    """Whether any calendar is switched on: the week page has nothing to show without one."""
    return any(isinstance(c, dict) and c.get("enabled", True) and c.get("url")
               for c in config.get("calendars") or [])


REGISTRY = (
    Page(MAIN, "Dashboard"),
    Page("week", "Week", when=_has_calendar, template="_week.html"),
    Page("shopping", "Shopping", feature="shopping", template="_shopping.html"),
)


def available(config, registry=None):
    """The pages this household can show, in order. The main dashboard is always one."""
    registry = REGISTRY if registry is None else registry
    shown = []
    for page in registry:
        if page.key != MAIN:
            if page.feature and not feature_on(config, page.feature):
                continue
            if page.when and not page.when(config):
                continue
        shown.append(page)
    return shown


@dataclass(frozen=True)
class Setup:
    """What one screen was set up to do."""

    touch: bool = False
    page: str = MAIN
    rotate: bool = False
    interval: int = DEFAULT_INTERVAL


def _interval(text):
    text = (text or "").strip()
    if not (text.isascii() and text.isdigit()) or len(text) > 6:
        return None
    value = int(text)
    return value if MIN_INTERVAL <= value <= MAX_INTERVAL else None


def parse_setup(args, defaults=None):
    """A setup from a link's query over the household defaults, and the problems found.

    `defaults` is `config.screen_defaults(config)`, passed in so this stays pure;
    without it the built-in defaults apply. A value the link carries wins over
    the default, and a missing one takes it. A value that is wrong never breaks
    the screen: it falls back to the default and is reported, so the setup page
    can say so and the dashboard still shows.
    """
    defaults = SCREEN_DEFAULTS if defaults is None else defaults
    problems = {}
    mode = (args.get("mode") or "").strip()
    if mode and mode not in ("touch", "static"):
        problems["mode"] = "Choose touch or no touch."
        mode = ""
    mode = mode or defaults["mode"]
    interval = defaults["every"]
    raw_interval = args.get("every")
    if raw_interval is not None and raw_interval.strip() != "":
        parsed = _interval(raw_interval)
        if parsed is None:
            problems["every"] = (f"Use a whole number of seconds from {MIN_INTERVAL} "
                                 f"to {MAX_INTERVAL}.")
        else:
            interval = parsed
    page = (args.get("page") or "").strip()
    if page and page not in {p.key for p in REGISTRY}:
        problems["page"] = "Choose one of the pages listed."
        page = ""
    rotate = (args.get("rotate") or "").strip()
    return Setup(
        touch=mode == "touch",
        page=page or defaults["page"],
        rotate=defaults["rotate"] if rotate == "" else rotate == "1",
        interval=interval,
    ), problems


def initial_key(wanted, shown):
    """The page to open on: the one asked for if it is available, else the main one."""
    keys = [page.key for page in shown]
    if wanted in keys:
        return wanted
    if MAIN in keys or not keys:
        return MAIN
    return keys[0]


def link_query(setup, defaults=None):
    """The query that makes a screen behave as `setup`.

    A value is written only when it differs from the household default, which
    is why a touch default needs `mode=static` and a rotating one `rotate=0`.
    The interval is never written with rotation off.
    """
    defaults = SCREEN_DEFAULTS if defaults is None else defaults
    query = {}
    if setup.touch != (defaults["mode"] == "touch"):
        query["mode"] = "touch" if setup.touch else "static"
    if setup.page != defaults["page"]:
        query["page"] = setup.page
    if setup.rotate != defaults["rotate"]:
        query["rotate"] = "1" if setup.rotate else "0"
    if setup.rotate and setup.interval != defaults["every"]:
        query["every"] = str(setup.interval)
    return query
