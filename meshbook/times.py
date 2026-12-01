"""meshbook.times — the SDK's time rules, public (0.4.4).

One implementation for every meshbook client, so the SDK, meshbook-cli and
meshbook-mcp read, print and compute times the same way:

* :func:`parse_datetime` — an aware datetime from a datetime or ISO 8601
  string (``Z``, ``+HH:MM``, ``+HHMM``, ``+HH``, on Python 3.10 too); a
  time without an offset is refused, never guessed (``naive_datetime``).
* :func:`iso_datetime` / :func:`iso_date` — what the SDK puts on the wire.
* :func:`utc_label` — a server time as ``YYYY-MM-DD HH:MM:SS`` **in UTC**
  (the chat/notification column; say "UTC" next to it).
* :func:`in_zone` — the same instant in a named zone or this machine's.
* :func:`iana_zone` — validate an IANA zone name.
* Calendar events (from :mod:`meshbook.resources.events`):
  :func:`default_end`, :func:`all_day_bounds`, :func:`add_days`,
  :func:`kept_end` / :class:`KeptEnd`, :func:`event_zone` — the default
  end, the all-day convention (midnight to midnight in the event's zone,
  counted on the calendar) and the end that keeps an event's length when
  its start moves.
"""
from __future__ import annotations

from ._times import (
    aware,
    due_fields,
    iana_zone,
    in_zone,
    iso_date,
    iso_datetime,
    parse_datetime,
    utc_label,
)
from .resources.events import (
    DEFAULT_DURATION,
    POINT_TYPES,
    KeptEnd,
    add_days,
    all_day_bounds,
    default_end,
    event_zone,
    kept_end,
)

__all__ = [
    "DEFAULT_DURATION",
    "POINT_TYPES",
    "KeptEnd",
    "add_days",
    "all_day_bounds",
    "aware",
    "default_end",
    "due_fields",
    "event_zone",
    "iana_zone",
    "in_zone",
    "iso_date",
    "iso_datetime",
    "kept_end",
    "parse_datetime",
    "utc_label",
]
