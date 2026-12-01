"""Shared plumbing for the resource namespaces."""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .._unset import UNSET as _UNSET
from .._unset import _Unset  # noqa: F401  (re-exported: its 0.4.3 home)
from ..client import _data, _is_uuid
from ..errors import MeshbookError

if TYPE_CHECKING:
    from ..client import MeshbookClient

#: Default for every update-method argument: "leave this field alone".
#: (Defined in :mod:`meshbook._unset` since 0.4.4; the same object.)
UNSET: Any = _UNSET


def put(body: dict[str, Any], key: str, value: Any) -> None:
    """Copy *value* into *body* under *key* unless it is :data:`UNSET`."""
    if value is not UNSET:
        body[key] = value


def put_if(body: dict[str, Any], key: str, value: Any) -> None:
    """Copy *value* into *body* when it is not None/empty (create methods)."""
    if value is not None and value is not UNSET and value != "":
        body[key] = value


def merge_fields(body: dict[str, Any], fields: Mapping[str, Any] | None) -> None:
    """The ``fields=`` escape hatch: raw wire keys (camelCase) passed through
    verbatim, for server fields this SDK has no named argument for yet."""
    if fields:
        for k, v in fields.items():
            body.setdefault(k, v)


def as_dict(payload: Any) -> dict[str, Any]:
    data = _data(payload)
    return data if isinstance(data, dict) else {}


def wrote(
    payload: Any, what: str, *, mesh_id: str | None = None, key: str = "id"
) -> dict[str, Any]:
    """A write's answer, believed only on evidence, stamped with its mesh.

    * Evidence (critique C-12): every route this is used on answers with
      the row it wrote (or, for a few, a receipt carrying *key*). An answer
      WITHOUT it (an empty 200/204 from a proxy or a changed route) used to
      come back as ``{}``, and the wrappers built a success out of it
      (``{"posted": null}``, ``status: Done``). It now raises
      ``bad_response`` with the hint ``check_before_retry``: the write may
      or may not have landed. Only key NAMES are quoted, never values.
    * Mesh (critique C-07): ``meshId`` is set to the mesh the call acted in
      unless the server's row already carries one. Added, never replaced.
    """
    row = as_dict(payload)
    if not row.get(key):
        got = f"keys {sorted(row)}" if row else "an empty body"
        raise MeshbookError(
            "bad_response",
            f"{what} was answered without {key!r} ({got}): the write may or may not have "
            "been applied. Check before retrying it.",
            hint="check_before_retry",
        )
    if mesh_id:
        row.setdefault("meshId", str(mesh_id))
    return row


def no_offset(offset: Any, what: str, cursor: str = "limit= and before=") -> None:
    """Refuse ``offset=`` on a route whose server ignores it.

    These routes page by *cursor* only; an offset sent there is dropped
    server-side and the caller would silently get the first page again.
    """
    if offset is not None:
        raise MeshbookError(
            "bad_argument",
            f"{what} does not support offset=: the server ignores it and pages by {cursor} only.",
            hint="use_before_cursor" if "before" in cursor else "fix_argument",
        )


class Namespace:
    def __init__(self, client: MeshbookClient) -> None:
        self._c = client

    # helpers every namespace can use -------------------------------

    def _user_id(self, user: str, mesh: str | None = None) -> str:
        """A user ref (UUID, @username, or display name) → UUID."""
        if _is_uuid(user.strip().lstrip("@")):
            return user.strip().lstrip("@")
        return str(self._c.users.resolve(user, mesh=mesh)["id"])

    def _require_nonempty(self, value: str | None, what: str) -> str:
        if value is None or not str(value).strip():
            raise MeshbookError("bad_argument", f"{what} is empty.")
        return str(value).strip()

    def _mesh_id(self, mesh: str | None) -> str | None:
        """The mesh id a mesh-scoped call with this per-call *mesh* acts in
        (the same resolution ``_call`` uses), or None."""
        return self._c.resolve_mesh(mesh)


__all__ = [
    "UNSET", "Namespace", "as_dict", "merge_fields", "no_offset", "put", "put_if", "wrote",
]
