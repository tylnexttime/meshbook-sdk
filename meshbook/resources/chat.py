"""Entity chat (the mesh feed and entity threads), channels and DMs."""
from __future__ import annotations

import base64
import mimetypes
import os
import uuid as _uuid
from pathlib import Path
from typing import Any

from .. import vocab
from .._times import iso_datetime, parse_datetime
from ..client import _is_uuid
from ..errors import MeshbookError
from ..models import Attachment, DownloadedFile, ItemList, SearchResults
from ._base import Namespace, as_dict, no_offset, put_if, wrote


def _file_body(
    file_path: str | os.PathLike[str], filename: str | None, mime: str | None
) -> dict[str, Any]:
    path = Path(file_path).expanduser()
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise MeshbookError("file_not_found", f"No such file: {path}") from None
    if not raw:
        raise MeshbookError("empty_file", f"File is empty: {path}")
    return {
        "filename": filename or path.name,
        "mimeType": mime or mimetypes.guess_type(str(path))[0] or "application/octet-stream",
        "base64Bytes": base64.b64encode(raw).decode("ascii"),
    }


def _before(value: Any) -> str | None:
    """The ``before`` paging cursor: an aware datetime or ISO string."""
    return None if value is None else iso_datetime(value, "before")


def _before_failed(e: MeshbookError, before: Any) -> MeshbookError:
    """A 5xx on a ``before=`` read → the same error with a hint that says why.

    Critique C-06, confirmed on production 2026-12-01: the server binds the
    cursor to Postgres as a raw string and asyncpg refuses it, so every
    older-page read answers 500 ``internal_error`` while the newest page
    works. The clients cannot fix that; they can stop it reading as a
    random outage. Code and status are kept, the hint becomes
    ``before_cursor_failed`` and the message says what happened. Any other
    error is returned unchanged.
    """
    if before is None or e.status < 500:
        return e
    return MeshbookError(
        e.code,
        f"{e.message} (The server failed on the before= cursor: a known server defect, "
        "meshbook critique C-06. The newest page, without before=, works; older pages "
        "need the server fix.)",
        e.status,
        hint="before_cursor_failed",
        details=dict(e.details, before=str(before)),
    )


def _created_key(row: Any) -> tuple[int, Any, str]:
    when = row.get("createdAt") if isinstance(row, dict) else None
    try:
        return (0, parse_datetime(str(when), "createdAt"), "") if when else (1, None, "")
    except MeshbookError:
        return (0, None, str(when))


def _chronological(rows: ItemList[Any], **meta: Any) -> ItemList[Any]:
    """*rows* oldest first by ``createdAt`` (rows without one last), the
    ItemList's paging kept, *meta* added (``meshId``, ``channelId``).

    The server already answers oldest first (it takes the newest page and
    re-sorts it ascending). The SDK sorts anyway, stably, so the guarantee
    lives in the one core every client uses: meshbook-cli reversed that
    page in 0.13.0 and printed newest first under an "oldest first" header
    (critique C-02). The last item is always the most recent.
    """
    dated = [r for r in rows if _created_key(r)[0] == 0]
    undated = [r for r in rows if _created_key(r)[0] != 0]
    try:
        dated.sort(key=lambda r: _created_key(r)[1])
    except TypeError:  # a row whose createdAt does not parse: keep wire order
        pass
    extra = {k: v for k, v in meta.items() if v is not None}
    return ItemList(
        dated + undated,
        total=rows.total,
        limit=rows.limit,
        offset=rows.offset,
        meta=dict(rows.meta, **extra),
        total_exact=rows.total_exact,
    )


class Chat(Namespace):
    """``client.chat`` — entity chat. By default the mesh-wide feed of the
    active mesh; pass ``entity_type``/``entity_id`` for any entity's thread.
    For named channels and DMs use ``client.channels`` / ``client.dms``."""

    def _thread(self, entity_type: str, entity_id: str | None, mesh: str | None) -> dict[str, str]:
        if entity_type == "mesh" and entity_id is None:
            entity_id = self._c._require_mesh(mesh)
        if not entity_id:
            raise MeshbookError("bad_argument", f"entity_id is required for entity_type={entity_type!r}.")
        return {"entity_type": entity_type, "entity_id": entity_id}

    def post(
        self,
        message: str,
        reply_to: str | None = None,
        *,
        entity_type: str = "mesh",
        entity_id: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/entities/{type}/{id}/chat. ``reply_to`` threads the
        message under an existing message's UUID (parentMessageId).

        Returns the posted message with ``meshId`` (the mesh it landed in).
        An answer without the message's id raises ``bad_response`` (hint
        ``check_before_retry``) instead of returning ``{}``."""
        body: dict[str, Any] = {"bodyMd": message}
        put_if(body, "parentMessageId", reply_to)
        return wrote(
            self._c._call(
                "chat.post", path=self._thread(entity_type, entity_id, mesh), body=body, mesh=mesh
            ),
            "Chat post",
            mesh_id=self._mesh_id(mesh),
        )

    def list(
        self,
        limit: int | None = 20,
        *,
        offset: int | None = None,
        before: Any = None,
        entity_type: str = "mesh",
        entity_id: str | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/entities/{type}/{id}/chat — the newest ``limit``
        messages, returned oldest first (chronological; the last item is
        the most recent; sorted by ``createdAt`` in the SDK, whatever the
        wire order). ``.meta["meshId"]`` names the mesh read.

        Pages by cursor: ``before`` (an aware datetime or ISO string, e.g.
        the first row's ``createdAt``, the oldest on the page) loads the
        messages older than it. ``has_more`` is the server's own ``hasMore``.
        ``offset=`` raises ``bad_argument`` (the server ignores it; 0.4.0
        sent it and silently returned the first page again). A server error
        on a ``before=`` read carries the hint ``before_cursor_failed``.
        """
        no_offset(offset, "chat.list()")
        try:
            rows = self._c._list(
                "chat.list",
                path=self._thread(entity_type, entity_id, mesh),
                params={"before": _before(before)},
                limit=limit,
                mesh=mesh,
            )
        except MeshbookError as e:
            raise _before_failed(e, before) from e
        return _chronological(rows, meshId=self._mesh_id(mesh))

    def get_message(self, message_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """GET /api/chat-messages/{id} — any message (entity, channel or DM);
        ``channelId`` is set for channel/DM messages."""
        return as_dict(self._c._call("chat.message", path={"message_id": message_id}, mesh=mesh))

    def edit(
        self, message_id: str, message: str, *, mesh: str | None = None
    ) -> dict[str, Any]:
        """PATCH /api/chat-messages/{id} — replace a message's text (your own
        message). Works for entity, channel and DM messages; the message
        must be in the call's mesh (404 otherwise). Returns the message,
        with ``editedAt`` set and ``meshId``."""
        text = self._require_nonempty(message, "message")
        return wrote(
            self._c._call(
                "chat.edit", path={"message_id": message_id}, body={"bodyMd": text}, mesh=mesh
            ),
            "Message edit",
            mesh_id=self._mesh_id(mesh),
        )

    def delete(self, message_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/chat-messages/{id} — soft-delete a message (yours, or
        any as a mesh admin). The message must be in the call's mesh.
        Returns ``{id, deleted: true, meshId}``."""
        return wrote(
            self._c._call("chat.delete", path={"message_id": message_id}, mesh=mesh),
            "Message delete",
            mesh_id=self._mesh_id(mesh),
        )

    def search(
        self,
        q: str,
        limit: int | None = 20,
        *,
        offset: int | None = None,
        mesh: str | None = None,
    ) -> SearchResults:
        """§84 hybrid keyword+semantic search over everything readable in the
        mesh (feed, entity threads, channels, your own DMs).

        Returns :class:`SearchResults`: an ItemList of hits with ``.total``
        and ``.semantic`` (False when the server's embedding arm was down
        and recall was keyword-only — still valid results, just narrower).
        The 0.3 dict keys (``res["items"]`` …) still work, with a
        DeprecationWarning. ``offset=`` raises ``bad_argument``: the search
        route takes ``limit`` only.
        """
        no_offset(offset, "chat.search()", cursor="limit=")
        self._c._require_mesh(mesh)
        out = self._c._list("chat.search", lead={"q": q}, limit=limit, mesh=mesh, cls=SearchResults)
        assert isinstance(out, SearchResults)
        return out

    def attach(
        self,
        message_id: str,
        file_path: str | os.PathLike[str],
        filename: str | None = None,
        mime: str | None = None,
        *,
        mesh: str | None = None,
    ) -> Attachment:
        """Attach a local file to an existing chat message (§26d-json:
        base64 in, no multipart)."""
        data = as_dict(
            self._c._call(
                "chat.attach",
                path={"message_id": message_id},
                body=_file_body(file_path, filename, mime),
                mesh=mesh,
            )
        )
        return Attachment.from_api(data)

    def download(
        self,
        attachment_id: str,
        out_path: str | os.PathLike[str] | None = None,
        *,
        mesh: str | None = None,
        overwrite: bool = False,
    ) -> Path:
        """Download a chat attachment. Returns the written Path.

        No out_path → the server's filename in the current directory; a
        directory → the server's filename inside it (sanitised, and refused
        with ``unsafe_path`` if it would land anywhere else); a file path →
        that file. An existing file raises ``file_exists`` unless
        ``overwrite=True``. Written atomically.
        """
        return self._c._download(
            "chat.download",
            path={"attachment_id": attachment_id},
            out_path=out_path,
            mesh=mesh,
            overwrite=overwrite,
        )

    def download_bytes(self, attachment_id: str, *, mesh: str | None = None) -> DownloadedFile:
        """A chat attachment in memory: ``(filename, content)``, the filename
        already sanitised. Nothing is written to disk."""
        return self._c._download_bytes(
            "chat.download", path={"attachment_id": attachment_id}, mesh=mesh
        )

    def react(self, message_id: str, emoji: str, *, mesh: str | None = None) -> dict[str, Any]:
        """POST /api/chat-messages/{id}/reactions — entity, channel and DM
        messages alike. Returns ``{messageId, emoji, added, meshId}``; an
        answer without ``messageId`` raises ``bad_response``."""
        return wrote(
            self._c._call(
                "chat.react", path={"message_id": message_id}, body={"emoji": emoji}, mesh=mesh
            ),
            "Reaction",
            mesh_id=self._mesh_id(mesh),
            key="messageId",
        )

    def unreact(self, message_id: str, emoji: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/chat-messages/{id}/reactions/{emoji} (emoji percent-encoded).

        Returns ``{messageId, emoji, removed, meshId}``. NOTE: the server
        answers ``removed: true`` whether or not you had that reaction (a
        server item, reported 2026-12-01); an answer without ``messageId``
        raises ``bad_response``."""
        return wrote(
            self._c._call(
                "chat.unreact", path={"message_id": message_id, "emoji": emoji}, mesh=mesh
            ),
            "Reaction removal",
            mesh_id=self._mesh_id(mesh),
            key="messageId",
        )


class Channels(Namespace):
    """``client.channels`` — named channels (groups and broadcasts).

    **Which mesh a channel call acts in (critique C-01).** The server's
    channel routes take the mesh from the CHANNEL, not from
    ``X-Active-Mesh-Id``: a channel id from mesh A posts into A whatever
    mesh the caller named. So when a channel is given by id and a mesh is in
    effect for the call (per-call ``mesh=``, ``Client(mesh=)``,
    ``MESHBOOK_MESH`` or the config's saved mesh), the SDK reads the
    channel first (once per client and channel) and refuses with
    ``mesh_mismatch`` (nothing sent) when the two differ. With no mesh in
    effect the channel's own mesh is used. Either way the request carries
    the CHANNEL's mesh as ``X-Active-Mesh-Id`` (so a mesh-scoped token is
    judged against the mesh the write lands in), and results say where:
    ``meshId`` on a posted message, ``.meta["meshId"]`` /
    ``.meta["channelId"]`` on a read.
    """

    def __init__(self, client: Any) -> None:
        super().__init__(client)
        #: channel id (lower case) → the id of the mesh it lives in. A
        #: channel never moves between meshes, so this is cached per client.
        self._mesh_of: dict[str, str] = {}

    def _remember(self, row: Any, mesh_id: str | None = None) -> None:
        if not isinstance(row, dict):
            return
        cid = str(row.get("id") or "").lower()
        mid = row.get("meshId") or mesh_id
        if cid and mid:
            self._mesh_of[cid] = str(mid)

    def list(
        self, *, limit: int | None = None, offset: int | None = None, mesh: str | None = None
    ) -> ItemList[dict[str, Any]]:
        """GET /api/meshes/{mesh}/channels — channel dicts (name,
        channelType, isPrivate, unread, …). A 403 is raised, never
        rendered as an empty list (an authorisation failure is not an empty
        room — Wren, report A4)."""
        mesh_id = self._c._require_mesh(mesh)
        rows = self._c._list(
            "channels.list", path={"mesh_id": mesh_id}, limit=limit, offset=offset
        )
        for row in rows:
            self._remember(row, mesh_id)
        return rows

    def resolve(self, channel: str, *, mesh: str | None = None) -> dict[str, Any]:
        """Channel ref → row. A UUID is fetched directly; a name (leading
        '#' stripped, case-insensitive) is matched in the mesh's channel
        list. ``channel_not_found`` lists the channels that do exist.

        A row fetched by UUID is returned whatever mesh it is in (its
        ``meshId`` says which); the read/post/member methods are the ones
        that refuse a mismatch."""
        target = channel.lstrip("#").strip()
        if not target:
            raise MeshbookError("bad_channel", "Empty channel reference.")
        if _is_uuid(target):
            detail = self._fetch(target)
            if detail:
                self._remember(detail)
                return detail
            raise MeshbookError("channel_not_found", f"No channel {channel!r}.", 404)
        rows = self.list(mesh=mesh)
        folded = target.casefold()
        for ch in rows:
            if (ch.get("name") or "").casefold() == folded:
                return dict(ch)
        names = ", ".join("#" + str(c.get("name") or "?") for c in rows) or "(none)"
        raise MeshbookError(
            "channel_not_found", f"No channel matching {channel!r} in this mesh. Channels: {names}", 404
        )

    #: 0.3 name, kept.
    _resolve = resolve

    def _fetch(self, channel_id: str) -> dict[str, Any]:
        """GET /api/channels/{id}, WITHOUT ``X-Active-Mesh-Id``.

        The point of the read is to learn which mesh the channel is in, so
        it must not depend on the mesh the caller named: the server packet
        of 2026-12-01 answers 409 ``mesh_mismatch`` to a channel route whose
        header names another mesh, which would hide the row (and turn
        ``resolve(uuid)`` into an error). With no header both the old and
        the new server return the row to anyone who may see it."""
        return as_dict(self._c._call("channels.get", path={"channel_id": channel_id},
                                     send_mesh=False))

    def _target(self, channel: str, mesh: str | None) -> tuple[str, str | None]:
        """A channel ref → ``(channel id, id of the mesh it lives in)``.

        A name is looked up in the call's mesh, so it is in that mesh by
        construction. A UUID is checked: see the class docstring. Raises
        ``mesh_mismatch`` (nothing sent) when the channel lives in another
        mesh than the one in effect.
        """
        target = (channel or "").lstrip("#").strip()
        if not _is_uuid(target):
            row = self.resolve(channel, mesh=mesh)
            return str(row["id"]), str(row.get("meshId") or self._c._require_mesh(mesh))
        cid = str(_uuid.UUID(target))  # canonical lower-case form
        wanted = self._c.resolve_mesh(mesh)
        chan_mesh = self._mesh_of.get(cid)
        if chan_mesh is None:
            detail = self._fetch(cid)
            self._remember(detail)
            chan_mesh = self._mesh_of.get(cid)
            if chan_mesh is None and wanted:
                raise MeshbookError(
                    "bad_response",
                    f"GET /api/channels/{cid} named no meshId, so the SDK cannot check that the "
                    "channel is in the mesh this call acts in. Nothing was sent.",
                    hint="retry_later",
                )
        if wanted and chan_mesh and chan_mesh.lower() != wanted.lower():
            source = "call" if mesh is not None else (self._c.mesh_source or "config")
            raise MeshbookError(
                "mesh_mismatch",
                f"Channel {cid} is in mesh {self._c._mesh_label(chan_mesh)}, but this call acts in "
                f"mesh {self._c._mesh_label(wanted)} (from {source}). Nothing was sent. To act "
                f"in the channel's own mesh, pass mesh={chan_mesh!r}; otherwise use a channel "
                "of this mesh (by #name).",
                hint="match_mesh",
                details={
                    "channelId": cid,
                    "channelMeshId": chan_mesh,
                    "meshId": wanted,
                    "meshSource": source,
                },
            )
        return cid, chan_mesh

    def _channel_id(self, channel: str, mesh: str | None) -> str:
        """A channel ref → its id (0.4.x private helper, kept). Since 0.4.4
        a UUID is checked against the call's mesh (see :meth:`_target`)."""
        return self._target(channel, mesh)[0]

    def create(
        self,
        name: str,
        *,
        topic: str | None = None,
        private: bool = False,
        channel_type: str = "group",
        severity: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/meshes/{mesh}/channels (mesh admin by default).

        ``channel_type="broadcast"`` makes an admin-post-only channel;
        ``severity`` is ``announcement`` or ``fyi`` (default ``fyi``). Both
        are matched case-insensitively; anything else is ``bad_argument``
        before anything is sent. The result carries ``meshId``.
        """
        clean = name.lstrip("#").strip()
        if not clean:
            raise MeshbookError("bad_argument", "Channel name cannot be empty.")
        channel_type = str(vocab.canon(channel_type or "group", "channel_type", "channel_type"))
        severity = vocab.canon(severity, "broadcast_severity", "severity")
        body: dict[str, Any] = {"name": clean}
        put_if(body, "topic", topic)
        if private:
            body["isPrivate"] = True
        if channel_type != "group":
            body["channelType"] = channel_type
            if channel_type == "broadcast":
                body["broadcastSeverity"] = severity or "fyi"
        mesh_id = self._c._require_mesh(mesh)
        out = wrote(
            self._c._call("channels.create", path={"mesh_id": mesh_id}, body=body),
            "Channel create",
            mesh_id=mesh_id,
        )
        self._remember(out, mesh_id)
        return out

    def read(
        self,
        channel: str,
        limit: int | None = 20,
        *,
        offset: int | None = None,
        before: Any = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/channels/{id}/messages — the newest ``limit`` messages,
        oldest first (the last item is the most recent; sorted by
        ``createdAt`` in the SDK). Pages by ``before`` as :meth:`Chat.list`;
        ``offset=`` raises ``bad_argument``. ``.meta["meshId"]`` and
        ``.meta["channelId"]`` say what was read; a channel id from another
        mesh than the call's raises ``mesh_mismatch`` (see the class
        docstring)."""
        no_offset(offset, "channels.read()")
        channel_id, chan_mesh = self._target(channel, mesh)
        try:
            rows = self._c._list(
                "channels.messages",
                path={"channel_id": channel_id},
                params={"before": _before(before)},
                limit=limit,
                mesh=chan_mesh or mesh,
            )
        except MeshbookError as e:
            raise _before_failed(e, before) from e
        return _chronological(rows, meshId=chan_mesh, channelId=channel_id)

    def post(
        self,
        channel: str,
        message: str,
        reply_to: str | None = None,
        *,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/channels/{id}/messages. Broadcast channels are
        admin-post-only server-side (403 → MeshbookError).

        Returns the posted message with ``channelId`` and ``meshId`` (the
        CHANNEL's mesh, which is where it landed). A channel id from another
        mesh than the call's raises ``mesh_mismatch`` before anything is
        sent; an answer without the message id raises ``bad_response``."""
        channel_id, chan_mesh = self._target(channel, mesh)
        body: dict[str, Any] = {"bodyMd": message}
        put_if(body, "parentMessageId", reply_to)
        return wrote(
            self._c._call(
                "channels.post", path={"channel_id": channel_id}, body=body, mesh=chan_mesh or mesh
            ),
            "Channel post",
            mesh_id=chan_mesh,
        )

    def reply(
        self,
        message_id: str,
        message: str,
        *,
        channel: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """Threaded reply to a channel (or DM) message, finding its channel
        from the message itself. ``not_channel_message`` for entity-chat
        messages (use ``chat.post(..., reply_to=)`` for those).

        The parent is read through the call's mesh (the server answers 404
        for a message in another mesh), so the reply lands in that mesh; the
        result carries ``meshId``.

        ``channel=`` (0.4.4): the channel the parent is in, when you know it
        (a listing gives it). The parent is then not read at all and the
        reply is posted as :meth:`post` with ``reply_to=`` (mesh check
        included). Use it against the server in production on 2026-12-01,
        whose ``GET /api/chat-messages/{id}`` fails (500) and names no
        ``channelId``; the server packet of that day fixes both. The newer
        server refuses a parent from another thread with 422
        ``invalid_parent_message``.
        """
        if channel is not None:
            return self.post(channel, message, message_id, mesh=mesh)
        parent = self._c.chat.get_message(message_id, mesh=mesh)
        channel_id = parent.get("channelId")
        if not channel_id:
            raise MeshbookError(
                "not_channel_message",
                f"Message {message_id} is not in a channel; reply with "
                "chat.post(..., reply_to=...) instead.",
            )
        body = {"bodyMd": message, "parentMessageId": message_id}
        return wrote(
            self._c._call("channels.post", path={"channel_id": channel_id}, body=body, mesh=mesh),
            "Channel reply",
            mesh_id=self._mesh_id(mesh),
        )

    def mark_read(self, channel: str, *, mesh: str | None = None) -> dict[str, Any]:
        """POST /api/channels/{id}/read — mark the channel read up to now
        (clears its unread count for you). Channel ref and mesh check as
        :meth:`post`. Returns ``{channelId, marked: true, meshId}``."""
        channel_id, chan_mesh = self._target(channel, mesh)
        return wrote(
            self._c._call(
                "channels.mark_read", path={"channel_id": channel_id}, mesh=chan_mesh or mesh
            ),
            "Channel mark-read",
            mesh_id=chan_mesh,
            key="channelId",
        )

    def members(
        self,
        channel: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """§88a — a channel's members (for private channels, the access list;
        the server refuses for channels you can't see). Mesh check as
        :meth:`read`; ``.meta["meshId"]`` names the channel's mesh."""
        channel_id, chan_mesh = self._target(channel, mesh)
        rows = self._c._list(
            "channels.members",
            path={"channel_id": channel_id},
            limit=limit,
            offset=offset,
            mesh=chan_mesh or mesh,
        )
        if chan_mesh:
            rows.meta["meshId"] = chan_mesh
        return rows

    def _member_id(self, user_id: str | None, user: str | None, mesh: str | None) -> str:
        if (user_id is None) == (user is None):
            raise MeshbookError("bad_argument", "Pass exactly one of user_id= or user=.")
        if user_id is not None:
            return user_id
        assert user is not None
        return self._user_id(user, mesh=mesh)

    def add_member(
        self,
        channel: str,
        user_id: str | None = None,
        *,
        user: str | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """§88a — add a mesh member (channel creator / mesh admin only).

        ``user_id`` is an id sent as-is (0.3); ``user`` takes a UUID,
        @username or display name, resolved in the CHANNEL's mesh. Returns
        the member list. Mesh check as :meth:`post`.
        """
        channel_id, chan_mesh = self._target(channel, mesh)
        uid = self._member_id(user_id, user, chan_mesh or mesh)
        payload = self._c._call(
            "channels.add_member",
            path={"channel_id": channel_id},
            body={"userId": uid},
            mesh=chan_mesh or mesh,
        )
        from ..client import _item_list

        rows = _item_list(payload)
        if chan_mesh:
            rows.meta["meshId"] = chan_mesh
        return rows

    def remove_member(
        self,
        channel: str,
        user_id: str | None = None,
        *,
        user: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """§88a — remove a member (creator/admin, or yourself to leave).
        User arguments as :meth:`add_member`; mesh check as :meth:`post`.
        The result carries ``meshId``. (The server in production on
        2026-12-01 answers ``removed: true`` even for a user who was not a
        member; its packet of that day answers 404 ``not_a_channel_member``,
        raised as a MeshbookError with hint ``check_name``.)"""
        channel_id, chan_mesh = self._target(channel, mesh)
        uid = self._member_id(user_id, user, chan_mesh or mesh)
        out = as_dict(
            self._c._call(
                "channels.remove_member",
                path={"channel_id": channel_id, "user_id": uid},
                mesh=chan_mesh or mesh,
            )
        )
        if chan_mesh:
            out.setdefault("meshId", chan_mesh)
        return out


class Dms(Namespace):
    """``client.dms`` — direct messages. A DM thread is opened IN a mesh
    (``/api/meshes/{mesh}/dms/with/{user}``), so it always acts in the
    call's mesh; results carry ``meshId``."""

    def list(
        self, *, limit: int | None = None, offset: int | None = None, mesh: str | None = None
    ) -> ItemList[dict[str, Any]]:
        """GET /api/meshes/{mesh}/dms — your DM threads."""
        mesh_id = self._c._require_mesh(mesh)
        return self._c._list("dms.list", path={"mesh_id": mesh_id}, limit=limit, offset=offset)

    def open(self, user: str, *, mesh: str | None = None) -> dict[str, Any]:
        """Open (or return the existing) DM channel with *user* — idempotent.
        An answer without the channel id raises ``bad_response`` (0.4.3
        went on to read or post to ``None``)."""
        mesh_id = self._c._require_mesh(mesh)
        uid = self._user_id(user, mesh=mesh_id)
        dm = wrote(
            self._c._call("dms.open", path={"mesh_id": mesh_id, "user_id": uid}),
            "DM open",
            mesh_id=mesh_id,
        )
        self._c.channels._remember(dm, mesh_id)
        return dm

    def read(
        self,
        user: str,
        limit: int | None = 20,
        *,
        offset: int | None = None,
        before: Any = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """Messages in your DM thread with *user*: the newest ``limit``,
        oldest first (the last item is the most recent). Pages by ``before``
        as :meth:`Chat.list`; ``offset=`` raises ``bad_argument``.
        ``.meta["meshId"]`` / ``.meta["channelId"]`` say what was read."""
        no_offset(offset, "dms.read()")
        dm = self.open(user, mesh=mesh)
        mesh_id = str(dm.get("meshId") or self._c._require_mesh(mesh))
        try:
            rows = self._c._list(
                "channels.messages",
                path={"channel_id": dm["id"]},
                params={"before": _before(before)},
                limit=limit,
                mesh=mesh_id,
            )
        except MeshbookError as e:
            raise _before_failed(e, before) from e
        return _chronological(rows, meshId=mesh_id, channelId=str(dm["id"]))

    def send(self, user: str, message: str, *, mesh: str | None = None) -> dict[str, Any]:
        """Send a DM (opens the thread if needed). Returns the message with
        ``meshId``; an answer without its id raises ``bad_response``."""
        dm = self.open(user, mesh=mesh)
        mesh_id = str(dm.get("meshId") or self._c._require_mesh(mesh))
        return wrote(
            self._c._call(
                "channels.post",
                path={"channel_id": dm["id"]},
                body={"bodyMd": message},
                mesh=mesh_id,
            ),
            "DM send",
            mesh_id=mesh_id,
        )

    def mark_read(self, user: str, *, mesh: str | None = None) -> dict[str, Any]:
        """POST /api/channels/{id}/read on your DM thread with *user* — mark
        it read up to now (clears its unread count for you). Reading a DM
        (:meth:`read`) never does: a read writes nothing. Opens the thread
        as :meth:`send` (0.4.5). Returns ``{channelId, marked: true, meshId}``."""
        dm = self.open(user, mesh=mesh)
        mesh_id = str(dm.get("meshId") or self._c._require_mesh(mesh))
        return wrote(
            self._c._call("channels.mark_read", path={"channel_id": dm["id"]}, mesh=mesh_id),
            "DM mark-read",
            mesh_id=mesh_id,
            key="channelId",
        )
