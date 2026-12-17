"""Reading and writing config.yaml.

The settings UI writes this file back, so loads and saves go through ruamel's
round-trip mode: your comments and key order survive an edit made from a phone.
"""

import logging
import os
import secrets
import tempfile
from datetime import datetime
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from .calendars import addresses, zone
from .clock import CLOCKS, DEFAULT_CLOCK
from .week import week_start_of

log = logging.getLogger(__name__)

# How a screen behaves when its link says nothing. Keys are named like the link's
# query so the two read as one thing; see `dinkydash/pages.py`.
SCREEN_MODES = ("static", "touch")
# Faster than five seconds is not readable; slower than an hour is no rotation.
MIN_INTERVAL = 5
MAX_INTERVAL = 3600
DEFAULT_INTERVAL = 30
SCREEN_DEFAULTS = {"mode": "static", "page": "main", "rotate": False, "every": DEFAULT_INTERVAL}

DEFAULTS = {
    "family_name": "Our family",
    "timezone": "UTC",
    # Beside the timezone because the two are read together: one decides what a
    # time *is*, the other how it is written.
    "clock": DEFAULT_CLOCK,
    "location": "",
    # The day the week page starts on; see dinkydash/week.py.
    "week_start": "sunday",
    "theme": "dark",
    "calendars": [],
    "people": [],
    "pets": [],
    "tasks": [],
    "special_dates": [],
    "claude_model": "claude-haiku-4-5",
    "max_tokens": 1024,
    "calendar_days_ahead": 14,
    "history_days": 30,
    # Read only by `generate.py --tick`. A plain run still does both at once.
    "refresh_minutes": 60,
    "brief_time": "06:00",
    # Storage-layer keys read by FileStore to locate generated files.
    "data_file": "dashboard_data.json",
    "content_history_file": "content_history.json",
}

THEMES = ("light", "dark")
# A missing or unrecognised value resolves to this; a saved "light" or "dark"
# keeps its meaning. One setting drives the dashboard, the settings UI and the
# phone page.
DEFAULT_THEME = "dark"

# The page colour of each theme, for the browser chrome (`theme-color`) and a
# saved app's splash. They are the `--bg` tokens in web/templates/_theme.html,
# and tests/test_theme.py keeps the two in step.
THEME_COLOURS = {"dark": "#1a1b26", "light": "#e1e2e7"}


def theme_of(config):
    """The theme a page is drawn in: the saved choice, else the default."""
    setting = (config or {}).get("theme")
    return setting if setting in THEMES else DEFAULT_THEME

# The modules a family can switch off. Switching one off hides what it owns and
# keeps its data, so the data keys stay in the config whatever these say.
FEATURE_DEFAULTS = {"tasks": True, "special_dates": True, "shopping": False}

# Avatar colours the dashboard and the settings UI both understand. Names rather
# than hex so a theme change doesn't strand a colour nobody can read.
AVATAR_COLORS = ("purple", "blue", "green", "pink", "orange", "amber", "teal")

# The lists the settings UI edits. Every item in them carries a stable `id`.
LIST_KEYS = ("people", "pets", "tasks", "special_dates", "calendars")

# Limits on what a family can add. Enforced where a task is saved, so a hand-edited file can
# exceed them without breaking the dashboard.
MAX_TASKS = 40
MAX_TITLE_LENGTH = 80

# The mark on a person or pet the app invented rather than a family typed
# (see `starter_config`). The settings form drops it the first time that item
# is saved, so "still marked" means exactly "never touched" — which is what
# `invented_names` and `is_set_up` read, and what holds the first brief back.
INVENTED = "invented"

# Ids are short and typed by nobody, but they end up in URLs and get read aloud
# when something goes wrong, so leave out the characters that look like others.
ID_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
ID_LENGTH = 8

# A screen URL is read off a television and typed on a remote, so it uses the
# same unambiguous alphabet — 12 characters of it is about 59 bits, and the
# route rate-limits misses. The column allows 10 to 32.
SCREEN_TOKEN_LENGTH = 12


def quoted(value):
    """A string that stays quoted when the file is written back.

    `06:00` is a plain string to ruamel's resolver but a sexagesimal integer to
    a YAML 1.1 one, and config.yaml is meant to be editable by hand with
    whatever parser the reader has. So `brief_time` is written the way
    config.example.yaml documents it — in quotes.
    """
    return DoubleQuotedScalarString(str(value))


def _yaml():
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096  # don't rewrap long iCal URLs onto continuation lines
    # Indent list items under their key, the way the example file is written —
    # otherwise the first save from the UI re-indents the whole file and every
    # later diff is noise.
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def config_path():
    """Where config.yaml lives. Override with DINKYDASH_CONFIG."""
    return Path(os.environ.get("DINKYDASH_CONFIG", "config.yaml")).expanduser()


class ConfigError(ValueError):
    """The config file is in a shape this version does not read; the message says what to do."""


LEGACY_CHORES_MESSAGE = (
    "config.yaml has a `recurring` chore list, which this version does not read. Nothing has "
    "been changed. Re-enter each chore as an entry under `tasks` (see config.example.yaml), then "
    "delete `recurring`. doc/upgrading.md describes the supported format."
)


def load_config(path=None):
    """Load config.yaml, applying defaults and migrating old shapes."""
    path = Path(path) if path else config_path()
    with open(path) as f:
        raw = _yaml().load(f) or {}
    return with_defaults(raw)


def save_config(config, path=None):
    """Write config.yaml atomically, preserving comments and key order."""
    path = Path(path) if path else config_path()
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            _yaml().dump(config, f)
        os.replace(tmp, str(path))
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    log.info("Wrote %s", path)


def with_defaults(raw):
    """Fill in defaults and migrate older shapes in place.

    Raises `ConfigError` for a `recurring` chore list: it has no safe automatic reading, and
    dropping it would delete the family's chores without a word.
    """
    config = raw
    if "recurring" in config:
        raise ConfigError(LEGACY_CHORES_MESSAGE)
    for key, value in DEFAULTS.items():
        if config.get(key) is None:
            config[key] = [] if isinstance(value, list) else value

    # A single calendar_url becomes the first entry in `calendars`, and the
    # global calendar_filter_emails that went with it becomes that entry's
    # `shared_with`. The old key meant what the new one means — show me the
    # events my partner is on — but it was one filter for the one URL, so it
    # only has a home when that URL is what is being migrated.
    legacy_url = config.pop("calendar_url", None)
    legacy_filter = addresses(config.pop("calendar_filter_emails", None))
    if legacy_url and not config["calendars"]:
        feed = {"label": "Calendar", "url": legacy_url, "enabled": True}
        if legacy_filter:
            feed["shared_with"] = legacy_filter
        config["calendars"] = [feed]
        log.info("Migrated calendar_url into calendars[]")
    elif legacy_filter:
        log.warning(
            "Ignoring calendar_filter_emails: it was one filter for one calendar_url. "
            "Put the addresses under `shared_with` on the calendar they were meant for."
        )

    if config.get("theme") not in THEMES:
        config["theme"] = DEFAULT_THEME
    config["week_start"] = week_start_of(config)

    # Each switch is coerced to a real boolean for the same reason as the
    # theme: a hand-edited file can hold anything, and a missing switch takes
    # its default so an install that predates the block looks as it did.
    features = config.get("features")
    features = features if isinstance(features, dict) else {}
    config["features"] = {
        name: features[name] if isinstance(features.get(name), bool) else default
        for name, default in FEATURE_DEFAULTS.items()
    }
    # Coerced rather than trusted for the same reason as the theme: this value
    # arrives from a hand-edited file or a jsonb column, and an unrecognised
    # one should fall back to the default rather than reach a formatter.
    if config.get("clock") not in CLOCKS:
        config["clock"] = DEFAULT_CLOCK
    config["screen_defaults"] = screen_defaults(config)

    return config


def screen_defaults(config):
    """The household's screen defaults, each value coerced to a usable one.

    A hand-edited file can hold anything, so a value that is not valid takes the
    built-in default. `page` is checked against the registry's keys only: a page
    that exists but is unavailable today falls back to the main one when a screen
    opens (`pages.initial_key`), so it is not rejected here.
    """
    from dinkydash import pages  # pages imports this module

    raw = config.get("screen_defaults")
    raw = raw if isinstance(raw, dict) else {}
    keys = {page.key for page in pages.REGISTRY}
    every = raw.get("every")
    return {
        "mode": raw.get("mode") if raw.get("mode") in SCREEN_MODES else SCREEN_DEFAULTS["mode"],
        "page": raw.get("page") if raw.get("page") in keys else SCREEN_DEFAULTS["page"],
        "rotate": raw["rotate"] if isinstance(raw.get("rotate"), bool) else SCREEN_DEFAULTS["rotate"],
        "every": (every if isinstance(every, int) and not isinstance(every, bool)
                  and MIN_INTERVAL <= every <= MAX_INTERVAL else SCREEN_DEFAULTS["every"]),
    }


def feature_on(config, name):
    """Whether the family has this module switched on."""
    return bool((config.get("features") or FEATURE_DEFAULTS).get(name, FEATURE_DEFAULTS[name]))


def new_id(taken=()):
    """A short id for a list item, avoiding any already in `taken`."""
    taken = set(taken)
    while True:
        value = "".join(secrets.choice(ID_ALPHABET) for _ in range(ID_LENGTH))
        if value not in taken:
            return value


def new_screen_token():
    """The unguessable part of a family's dashboard URL.

    A bearer credential: whoever holds it sees the dashboard, which is the whole
    point — a wall panel cannot sign in. Rotatable from the settings page, so
    this is called again rather than once per family for ever.
    """
    return "".join(secrets.choice(ID_ALPHABET)
                   for _ in range(SCREEN_TOKEN_LENGTH))


def starter_config():
    """What a brand-new family gets before they have typed anything.

    A dashboard with nothing on it looks broken rather than empty, and the first
    thing a parent sees should be the shape of the thing they signed up for —
    so this seeds the same invented family `config.example.yaml` documents:
    two children, a dog, two chores that rotate between them, and two
    countdowns. Every one of them is there to be replaced.

    **No calendar.** Not even an example URL. An iCal address is a password in
    a URL, and one that worked would put somebody else's appointments on a
    stranger's wall; one that did not would be a broken feed on a dashboard nobody
    has finished setting up yet. Adding the first calendar is the parent's
    first real act in the settings UI, and the per-provider help is written for
    exactly that moment.

    **The timezone is the default, which is UTC**, because guessing it from an
    IP address is wrong often enough to be worse than asking. It is the one
    setting that changes what the dashboard *says* — when today rolls over, and
    what time the brief is written — so the welcome on the settings home points
    at it first.

    Pure, and no clock: dates of birth are fixed like the example file's, and
    the ages computed from them move on their own. `ensure_ids` runs here so
    the settings UI can address a person the moment the family exists, rather
    than rewriting the document on first open.

    **Every invented person and pet is marked `invented: true`.** That mark is
    how the settings home knows what still has to be replaced, and how the
    tick knows not to write a brief about children who do not exist
    (`is_set_up`). Saving the item from the settings form clears it, so the
    mark says "never touched" and nothing else — a family who keeps the name
    Mia for a real Mia has still touched her.
    """
    config = with_defaults({
        "family_name": "Our family",
        "people": [
            {"name": "Mia", "date_of_birth": "2017-03-15",
             "avatar_emoji": "\U0001f996", "avatar_color": "purple",
             "interests": "dinosaurs, drawing, swimming", INVENTED: True},
            {"name": "Theo", "date_of_birth": "2019-06-20",
             "avatar_emoji": "\u26bd", "avatar_color": "blue",
             "interests": "football, lego", INVENTED: True},
        ],
        "pets": [
            {"name": "Biscuit", "type": "dog", "avatar_emoji": "\U0001f415",
             INVENTED: True},
        ],
        "special_dates": [
            {"title": "Christmas", "emoji": "\U0001f384", "date": "12/25"},
            {"title": "Summer holidays", "emoji": "\u2600\ufe0f", "date": "07/01"},
        ],
    })
    ensure_ids(config)
    mia, theo = (p["id"] for p in config["people"])
    for title, emoji, rotation in (("Set the table", "\U0001f37d", [mia, theo]),
                                   ("Feed Biscuit", "\U0001f9b4", [theo, mia])):
        config["tasks"].append({
            "title": title, "emoji": emoji, "recurrence": {"kind": "daily"},
            "assignment": {"mode": "rotate", "people": rotation, "offset": 0},
        })
    ensure_ids(config)
    # FileStore supplies its default paths when loading this starter config.
    for key in ("data_file", "content_history_file"):
        config.pop(key, None)
    return config


def ensure_ids(config):
    """Give every list item an id. True if any were added.

    A position is not an identity: delete the first person and everyone below
    renumbers, so an edit form opened a moment earlier now points at somebody
    else. Ids make the settings UI address a person rather than a slot, which
    is also what lets the same routes run over a database row later.

    Deliberately not part of load_config — loading must not rewrite the file,
    and the engine never looks at ids. The settings UI calls this and saves.
    """
    added = False
    for key in LIST_KEYS:
        items = config.get(key) or []
        taken = {item.get("id") for item in items if isinstance(item, dict)}
        for item in items:
            if not isinstance(item, dict) or item.get("id"):
                continue
            _add_id(item, new_id(taken))
            taken.add(item["id"])
            added = True
    return added


def _add_id(item, value):
    """Put the id first in the mapping.

    Appending looks tidier but breaks the file: ruamel hangs the blank line and
    comment that introduce the *next* section off the last item of this one, so
    an appended key lands underneath somebody else's heading. First is safe
    everywhere, and it is where a database would put it anyway.
    """
    insert = getattr(item, "insert", None)  # ruamel's CommentedMap has one
    if callable(insert):
        insert(0, "id", value)
    else:
        item["id"] = value


def find_item(items, item_id):
    """(index, item) for the item with this id, or (None, None)."""
    for index, item in enumerate(items or []):
        if isinstance(item, dict) and item.get("id") == item_id:
            return index, item
    return None, None


def tzinfo_for(config):
    return zone(config.get("timezone") or "UTC")


def now_for(config):
    """This moment on the family's own clock, not the server's."""
    return datetime.now(tzinfo_for(config))


def today_for(config):
    """Today's date in the family's own timezone, not the server's."""
    return now_for(config).date()


def people_names(config):
    return [p.get("name", "") for p in config.get("people", []) if p.get("name")]


def invented_names(config):
    """The people and pets the app invented that nobody has touched yet.

    `starter_config` marks each one, and the settings form drops the mark the
    first time that item is saved — so this is exactly "what is still somebody
    else's household", in the order the dashboard shows it. A config written by
    hand carries no marks and returns nothing, whatever the names in it: a
    real Mia born on the example's date is still theirs.
    """
    return [item["name"]
            for key in ("people", "pets")
            for item in config.get(key) or []
            if isinstance(item, dict) and item.get(INVENTED) and item.get("name")]


def timezone_is_set(config):
    """False while the timezone is still the default.

    The default is UTC, which is nobody's kitchen; a family that really lives
    on it picks its named zone. It is the one setting that changes what the
    dashboard *says* — when today rolls over, when the brief is written, and what
    time an appointment shows — so a dashboard is not set up until it is chosen.
    """
    return (config.get("timezone") or DEFAULTS["timezone"]) != DEFAULTS["timezone"]


def family_name_is_default(config):
    """True while the dashboard is still called "Our family".

    Nobody's family is actually called that, so a config carrying it has
    either never had the name changed or had it cleared back to blank — both
    read the same to a visitor looking at the dashboard, which is why the
    settings home nudges towards `settings.system` while this holds.
    """
    return (config.get("family_name") or DEFAULTS["family_name"]) == DEFAULTS["family_name"]


def is_set_up(config):
    """Is this a real family's dashboard yet?

    Two things have to be true: the invented household is gone, and the
    timezone has been chosen. Until then a brief would be written about
    children who do not exist, for a day that may not be theirs — so the
    tick holds the first one back (`schedule.brief_due`) and the settings
    home shows the set-up checklist instead of the daily controls
    (`web/setup.py`).

    **Pure and config-only**, so both ask the same question of the same
    data. There is no stored "onboarding step" to drift out of line with what
    the config actually holds.
    """
    return not invented_names(config) and timezone_is_set(config)


def drop_from_tasks(config, person_id):
    """A person removed from the settings leaves every assignment too.

    Their completions go with them (the store's concern); here only the config is touched.
    Edited in place so a flow-style list in config.yaml stays flow-style.
    """
    for task in config.get("tasks") or []:
        people = (task.get("assignment") or {}).get("people") or []
        for index in range(len(people) - 1, -1, -1):
            if people[index] == person_id:
                del people[index]
