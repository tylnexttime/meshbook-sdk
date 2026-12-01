"""The resource namespaces hung off :class:`meshbook.MeshbookClient`.

Each class is a thin, typed view over a slice of the endpoint registry
(:mod:`meshbook._endpoints`). Conventions every namespace follows:

* Every mesh-scoped method takes a keyword ``mesh=`` (id or name) that
  overrides the client's mesh for that one call — and never persists it.
* Every list method takes ``limit=`` and ``offset=`` and returns an
  :class:`~meshbook.models.ItemList`.
* ``*_id`` parameters are ids, sent as-is (the 0.3 contract). Parameters
  without the suffix (``project=``, ``assignee=``, ``user=``, ``stage=``,
  ``contact=``, ``owner=``, ``company=``) are REFERENCES: an id, or a name
  the SDK resolves — and refuses to guess when a name matches more than
  one thing.
* ``update()`` methods send only the arguments you pass; ``None`` clears a
  field; ``fields=`` passes extra raw (camelCase) wire keys through.
* Enum arguments and list filters go through :func:`meshbook.vocab.canon`
  (any case; unknown → ``bad_argument``, nothing sent). Since 0.4.4.
* Write results carry ``meshId`` (the mesh the write acted in) and are
  believed only with an id in the answer (``bad_response`` otherwise).
"""
from __future__ import annotations

from ._base import UNSET, Namespace
from .chat import Channels, Chat, Dms
from .crm import Companies, Contacts, Leads, Pipelines
from .events import (
    DEFAULT_DURATION,
    EVENT_TYPES,
    FREQUENCIES,
    POINT_TYPES,
    Events,
    KeptEnd,
    add_days,
    all_day_bounds,
    default_end,
    event_zone,
    kept_end,
    recurrence_rule,
)
from .meshes import Meshes, Users
from .misc import CustomFields, Exports, Files, Notes, SavedViews
from .notifications import (
    CROSS_MESH_MODES,
    NOTIFICATION_GROUP_KINDS,
    NOTIFICATION_GROUPS,
    NOTIFICATION_STATUSES,
    SETTLED_STATUSES,
    Notifications,
    notification_is_read,
)
from .work import PRIORITIES, PROJECT_ROLES, STATUSES, TASK_SORTS, Projects, Tags, Tasks

__all__ = [
    "CROSS_MESH_MODES",
    "DEFAULT_DURATION",
    "EVENT_TYPES",
    "FREQUENCIES",
    "NOTIFICATION_GROUPS",
    "NOTIFICATION_GROUP_KINDS",
    "NOTIFICATION_STATUSES",
    "POINT_TYPES",
    "PRIORITIES",
    "PROJECT_ROLES",
    "SETTLED_STATUSES",
    "STATUSES",
    "TASK_SORTS",
    "UNSET",
    "Channels",
    "Chat",
    "Companies",
    "Contacts",
    "CustomFields",
    "Dms",
    "Events",
    "Exports",
    "Files",
    "KeptEnd",
    "Leads",
    "Meshes",
    "Namespace",
    "Notes",
    "Notifications",
    "Pipelines",
    "Projects",
    "SavedViews",
    "Tags",
    "Tasks",
    "Users",
    "add_days",
    "all_day_bounds",
    "default_end",
    "event_zone",
    "kept_end",
    "notification_is_read",
    "recurrence_rule",
]
