"""meshbook.vocab — the server's closed vocabularies, and the one rule that
matches a caller's spelling to them (critique C-05, 2026-12-01).

Why this module exists
----------------------
On 2026-12-01 two server cron jobs were found filtering task status on
``'done'`` while the database only allows ``'Done'``: the filter matched
nothing for months and every run was a 200. The SDK had the same hole one
layer up: ``tasks.list(status="done")`` sent ``status=done`` and got an
empty page, ``projects.list(status="Active")`` sent a ``statusFilter`` the
route does not act on and got EVERY project, and
``custom_fields.list(entity="contacts")`` matched no definition (the column
holds ``contact``). Meanwhile meshbook-mcp canonicalised some of these, and
meshbook-cli refused others case-sensitively: three clients, three answers.

Every enum argument and list filter in the SDK now goes through
:func:`canon`, so:

* a known value in any case or spacing is sent in the server's own spelling
  (``"done"``, ``"DONE"`` and ``"done "`` all send ``Done``; ``"not
  started"`` and ``"not_started"`` send ``NotStarted``);
* the few aliases below are accepted (plural entity names, ``"event"`` for
  ``calendar_event`` …);
* anything else raises ``bad_argument`` (hint ``fix_argument``) naming the
  allowed values, BEFORE anything is sent. A filter that cannot match is
  refused, never sent to silently match nothing (or everything).

The server in production on 2026-12-01 (main 19e0b41) answers an unknown
filter value with an empty or unfiltered 200; its packet of the same day
(not yet deployed) answers 422 ``invalid_status`` / ``invalid_status_filter``
/ ``invalid_entity_type`` instead. The local refusal is right against both,
and if one of those 422s ever reaches a caller (a vocabulary that drifted, a
value sent through ``fields=`` or ``client.request``) it carries the hint
``fix_argument`` and the server's ``allowed`` list in ``details``.

The matching rule is meshbook-mcp's ``canon()`` (case-, space-, underscore-
and hyphen-insensitive), so the wrappers can call this one instead of their
copies and all three clients agree.

Where the values come from
--------------------------
Each tuple names its source in the server (a CHECK constraint in
``migrations/versions/0001_meshbook_initial.py`` unless noted). A copy of
them is vendored in ``tests/contract/vocab.json``; a test keeps this module
equal to it on every CI run, and another re-extracts it from a server
checkout when one sits beside this repo (``scripts/refresh_vocab.py``
rewrites it).
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ._unset import _Unset
from .errors import MeshbookError

# ─── the vocabularies ─────────────────────────────────────────────────

#: ck_tasks_status.
TASK_STATUSES: tuple[str, ...] = (
    "NotStarted", "InProgress", "Blocked", "Review", "Done", "Cancelled",
)
#: The closed (terminal) task statuses.
TERMINAL_TASK_STATUSES: tuple[str, ...] = ("Done", "Cancelled")
#: ck_tasks_priority, lowest first.
TASK_PRIORITIES: tuple[str, ...] = ("Low", "Normal", "High", "Urgent")
#: ``GET /api/tasks?sort=`` (app/routers/tasks.py ``_TASK_SORTS``).
TASK_SORTS: tuple[str, ...] = (
    "due", "-due", "priority", "-priority", "created", "-created", "title", "-title",
)
#: ck_projects_status (portfolios use the same five).
PROJECT_STATUSES: tuple[str, ...] = ("Planning", "Active", "OnHold", "Complete", "Cancelled")
#: The closed project statuses (what ``projects.archive`` moves to).
CLOSED_PROJECT_STATUSES: tuple[str, ...] = ("Complete", "Cancelled")
#: ``GET /api/projects?statusFilter=`` (app/routers/projects.py): ``active``
#: = Planning/Active/OnHold, ``completed`` = Complete/Cancelled. The server
#: in production on 2026-12-01 (main 19e0b41) treats any other value as "no
#: filter" and lists every project; the server packet of that day (not yet
#: deployed) answers 422 ``invalid_status_filter`` instead. The SDK refuses
#: locally either way, so neither server sees an unknown value from it.
PROJECT_STATUS_FILTERS: tuple[str, ...] = ("active", "completed")
#: ck_project_members_role.
PROJECT_ROLES: tuple[str, ...] = ("Owner", "Member", "Watcher", "Contributor", "Reviewer")
#: ck_calendar_events_type.
EVENT_TYPES: tuple[str, ...] = (
    "Meeting", "Call", "Milestone", "Deadline", "Internal", "External", "Training",
)
#: ck_calendar_recurrence_freq.
RECURRENCE_FREQUENCIES: tuple[str, ...] = ("Daily", "Weekly", "Monthly", "Yearly")
#: ck_calendar_attendees_response.
ATTENDEE_RESPONSES: tuple[str, ...] = ("NoResponse", "Accepted", "Declined", "Tentative")
#: ck_custom_field_definitions_entity (singular, snake_case).
CUSTOM_FIELD_ENTITIES: tuple[str, ...] = (
    "company", "contact", "lead", "project", "task", "portfolio", "calendar_event",
)
#: ck_saved_views_module (plural, and one hyphen).
SAVED_VIEW_MODULES: tuple[str, ...] = (
    "contacts", "companies", "leads", "projects", "tasks", "calendar", "activity-log",
)
#: ENTITY_TYPES in the initial migration: entity tags, notes, entity chat,
#: file links and an event's linked entity.
ENTITY_TYPES: tuple[str, ...] = (
    "company", "contact", "lead", "project", "task", "portfolio", "calendar_event",
    "mesh", "user", "team",
)
#: app/models/mesh.py ``MeshMemberRole`` (the API matches it case-insensitively).
MESH_ROLES: tuple[str, ...] = ("admin", "member", "reader")
#: ``POST /api/meshes/{id}/set-role`` toggles read-write and read-only only;
#: making someone admin goes through the web app's transfer.
SET_ROLE_ROLES: tuple[str, ...] = ("member", "reader")
#: Channel types a client creates (migration 0013 also has ``dm``, which
#: only ``dms.open`` makes).
CHANNEL_TYPES: tuple[str, ...] = ("group", "broadcast")
#: Migration 0013: a broadcast channel's severity.
BROADCAST_SEVERITIES: tuple[str, ...] = ("announcement", "fyi")

#: Accepted spellings that are not the canonical value with different
#: case or spacing, per vocabulary. Keys are folded (see :func:`fold`).
ALIASES: dict[str, dict[str, str]] = {
    "custom_field_entity": {
        "companies": "company",
        "contacts": "contact",
        "leads": "lead",
        "projects": "project",
        "tasks": "task",
        "portfolios": "portfolio",
        "event": "calendar_event",
        "events": "calendar_event",
        "calendarevents": "calendar_event",
    },
    "entity_type": {
        "companies": "company",
        "contacts": "contact",
        "leads": "lead",
        "projects": "project",
        "tasks": "task",
        "portfolios": "portfolio",
        "event": "calendar_event",
        "events": "calendar_event",
        "calendarevents": "calendar_event",
        "meshes": "mesh",
        "users": "user",
        "teams": "team",
    },
    "saved_view_module": {
        "contact": "contacts",
        "company": "companies",
        "lead": "leads",
        "project": "projects",
        "task": "tasks",
        "event": "calendar",
        "events": "calendar",
        "calendarevent": "calendar",
        "calendarevents": "calendar",
        "activity": "activity-log",
        "activitylogs": "activity-log",
    },
}

#: Every vocabulary by name: what ``tests/contract/vocab.json`` mirrors.
VOCABULARIES: dict[str, tuple[str, ...]] = {
    "task_status": TASK_STATUSES,
    "task_priority": TASK_PRIORITIES,
    "task_sort": TASK_SORTS,
    "project_status": PROJECT_STATUSES,
    "project_status_filter": PROJECT_STATUS_FILTERS,
    "project_role": PROJECT_ROLES,
    "event_type": EVENT_TYPES,
    "recurrence_frequency": RECURRENCE_FREQUENCIES,
    "attendee_response": ATTENDEE_RESPONSES,
    "custom_field_entity": CUSTOM_FIELD_ENTITIES,
    "saved_view_module": SAVED_VIEW_MODULES,
    "entity_type": ENTITY_TYPES,
    "mesh_role": MESH_ROLES,
    "channel_type": CHANNEL_TYPES,
    "broadcast_severity": BROADCAST_SEVERITIES,
}

_FOLD = re.compile(r"[\s_-]+")


def fold(value: str) -> str:
    """The matching key: spaces, underscores and hyphens removed, casefolded
    (``"Not Started"``, ``"not_started"`` and ``"NOTSTARTED"`` fold alike)."""
    return _FOLD.sub("", str(value)).casefold()


def _table(choices: Iterable[str], aliases: Mapping[str, str] | None) -> dict[str, str]:
    table = {fold(c): c for c in choices}
    for alias, target in (aliases or {}).items():
        table.setdefault(fold(alias), target)
    return table


def canon(
    value: Any,
    choices: Iterable[str] | str,
    field: str,
    *,
    aliases: Mapping[str, str] | None = None,
) -> Any:
    """*value* in the server's own spelling, or ``bad_argument``.

    *choices* is a tuple of canonical values, or the NAME of one of
    :data:`VOCABULARIES` (whose :data:`ALIASES` then apply too). ``None`` and
    :data:`~meshbook.UNSET` pass through unchanged (an optional argument that
    was not given). Matching is case-, space-, underscore- and
    hyphen-insensitive. The refusal is raised before anything is sent and
    carries ``details={"field", "allowed", "got"}``.
    """
    if value is None or isinstance(value, _Unset):
        return value
    if isinstance(choices, str):
        name = choices
        if aliases is None:
            aliases = ALIASES.get(name)
        allowed: tuple[str, ...] = VOCABULARIES[name]
    else:
        allowed = tuple(choices)
    if isinstance(value, str):
        hit = _table(allowed, aliases).get(fold(value))
        if hit is not None:
            return hit
    raise MeshbookError(
        "bad_argument",
        f"{field} must be one of {', '.join(allowed)} (any case), got {value!r}. "
        "Nothing was sent.",
        hint="fix_argument",
        details={"field": field, "allowed": list(allowed), "got": value},
    )


def canon_list(
    values: Iterable[Any] | None, choices: Iterable[str] | str, field: str
) -> list[str] | None:
    """:func:`canon` over each item of *values* (None passes through)."""
    if values is None:
        return None
    return [canon(v, choices, field) for v in values]


__all__ = [
    "ALIASES",
    "ATTENDEE_RESPONSES",
    "BROADCAST_SEVERITIES",
    "CHANNEL_TYPES",
    "CLOSED_PROJECT_STATUSES",
    "CUSTOM_FIELD_ENTITIES",
    "ENTITY_TYPES",
    "EVENT_TYPES",
    "MESH_ROLES",
    "PROJECT_ROLES",
    "PROJECT_STATUSES",
    "PROJECT_STATUS_FILTERS",
    "RECURRENCE_FREQUENCIES",
    "SAVED_VIEW_MODULES",
    "SET_ROLE_ROLES",
    "TASK_PRIORITIES",
    "TASK_SORTS",
    "TASK_STATUSES",
    "TERMINAL_TASK_STATUSES",
    "VOCABULARIES",
    "canon",
    "canon_list",
    "fold",
]
