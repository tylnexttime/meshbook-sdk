"""Time handling for every datetime the SDK puts on the wire.

The contract (PLAN 2026-10-19, "Times"): every datetime sent is ISO 8601
WITH an offset, and every date is ``YYYY-MM-DD``. A naive datetime is
refused here with a clear error rather than guessed at: the SDK runs on
servers, Pis and laptops in every zone, and "the machine's local zone" is
a decision only the caller (or the CLI, which says out loud which zone it
used) can make.
"""
from __future__ import annotations

import datetime as _dt
import functools
import re
import zoneinfo
from typing import Any

from .errors import MeshbookError

_NAIVE_HINT = (
    "meshbook never guesses a time zone. Pass a timezone-aware datetime, e.g. "
    "datetime(2026, 10, 20, 9, 0, tzinfo=ZoneInfo('Australia/Sydney')), "
    "datetime.now().astimezone(), or an ISO string with an offset such as "
    "'2026-10-20T09:00:00+11:00'."
)


#: A date-time ending in a compact offset: ``+11``, ``+1100`` or ``-0930``
#: after a time of day. Python 3.10's fromisoformat accepts only ``+HH:MM``
#: (critique C-34: a 3.10 agent passing ``+1100`` was told its value was
#: not ISO 8601), so these are rewritten to ``+HH:MM`` first. The time part
#: is required, so a bare date such as ``2026-10-20`` is never touched.
_COMPACT_OFFSET = re.compile(
    r"^(?P<body>.*[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?)"
    r"(?P<sign>[+-])(?P<hh>\d{2})(?::?(?P<mm>\d{2}))?$"
)


def _normalise_offset(text: str) -> str:
    m = _COMPACT_OFFSET.match(text)
    if not m:
        return text
    return f"{m['body']}{m['sign']}{m['hh']}:{m['mm'] or '00'}"


def _parse_iso(value: str, field: str) -> _dt.datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"  # fromisoformat only learned 'Z' in 3.11
    text = _normalise_offset(text)
    try:
        return _dt.datetime.fromisoformat(text)
    except ValueError:
        raise MeshbookError(
            "bad_datetime", f"{field}={value!r} is not an ISO 8601 date-time. {_NAIVE_HINT}"
        ) from None


def parse_datetime(value: Any, field: str = "time") -> _dt.datetime:
    """An aware datetime from a datetime or an ISO 8601 string with an offset.

    Accepts ``Z``, ``+HH:MM``, ``+HHMM`` and ``+HH`` on every supported
    Python (3.10 included). ``naive_datetime`` without an offset,
    ``bad_datetime`` for anything else. The public spelling of the rule the
    SDK applies to every date-time it sends (and the one wrappers should use
    for what the server sends back).
    """
    return aware(value, field)


def utc_label(value: Any) -> str:
    """A server time as ``YYYY-MM-DD HH:MM:SS`` in UTC (19 characters).

    The column meshbook-cli and meshbook-mcp print for chat and
    notification times (critique C-13). They used to cut the first 19
    characters of the ISO string, which is UTC only because the server
    happens to send ``+00:00``; this CONVERTS to UTC first, so the label is
    UTC whatever offset arrives. Say "UTC" wherever it is shown. ``""`` for
    an empty value; an unparseable one is returned cut to 19 characters, as
    before.
    """
    if value is None or value == "":
        return ""
    try:
        when = aware(value, "time")
    except MeshbookError:
        return str(value)[:19].replace("T", " ")
    return when.astimezone(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def in_zone(value: Any, tz: Any = None) -> _dt.datetime:
    """A server time converted to zone *tz* (an IANA name, a ``tzinfo``, or
    None for this machine's local zone). For a "local time" view next to the
    UTC label; the result is aware, so ``.isoformat()`` keeps the offset."""
    when = aware(value, "time")
    if tz is None:
        return when.astimezone()
    if isinstance(tz, _dt.tzinfo) and not isinstance(getattr(tz, "key", None), str):
        return when.astimezone(tz)
    name = iana_zone(tz, "tz")
    try:
        zone = _load_zone(name)
    except (KeyError, ValueError, OSError):
        raise MeshbookError(
            "bad_argument",
            f"tz={name!r} cannot be loaded on this machine (no time zone database): "
            "pip install tzdata.",
        ) from None
    return when.astimezone(zone)


def iso_datetime(value: Any, field: str) -> str:
    """A timezone-aware datetime (or an ISO string with an offset) → ISO 8601.

    Raises ``naive_datetime`` for a datetime without tzinfo (or a string
    without an offset), ``bad_datetime`` for anything else.
    """
    if isinstance(value, _dt.datetime):
        dt = value
    elif isinstance(value, _dt.date):
        raise MeshbookError(
            "bad_datetime",
            f"{field} needs a date-time, got the date {value.isoformat()}. {_NAIVE_HINT}",
        )
    elif isinstance(value, str):
        dt = _parse_iso(value, field)
    else:
        raise MeshbookError(
            "bad_datetime", f"{field} must be a datetime or ISO string, got {type(value).__name__}."
        )
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise MeshbookError("naive_datetime", f"{field} has no time zone. {_NAIVE_HINT}")
    return dt.isoformat()


def aware(value: Any, field: str) -> _dt.datetime:
    """Like :func:`iso_datetime` but returns the parsed aware datetime."""
    return _dt.datetime.fromisoformat(iso_datetime(value, field))


def iso_date(value: Any, field: str) -> str:
    """A ``date`` (or ``'YYYY-MM-DD'``) → ``'YYYY-MM-DD'``.

    A ``datetime`` is refused: which zone's calendar day it means is
    exactly the ambiguity this module exists to stop.
    """
    if isinstance(value, _dt.datetime):
        raise MeshbookError(
            "bad_date",
            f"{field} is a date (YYYY-MM-DD), not a date-time; pass value.date() "
            "in the zone you mean.",
        )
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, str):
        try:
            return _dt.date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            raise MeshbookError("bad_date", f"{field}={value!r} is not YYYY-MM-DD.") from None
    raise MeshbookError(
        "bad_date", f"{field} must be a date or 'YYYY-MM-DD', got {type(value).__name__}."
    )


def due_fields(value: Any) -> dict[str, Any]:
    """A task's ``due``: a date → ``dueDate``; an aware datetime → ``dueAt``.

    ``None`` clears both (only meaningful on update). A string of exactly
    ``YYYY-MM-DD`` is a date; any other string must be an ISO date-time
    with an offset.
    """
    if value is None:
        return {"dueDate": None, "dueAt": None}
    if isinstance(value, _dt.datetime):
        return {"dueAt": iso_datetime(value, "due")}
    if isinstance(value, _dt.date):
        return {"dueDate": value.isoformat()}
    if isinstance(value, str) and len(value.strip()) == 10:
        return {"dueDate": iso_date(value, "due")}
    return {"dueAt": iso_datetime(value, "due")}


# ─── IANA zone names (recurrence tzid, list tz) ────────────────────────

# Zone names are ASCII path segments: letters, digits, _ + - (Etc/GMT+10,
# America/Port-au-Prince). No dots, so no "..", and no leading or trailing
# slash: a name of this shape can never walk out of a tz directory.
_IANA_SHAPE = re.compile(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*$")


def _load_zone(name: str) -> Any:
    """zoneinfo's lookup, behind a seam the tests can replace."""
    return zoneinfo.ZoneInfo(name)


@functools.lru_cache(maxsize=1)
def _zone_db_available() -> bool:
    """Does this Python have a tz database at all? Stock Windows Pythons
    have none (no system zoneinfo, and ``tzdata`` is not installed), and
    there every lookup fails, real zone or not."""
    try:
        zoneinfo.ZoneInfo("UTC")
    except (KeyError, ValueError, OSError):
        return bool(zoneinfo.available_timezones())
    return True


def iana_zone(value: Any, field: str = "tzid") -> str:
    """An IANA zone name (or a ``zoneinfo.ZoneInfo``) → the name, checked.

    ``bad_argument`` for anything that is not a zone name, and for an
    unknown zone when this machine has a tz database to check against.
    Without one (stock Windows Python with no ``tzdata``) only the shape is
    checked and the server's ``invalid_timezone`` is the backstop:
    refusing every zone there would refuse the real ones too.
    ``pip install tzdata`` gives such a machine full checking.
    """
    key = getattr(value, "key", value)
    if not isinstance(key, str) or not key.strip():
        raise MeshbookError(
            "bad_argument",
            f"{field} must be an IANA time zone name such as 'Australia/Sydney', got {value!r}.",
        )
    name = key.strip()
    if not _IANA_SHAPE.match(name):
        raise MeshbookError(
            "bad_argument",
            f"{field}={name!r} is not an IANA time zone name (like 'Australia/Sydney').",
        )
    try:
        _load_zone(name)
    except (KeyError, ValueError, OSError):
        if _zone_db_available():
            raise MeshbookError(
                "bad_argument",
                f"Unknown time zone {field}={name!r}. Use an IANA name such as "
                "'Australia/Sydney' or 'Europe/Warsaw'.",
            ) from None
    return name
