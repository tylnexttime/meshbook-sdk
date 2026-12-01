"""Calendar events — the app-native mesh calendar (CALENDAR-CONTRACT.md, 2026-10-19).

Mesh-scoped like everything else: per-call ``mesh=`` > ``Client(mesh=)`` >
``MESHBOOK_MESH`` > config. Every datetime is sent ISO 8601 WITH an offset
(naive datetimes are refused before the wire); dates are ``YYYY-MM-DD``.
No Microsoft Graph anywhere — these are meshbook's own events.

Every route here is in the server's published contract (PATCH, recurrence
and attendees included; none is marked pending in
:mod:`meshbook._endpoints`). The default-end, all-day and kept-duration
rules every meshbook client uses are :func:`default_end`,
:func:`all_day_bounds` and :func:`kept_end` below.
"""
from __future__ import annotations

import datetime as _dt
import zoneinfo
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from .. import vocab
from .._times import aware, iana_zone, iso_date, iso_datetime
from ..client import _is_uuid
from ..errors import MeshbookError
from ..models import ItemList
from ._base import UNSET, Namespace, as_dict, merge_fields, put, wrote

EVENT_TYPES = vocab.EVENT_TYPES
FREQUENCIES = vocab.RECURRENCE_FREQUENCIES
RESPONSES = vocab.ATTENDEE_RESPONSES
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def recurrence_rule(
    frequency: str,
    interval: int = 1,
    until: Any = None,
    *,
    count: int | None = None,
    by_weekday: Iterable[str] | None = None,
    by_month_day: Iterable[int] | None = None,
    tzid: Any = None,
) -> dict[str, Any]:
    """Build a RecurrenceIn body.

    ``frequency``: Daily / Weekly / Monthly / Yearly (any case), or
    ``fortnightly`` (= Weekly every 2). ``until`` (a date, inclusive) and
    ``count`` (occurrences, the first included) are mutually exclusive.
    ``by_weekday``: ``MO``…``SU`` (Monthly may carry an ordinal: ``3TH``,
    ``-1FR``); ``by_month_day``: 1..31 or -31..-1, Monthly only.
    ``tzid``: the IANA zone the series repeats in (RFC 5545 TZID), so a
    10:00 Sydney meeting stays at 10:00 across a DST change for every
    reader. Checked with zoneinfo (``bad_argument`` for an unknown zone;
    shape only on a machine with no tz database). Servers older than the
    tzid change ignore it and repeat on the UTC wall clock, as before.
    """
    freq = (frequency or "").strip().lower()
    if freq == "fortnightly":
        freq, interval = "weekly", interval * 2
    canon = {f.lower(): f for f in FREQUENCIES}.get(freq)
    if canon is None:
        raise MeshbookError(
            "bad_argument",
            f"frequency must be one of Daily, Weekly, Monthly, Yearly (or fortnightly), got {frequency!r}.",
        )
    if not isinstance(interval, int) or isinstance(interval, bool) or not 1 <= interval <= 999:
        raise MeshbookError("bad_argument", f"interval must be an int in 1..999, got {interval!r}.")
    if until is not None and count is not None:
        raise MeshbookError("bad_argument", "Pass until= or count=, not both.")
    body: dict[str, Any] = {"frequency": canon, "intervalN": interval}
    body["untilDate"] = iso_date(until, "until") if until is not None else None
    if count is not None:
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 1000:
            raise MeshbookError("bad_argument", f"count must be an int in 1..1000, got {count!r}.")
        body["countN"] = count
    if by_weekday is not None and by_month_day is not None:
        raise MeshbookError("bad_argument", "Pass by_weekday= or by_month_day=, not both.")
    if by_weekday is not None:
        days = [str(d).strip().upper() for d in by_weekday if str(d).strip()]
        if not days:
            raise MeshbookError("bad_argument", "by_weekday must not be empty.")
        for d in days:
            ordinal = d[:-2]
            if d[-2:] not in WEEKDAYS or (ordinal and not _is_ordinal(ordinal)):
                raise MeshbookError("bad_argument", f"Unknown weekday {d!r} (use MO..SU, or 3TH / -1FR).")
            if ordinal and canon != "Monthly":
                raise MeshbookError(
                    "bad_argument", f"An ordinal weekday ({d}) only makes sense with Monthly."
                )
        body["byWeekday"] = days
    if by_month_day is not None:
        if canon != "Monthly":
            raise MeshbookError("bad_argument", "by_month_day only makes sense with Monthly.")
        mdays = list(by_month_day)
        if not mdays:
            raise MeshbookError("bad_argument", "by_month_day must not be empty.")
        for md in mdays:
            if not isinstance(md, int) or isinstance(md, bool) or not (1 <= abs(md) <= 31):
                raise MeshbookError("bad_argument", f"by_month_day values are 1..31 or -31..-1, got {md!r}.")
        body["byMonthDay"] = mdays
    if tzid is not None:
        body["tzid"] = iana_zone(tzid, "tzid")
    return body


def _is_ordinal(text: str) -> bool:
    """``3`` or ``-1`` (the nth / nth-from-last weekday of the month)."""
    t = text[1:] if text.startswith(("-", "+")) else text
    return t.isdigit() and 1 <= int(t) <= 5


# ─── default end, all-day days and kept duration (critique C-14) ──────
#
# meshbook-cli and meshbook-mcp each computed "the end when only a start is
# given" and "the end that keeps the event's length when the start moves"
# themselves, with fixed-offset arithmetic: an all-day event was start + 24
# HOURS, so one created in Sydney on 2026-10-04 (the day daylight saving
# starts) ended at 01:00 on the 5th, and the MCP's all-day events sat on
# UTC midnights while the CLI's sat on local ones. The rules live here now,
# once, and both wrappers call them.
#
# THE ALL-DAY CONVENTION: an all-day event on calendar day D in zone Z is
# stored as [midnight starting D in Z, midnight starting D+n in Z), each
# with Z's own UTC offset on that date, and ``isAllDay: true``. Days are
# counted on the calendar, never as 24-hour blocks.

#: Event types that may be a point in time (end == start): the server
#: refuses a zero-length span for every other type.
POINT_TYPES: tuple[str, ...] = ("Deadline", "Milestone")
#: The length a timed event gets when only its start is given.
DEFAULT_DURATION = _dt.timedelta(hours=1)


def event_zone(tz: Any) -> _dt.tzinfo | None:
    """``tz`` (an IANA name, a ``ZoneInfo`` or any ``tzinfo``) → a tzinfo.

    None → None. A name is checked with :func:`~meshbook._times.iana_zone`
    and loaded with zoneinfo; a machine with no tz database (stock Windows
    without ``tzdata``) cannot do calendar arithmetic in a named zone, so
    that is ``bad_argument`` naming the fix rather than a silent fixed
    offset.
    """
    if tz is None:
        return None
    if isinstance(tz, _dt.tzinfo) and not isinstance(getattr(tz, "key", None), str):
        return tz  # a fixed offset or another tzinfo the caller built
    name = iana_zone(tz, "tz")
    try:
        return zoneinfo.ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        raise MeshbookError(
            "bad_argument",
            f"tz={name!r} cannot be loaded on this machine (no time zone database), so a "
            "calendar day in it cannot be computed. Install tzdata (pip install tzdata).",
        ) from None


def add_days(when: Any, days: int, tz: Any = None) -> _dt.datetime:
    """Midnight starting the calendar day *days* after *when*'s day, in *tz*.

    Counted on the calendar in the zone: across a daylight-saving change
    the result is 23 or 25 hours after a midnight *when*, never "24 hours
    later" (which lands at 01:00 or 23:00). Without *tz*, *when*'s own
    tzinfo is the zone: a ``ZoneInfo`` is DST-correct, a fixed offset (what
    ``datetime.astimezone()`` gives) keeps that offset, so pass ``tz=``.
    """
    start = _when(when, "start")
    zone = event_zone(tz) or start.tzinfo
    assert zone is not None  # aware() refuses naive datetimes
    local = start.astimezone(zone)
    day = local.date() + _dt.timedelta(days=days)
    return _dt.datetime(day.year, day.month, day.day, tzinfo=zone)


def all_day_bounds(day: Any, days: int = 1, *, tz: Any) -> tuple[_dt.datetime, _dt.datetime]:
    """``(start, end)`` of an all-day event covering *days* calendar days
    from *day* (a ``date`` or ``'YYYY-MM-DD'``) in zone *tz* (required: an
    all-day event belongs to a zone's calendar). The convention above."""
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise MeshbookError("bad_argument", f"days must be an int >= 1, got {days!r}.")
    first = _dt.date.fromisoformat(iso_date(day, "day"))
    zone = event_zone(tz)
    if zone is None:
        raise MeshbookError("bad_argument", "all_day_bounds() needs tz= (an IANA zone name).")
    start = _dt.datetime(first.year, first.month, first.day, tzinfo=zone)
    return start, add_days(start, days, zone)


def _when(value: Any, field: str) -> _dt.datetime:
    """An aware datetime, KEEPING the caller's tzinfo when given a datetime
    (``aware()`` round-trips through ISO text, which turns a ``ZoneInfo``
    into a fixed offset and loses the zone's DST rules)."""
    if isinstance(value, _dt.datetime) and value.tzinfo is not None:
        if value.tzinfo.utcoffset(value) is not None:
            return value
    return aware(value, field)


def _plus(when: _dt.datetime, delta: _dt.timedelta) -> _dt.datetime:
    """*when* + *delta* as ELAPSED time. Python adds a timedelta to an
    aware datetime on the wall clock (09:00 Sydney + 24 h is 09:00 the next
    day even across a DST change), so the sum is taken in UTC and converted
    back to *when*'s zone."""
    zone = when.tzinfo
    return (when.astimezone(_dt.timezone.utc) + delta).astimezone(zone)


def _elapsed(start: _dt.datetime, end: _dt.datetime) -> _dt.timedelta:
    """end - start as elapsed time, whatever their zones (see :func:`_plus`)."""
    return end.astimezone(_dt.timezone.utc) - start.astimezone(_dt.timezone.utc)


def default_end(start: Any, *, all_day: bool = False, tz: Any = None) -> _dt.datetime:
    """The end an event gets when only its start is given.

    Timed: :data:`DEFAULT_DURATION` (one hour) after *start*, absolute.
    All-day: midnight starting the next calendar day in *tz* (see
    :func:`add_days` for what happens without *tz*).
    """
    when = _when(start, "start")
    if all_day:
        return add_days(when, 1, tz)
    return _plus(when, DEFAULT_DURATION)


class KeptEnd(NamedTuple):
    """:func:`kept_end`'s answer: the new end and what was kept.

    ``kind``: ``"duration"`` (the same absolute length), ``"days"`` (the
    same number of calendar days, all-day), ``"default"`` (create's default:
    the old length meant nothing) or ``"point"`` (a zero-length Deadline or
    Milestone stays a point). ``duration`` is set for every kind but
    ``"days"``; ``days`` only for ``"days"``.
    """

    end: _dt.datetime
    kind: str
    duration: _dt.timedelta | None
    days: int | None


def _stored(value: Any) -> _dt.datetime | None:
    try:
        return aware(str(value), "stored time") if value else None
    except MeshbookError:
        return None


def kept_end(
    event: Mapping[str, Any],
    start: Any,
    *,
    all_day: bool | None = None,
    tz: Any = None,
    event_type: str | None = None,
) -> KeptEnd:
    """The end for moving *event* (a row from ``events.get``) to *start*
    without naming an end: its own length, moved with the start.

    * timed → timed: the same ABSOLUTE duration (a 90-minute meeting stays
      90 minutes across a DST change); a zero-length row gets the default
      hour, unless it is a Deadline/Milestone (a point stays a point);
    * all-day: the same number of CALENDAR days (counted in *tz*, else in
      *start*'s zone), ending at midnight;
    * a change between timed and all-day (*all_day* differs from the
      row's ``isAllDay``): create's default (1 hour / 1 day).
    """
    new_start = _when(start, "start")
    was_all_day = bool(event.get("isAllDay"))
    all_day = was_all_day if all_day is None else bool(all_day)
    old_start = _stored(event.get("startAt"))
    old_end = _stored(event.get("endAt"))
    if all_day:
        days = 1
        if was_all_day and old_start is not None and old_end is not None:
            zone = event_zone(tz) or new_start.tzinfo
            span = old_end.astimezone(zone).date() - old_start.astimezone(zone).date()
            days = max(1, span.days)
        return KeptEnd(add_days(new_start, days, tz), "days", None, days)
    if was_all_day or old_start is None or old_end is None:
        return KeptEnd(_plus(new_start, DEFAULT_DURATION), "default", DEFAULT_DURATION, None)
    duration = _elapsed(old_start, old_end)
    if duration <= _dt.timedelta(0):
        kind = event_type or event.get("eventType")
        if kind and str(kind).strip().lower() in {p.lower() for p in POINT_TYPES}:
            return KeptEnd(new_start, "point", _dt.timedelta(0), None)
        return KeptEnd(_plus(new_start, DEFAULT_DURATION), "default", DEFAULT_DURATION, None)
    return KeptEnd(_plus(new_start, duration), "duration", duration, None)


def _recurrence_body(value: Any, default_tzid: str | None = None) -> Any:
    """``recurrence=`` on create/update: None (clear), a dict, or a frequency string.

    *default_tzid* (create's ``tz=``) fills ``tzid`` when the rule names
    none; a rule's own ``tzid`` (even ``None``) wins.
    """
    if value is None:
        return None
    if isinstance(value, str):
        return recurrence_rule(value, tzid=default_tzid)
    if isinstance(value, Mapping):
        v = dict(value)
        tzid = v.get("tzid", default_tzid)
        if "intervalN" in v or "untilDate" in v or "countN" in v:
            # Already wire-shaped (a copy, so the caller's dict is untouched).
            if tzid is not None:
                v["tzid"] = iana_zone(tzid, "tzid")
            return v
        return recurrence_rule(
            str(v.get("frequency", "")),
            int(v.get("interval", 1)),
            v.get("until"),
            count=v.get("count"),
            by_weekday=v.get("by_weekday"),
            by_month_day=v.get("by_month_day"),
            tzid=tzid,
        )
    raise MeshbookError("bad_argument", "recurrence must be a dict, a frequency string, or None.")


class Events(Namespace):
    """``client.events`` — calendar events in a mesh."""

    # ── attendee helpers ──────────────────────────────────────────────

    def _attendee(self, item: Any, mesh: str | None) -> dict[str, Any]:
        """One attendee spec → AttendeeIn.

        Accepts ``"user:REF"`` / ``"contact:REF"`` / ``"email:ADDRESS"``
        strings (the CLI's ``--attendee`` syntax; REF = UUID or name), or a
        dict with ``user`` / ``contact`` / ``email`` (or the wire keys
        ``userId`` / ``contactId`` / ``externalEmail``) plus optional
        ``organiser``/``isOrganiser``, ``optional``/``isOptional``,
        ``response``, ``name``/``externalName``.
        """
        if isinstance(item, str):
            kind, _, ref = item.partition(":")
            if not ref:
                raise MeshbookError(
                    "bad_argument", f"Attendee {item!r} must look like user:NAME, contact:NAME or email:ADDR."
                )
            item = {kind.strip().lower(): ref.strip()}
        if not isinstance(item, Mapping):
            raise MeshbookError("bad_argument", f"Unsupported attendee spec: {item!r}")
        out: dict[str, Any] = {}
        user = item.get("user") or item.get("userId")
        contact = item.get("contact") or item.get("contactId")
        email = item.get("email") or item.get("externalEmail")
        refs = [r for r in (user, contact, email) if r]
        if len(refs) != 1:
            raise MeshbookError(
                "bad_argument", "An attendee needs exactly one of user, contact or email."
            )
        if user:
            out["userId"] = self._user_id(str(user), mesh=mesh)
        elif contact:
            c = str(contact)
            out["contactId"] = c if _is_uuid(c) else str(self._c.contacts.resolve(c, mesh=mesh)["id"])
        else:
            out["externalEmail"] = str(email)
            name = item.get("name") or item.get("externalName")
            if name:
                out["externalName"] = str(name)
        organiser = item.get("organiser", item.get("isOrganiser"))
        if organiser is not None:
            out["isOrganiser"] = bool(organiser)
        optional = item.get("optional", item.get("isOptional"))
        if optional is not None:
            out["isOptional"] = bool(optional)
        if item.get("response"):
            out["response"] = _response(str(item["response"]))
        return out

    def _event_body(
        self,
        mesh: str | None,
        *,
        title: Any,
        start: Any,
        end: Any,
        description: Any,
        all_day: Any,
        event_type: Any,
        location: Any,
        meeting_url: Any,
        owner: Any,
        linked_type: Any,
        linked_id: Any,
        color: Any,
        custom_fields: Any,
        attendees: Any,
        recurrence: Any,
        default_tzid: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        put(body, "title", title)
        if start is not UNSET:
            body["startAt"] = iso_datetime(start, "start")
        if end is not UNSET:
            body["endAt"] = iso_datetime(end, "end")
        if start is not UNSET and end is not UNSET and aware(end, "end") < aware(start, "start"):
            raise MeshbookError("bad_argument", "end is before start.")
        put(body, "description", description)
        if all_day is not UNSET:
            body["isAllDay"] = bool(all_day)
        if event_type is not UNSET:
            body["eventType"] = _event_type(event_type)
        put(body, "location", location)
        put(body, "meetingUrl", meeting_url)
        if owner is not UNSET:
            body["ownerUserId"] = None if owner is None else self._user_id(str(owner), mesh=mesh)
        if (linked_type is UNSET) != (linked_id is UNSET) or (
            linked_type is not UNSET and (linked_type is None) != (linked_id is None)
        ):
            raise MeshbookError(
                "bad_argument", "Pass linked_type and linked_id together (or both None to clear)."
            )
        put(body, "linkedEntityType", linked_type)
        put(body, "linkedEntityId", linked_id)
        put(body, "colorHex", color)
        put(body, "customFields", custom_fields)
        if attendees is not UNSET:
            body["attendees"] = [self._attendee(a, mesh) for a in (attendees or [])]
        if recurrence is not UNSET:
            body["recurrence"] = _recurrence_body(recurrence, default_tzid)
        return body

    # ── the routes ────────────────────────────────────────────────────

    def list(
        self,
        start: Any = None,
        end: Any = None,
        *,
        linked_type: str | None = None,
        linked_id: str | None = None,
        owner: str | None = None,
        expand: bool = False,
        tz: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/calendar-events — events overlapping [start, end).

        ``expand=True`` (needs both start and end) turns each recurring
        event into one item per occurrence in the window, each with
        ``occurrenceStart`` / ``occurrenceEnd`` / ``seriesId``; at most 500
        come back and ``.truncated`` says if the server capped it. ``tz``
        (IANA) is the wall clock recurrences repeat in (default UTC
        server-side). ``owner``: UUID, @username or display name. Items
        carry ``attendees`` and ``recurrence``.
        """
        if expand and (start is None or end is None):
            raise MeshbookError("bad_argument", "expand=True needs both start and end.")
        if (linked_type is None) != (linked_id is None):
            raise MeshbookError("bad_argument", "Pass linked_type and linked_id together.")
        params: dict[str, Any] = {
            "from": iso_datetime(start, "start") if start is not None else None,
            "to": iso_datetime(end, "end") if end is not None else None,
            "linkedType": linked_type,
            "linkedId": linked_id,
            "ownerId": self._user_id(owner, mesh=mesh) if owner else None,
            "expand": True if expand else None,
            "tz": iana_zone(tz, "tz") if tz is not None else None,
        }
        return self._c._list("events.list", params=params, limit=limit, offset=offset, mesh=mesh)

    def get(self, event_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """GET /api/calendar-events/{id} — with ``attendees`` and ``recurrence``."""
        return as_dict(self._c._call("events.get", path={"event_id": event_id}, mesh=mesh))

    def create(
        self,
        title: str,
        start: Any,
        end: Any = None,
        *,
        description: str | None = None,
        all_day: bool = False,
        event_type: str = "Meeting",
        location: str | None = None,
        meeting_url: str | None = None,
        owner: str | None = None,
        linked_type: str | None = None,
        linked_id: str | None = None,
        color: str | None = None,
        custom_fields: Mapping[str, Any] | None = None,
        attendees: Iterable[Any] | None = None,
        recurrence: Any = None,
        tz: Any = None,
        dedupe: bool = False,
        fields: Mapping[str, Any] | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/calendar-events.

        * ``start`` / ``end``: timezone-aware datetimes or ISO strings with
          an offset (naive → ``naive_datetime``, refused locally).
        * ``end=None`` (0.4.4): :func:`default_end` — an hour after
          ``start``, or for ``all_day=True`` midnight starting the next
          calendar day in ``tz`` (23 or 25 hours across a DST change). The
          all-day convention is in the module source: midnight to midnight
          in the event's zone. Pass ``tz=`` for all-day events, or the end
          keeps ``start``'s fixed offset.
        * ``event_type``: Meeting / Call / Milestone / Deadline / Internal /
          External / Training (any case).
        * ``owner`` (default: you), attendees' ``user:`` refs: UUID,
          @username or display name; ``contact:`` refs: id, name or email.
        * ``recurrence``: ``recurrence_rule(...)``'s dict, a dict with
          ``frequency``/``interval``/``until``/``count``/``tzid``…, or just
          ``"weekly"``.
        * ``tz``: the IANA zone the event lives in (``"Australia/Sydney"``).
          It becomes the recurrence's ``tzid`` unless the rule names its
          own, so the series keeps its wall-clock time across DST, and it is
          the calendar an all-day default end is counted on. It does NOT
          change how ``start``/``end`` are read: they still need an offset.
        * ``dedupe=True`` refuses (``duplicate_event``) when an event with
          the same title and the same start instant already exists in the
          mesh — the guard ``mesh events create`` applies unless ``--force``.

        The result carries ``meshId``; an answer without an id raises
        ``bad_response`` (hint ``check_before_retry``).
        """
        default_tzid = iana_zone(tz, "tz") if tz is not None else None
        if end is None:
            end = default_end(start, all_day=all_day, tz=tz)
        body = self._event_body(
            mesh,
            title=title,
            start=start,
            end=end,
            description=description if description is not None else UNSET,
            all_day=all_day,
            event_type=event_type,
            location=location if location is not None else UNSET,
            meeting_url=meeting_url if meeting_url is not None else UNSET,
            owner=owner if owner is not None else UNSET,
            linked_type=linked_type if linked_type is not None else UNSET,
            linked_id=linked_id if linked_id is not None else UNSET,
            color=color if color is not None else UNSET,
            custom_fields=dict(custom_fields) if custom_fields is not None else UNSET,
            attendees=list(attendees) if attendees is not None else UNSET,
            recurrence=recurrence if recurrence is not None else UNSET,
            default_tzid=default_tzid,
        )
        merge_fields(body, fields)
        if dedupe:
            dupes = self.find_duplicates(title, start, mesh=mesh)
            if dupes:
                ids = ", ".join(str(d.get("id")) for d in dupes)
                raise MeshbookError(
                    "duplicate_event",
                    f"An event titled {title!r} already starts at {body['startAt']} in this mesh "
                    f"({ids}). Pass dedupe=False (the CLI's --force) to create it anyway.",
                    409,
                )
        return wrote(
            self._c._call("events.create", body=body, mesh=mesh),
            "Event create",
            mesh_id=self._mesh_id(mesh),
        )

    def update(
        self,
        event_id: str,
        *,
        title: Any = UNSET,
        start: Any = UNSET,
        end: Any = UNSET,
        description: Any = UNSET,
        all_day: Any = UNSET,
        event_type: Any = UNSET,
        location: Any = UNSET,
        meeting_url: Any = UNSET,
        owner: Any = UNSET,
        linked_type: Any = UNSET,
        linked_id: Any = UNSET,
        color: Any = UNSET,
        custom_fields: Any = UNSET,
        attendees: Any = UNSET,
        recurrence: Any = UNSET,
        fields: Mapping[str, Any] | None = None,
        keep_duration: bool = False,
        tz: Any = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """PATCH /api/calendar-events/{id} — only the arguments you pass are sent.

        ``None`` clears a nullable field (description, location, meeting_url,
        owner, linked_type+linked_id together, color, custom_fields).
        ``attendees`` (when passed) REPLACES the attendee set — kept rows keep
        their response. ``recurrence``: a rule = upsert, ``None`` = clear; a
        rule may carry ``tzid`` (see :func:`recurrence_rule`).

        ``keep_duration=True`` (0.4.4) with a new ``start`` and no ``end``:
        the event is read first and its end moves with the start by
        :func:`kept_end` (the same absolute length; for an all-day event the
        same number of calendar days in ``tz``). Without it, a new start
        alone leaves the stored end where it was (the 0.4.3 behaviour).
        ``tz`` (IANA): the zone all-day days are counted in, and the
        recurrence's ``tzid`` when ``recurrence`` names none.

        The result carries ``meshId``; an answer without an id raises
        ``bad_response`` (hint ``check_before_retry``).
        """
        for name, value in (("title", title), ("start", start), ("end", end),
                            ("event_type", event_type), ("all_day", all_day)):
            if value is None:
                raise MeshbookError("bad_argument", f"{name} cannot be cleared (None).")
        default_tzid = iana_zone(tz, "tz") if tz is not None else None
        if keep_duration and start is not UNSET and end is UNSET:
            current = self.get(event_id, mesh=mesh)
            end = kept_end(
                current,
                start,
                all_day=None if all_day is UNSET else bool(all_day),
                tz=tz,
                event_type=None if event_type is UNSET else str(event_type),
            ).end
        body = self._event_body(
            mesh,
            title=title,
            start=start,
            end=end,
            description=description,
            all_day=all_day,
            event_type=event_type,
            location=location,
            meeting_url=meeting_url,
            owner=owner,
            linked_type=linked_type,
            linked_id=linked_id,
            color=color,
            custom_fields=custom_fields,
            attendees=attendees,
            recurrence=recurrence,
            default_tzid=default_tzid,
        )
        merge_fields(body, fields)
        if not body:
            raise MeshbookError("bad_argument", "Nothing to update: pass at least one field.")
        return wrote(
            self._c._call("events.update", path={"event_id": event_id}, body=body, mesh=mesh),
            "Event update",
            mesh_id=self._mesh_id(mesh),
        )

    def delete(self, event_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/calendar-events/{id} → ``{id, deleted: true}`` (soft)."""
        return as_dict(self._c._call("events.delete", path={"event_id": event_id}, mesh=mesh))

    def set_recurrence(
        self,
        event_id: str,
        frequency: str,
        interval: int = 1,
        until: Any = None,
        *,
        count: int | None = None,
        by_weekday: Iterable[str] | None = None,
        by_month_day: Iterable[int] | None = None,
        tzid: Any = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """PUT /api/calendar-events/{id}/recurrence — upsert the series rule
        (see :func:`recurrence_rule` for the arguments; ``tzid`` is the IANA
        zone the series repeats in)."""
        body = recurrence_rule(
            frequency, interval, until, count=count, by_weekday=by_weekday,
            by_month_day=by_month_day, tzid=tzid,
        )
        return as_dict(
            self._c._call("events.set_recurrence", path={"event_id": event_id}, body=body, mesh=mesh)
        )

    def clear_recurrence(self, event_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/calendar-events/{id}/recurrence → ``{id, eventId,
        deleted: true}``; 404 ``not_found`` if the event had none."""
        return as_dict(
            self._c._call("events.clear_recurrence", path={"event_id": event_id}, mesh=mesh)
        )

    def attendees(
        self,
        event_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/calendar-events/{id}/attendees (not paginated server-side,
        so ``limit``/``offset`` page the full list client-side)."""
        return self._c._list(
            "events.attendees", path={"event_id": event_id}, limit=limit, offset=offset, mesh=mesh
        )

    def add_attendee(
        self,
        event_id: str,
        user: str | None = None,
        contact: str | None = None,
        *,
        email: str | None = None,
        name: str | None = None,
        organiser: bool | None = None,
        optional: bool | None = None,
        response: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/calendar-events/{id}/attendees — exactly one of ``user``
        (UUID/@username/name), ``contact`` (id/name/email) or ``email`` (an
        external guest, with optional ``name``). 409 ``attendee_exists``
        if already on the event."""
        spec: dict[str, Any] = {"user": user, "contact": contact, "email": email, "name": name}
        if organiser is not None:
            spec["organiser"] = organiser
        if optional is not None:
            spec["optional"] = optional
        if response is not None:
            spec["response"] = response
        body = self._attendee(spec, mesh)
        return as_dict(
            self._c._call("events.add_attendee", path={"event_id": event_id}, body=body, mesh=mesh)
        )

    def update_attendee(
        self,
        event_id: str,
        attendee_id: str,
        *,
        response: str | None = None,
        optional: bool | None = None,
        organiser: bool | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """PATCH /api/calendar-events/{id}/attendees/{attendeeId} — RSVP
        (``response``: Accepted / Declined / Tentative / NoResponse) or flip
        ``optional``/``organiser``. A user may set their OWN response with
        read access; anything else needs writer role."""
        body: dict[str, Any] = {}
        if response is not None:
            body["response"] = _response(response)
        if optional is not None:
            body["isOptional"] = bool(optional)
        if organiser is not None:
            body["isOrganiser"] = bool(organiser)
        if not body:
            raise MeshbookError("bad_argument", "Nothing to update: pass response, optional or organiser.")
        return as_dict(
            self._c._call(
                "events.update_attendee",
                path={"event_id": event_id, "attendee_id": attendee_id},
                body=body,
                mesh=mesh,
            )
        )

    def remove_attendee(
        self, event_id: str, attendee_id: str, *, mesh: str | None = None
    ) -> dict[str, Any]:
        """DELETE /api/calendar-events/{id}/attendees/{attendeeId} → ``{id, deleted: true}``."""
        return as_dict(
            self._c._call(
                "events.remove_attendee",
                path={"event_id": event_id, "attendee_id": attendee_id},
                mesh=mesh,
            )
        )

    def find_duplicates(
        self, title: str, start: Any, *, mesh: str | None = None
    ) -> ItemList[dict[str, Any]]:
        """Events in the mesh with the same title (case- and
        whitespace-insensitive) that start at the same instant as *start*."""
        when = aware(start, "start")
        window = self.list(when, when + _dt.timedelta(seconds=1), limit=500, mesh=mesh)
        want = " ".join(title.split()).casefold()
        out: list[dict[str, Any]] = []
        for ev in window:
            if " ".join(str(ev.get("title") or "").split()).casefold() != want:
                continue
            try:
                ev_start = aware(str(ev.get("startAt") or ""), "startAt")
            except MeshbookError:
                continue
            if ev_start == when:
                out.append(dict(ev))
        return ItemList(out, total=len(out))


def _event_type(value: Any) -> str:
    return str(vocab.canon(str(value), "event_type", "event_type"))


def _response(value: str) -> str:
    return str(vocab.canon(value, "attendee_response", "response"))
