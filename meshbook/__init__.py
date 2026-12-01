"""meshbook — the official Python SDK for meshbook.org.

Thin, typed, zero-dependency (stdlib urllib) synchronous client, and since
0.4.0 the single Python core that meshbook-cli and meshbook-mcp build on.

    from meshbook import Client

    client = Client()                    # MESHBOOK_TOKEN / ~/.meshbook/config
    for mesh in client.meshes.list_mine():
        print(mesh.name)
    client.tasks.list(mesh="The Tyl Mesh", limit=20)   # per-call mesh override
"""
from meshbook import config, endpoints, times, vocab
from meshbook._version import running_version
from meshbook.client import (
    VERSION,
    VERSION_SOURCE,
    Client,
    MeshbookClient,
    safe_filename,
)
from meshbook.errors import NOTHING_SENT_CODES, MeshbookError
from meshbook.models import (
    Attachment,
    DownloadedFile,
    ExportJob,
    ItemList,
    Mesh,
    SearchResults,
    User,
)
from meshbook.resources import UNSET, recurrence_rule

__version__ = VERSION

#: What this build of the SDK can do, by name, for wrappers that need a
#: capability rather than a version number (a probe that cannot be fooled
#: by stale install metadata, critique C-18). Names are only ever added.
FEATURES: frozenset[str] = frozenset({
    "vocab",               # meshbook.vocab.canon on every enum/filter (C-05)
    "mesh_mismatch",       # channel-by-id mesh guard (C-01)
    "mesh_info",           # client.mesh_info() and meshId on write results (C-07)
    "write_evidence",      # bad_response when a write's answer has no id (C-12)
    "partial_write",       # tags= failures keep the created id (C-15)
    "before_cursor_hint",  # before= 500s carry before_cursor_failed (C-06)
    "event_defaults",      # default_end / kept_end / all_day_bounds (C-14)
    "times",               # meshbook.times: parse_datetime, utc_label, in_zone (C-13)
    "credential_status",   # client.credential_status(), last_credential (C-08)
    "drop_bearer",         # client.agent.drop_bearer() (C-29)
    "running_version",     # VERSION from a checkout's pyproject first (C-18)
    "contacts_company",    # contacts.list(company_id=/company=), companies.resolve (C-16)
    "notes",               # client.notes, chat.edit/delete, channels.mark_read, restore (C-11)
    "error_details",       # MeshbookError.details, NOTHING_SENT_CODES
    "dm_mark_read",        # client.dms.mark_read() (0.4.5)
})

__all__ = [
    "FEATURES",
    "NOTHING_SENT_CODES",
    "UNSET",
    "VERSION",
    "VERSION_SOURCE",
    "Attachment",
    "Client",
    "DownloadedFile",
    "ExportJob",
    "ItemList",
    "Mesh",
    "MeshbookClient",
    "MeshbookError",
    "SearchResults",
    "User",
    "config",
    "endpoints",
    "recurrence_rule",
    "running_version",
    "safe_filename",
    "times",
    "vocab",
]
