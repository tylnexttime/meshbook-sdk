"""Tasks, time logs, projects and entity tags."""
from __future__ import annotations

import datetime as _dt
from collections.abc import Iterable, Mapping
from typing import Any

from .. import vocab
from .._times import due_fields, iso_date
from ..client import _is_uuid
from ..errors import MeshbookError
from ..models import ItemList
from ._base import UNSET, Namespace, as_dict, merge_fields, put, put_if, wrote

#: Task priorities, lowest first (the server's own vocabulary; see
#: :mod:`meshbook.vocab`, which every enum argument goes through).
PRIORITIES = vocab.TASK_PRIORITIES
#: Task statuses (the server's own vocabulary).
STATUSES = vocab.TASK_STATUSES
_TERMINAL = vocab.TERMINAL_TASK_STATUSES
#: Project roles the project_members table accepts.
PROJECT_ROLES = vocab.PROJECT_ROLES
#: The server's ``GET /api/tasks?sort=`` values (REPORT-SERVER-102).
TASK_SORTS = vocab.TASK_SORTS


def _tag_key(name: str) -> str:
    """The server's tag-name normalisation (tags.py attach_tag)."""
    return name.strip().lower().replace(" ", "-")


def _tag_after_write(
    c: Any,
    entity_type: str,
    entity_id: str,
    tags: Iterable[str],
    row: dict[str, Any],
    what: str,
    mesh: str | None,
) -> dict[str, Any]:
    """Attach *tags* to an entity that was JUST written; never lose its id.

    ``create(..., tags=)`` / ``update(..., tags=)`` are two or more calls:
    the write, then one attach per tag. Until 0.4.4 a failing attach raised
    straight out of ``create()``, so the caller never saw the id of the
    task or contact that DID get created, and the natural retry created a
    second one (critique C-15; first raised 2026-10-19 as C-30).

    Now every tag is tried, failures are collected, and when any failed a
    ``partial_write`` error is raised whose ``details["result"]`` is the
    written row (with ``tags`` as the server lists them afterwards, when
    that read works, and ``tagErrors``). The message names the id. Nothing
    is raised when every tag landed.
    """
    errors: list[dict[str, Any]] = []
    for name in [n.strip() for n in tags if n and n.strip()]:
        try:
            c.tags.attach(entity_type, entity_id, name, mesh=mesh)
        except MeshbookError as e:
            errors.append(
                {"tag": name, "code": e.code, "message": e.message, "hint": e.hint,
                 "status": e.status}
            )
    try:
        row["tags"] = list(c.tags.of(entity_type, entity_id, mesh=mesh))
    except MeshbookError as e:
        if not errors:
            errors.append(
                {"tag": None, "code": e.code, "message": e.message, "hint": e.hint,
                 "status": e.status}
            )
    if errors:
        row["tagErrors"] = errors
        names = ", ".join(repr(x["tag"]) for x in errors if x["tag"] is not None) or "the tag list"
        status = next((int(x["status"]) for x in errors if x.get("status")), 0)
        raise MeshbookError(
            "partial_write",
            f"{what} {entity_id} WAS written, but tagging failed for {names} "
            f"({errors[0]['code']}: {errors[0]['message']}). Do not repeat the {what.lower()}: "
            "attach the missing tags to that id.",
            status,
            hint="repair_partial_write",
            details={"result": row, "failed": "tags", "tagErrors": errors},
        )
    return row


class Tags(Namespace):
    """``client.tags`` — the mesh's tag dictionary and tags on entities."""

    def list(
        self, *, limit: int | None = None, offset: int | None = None, mesh: str | None = None
    ) -> ItemList[dict[str, Any]]:
        """GET /api/tags — the mesh's tag dictionary."""
        return self._c._list("tags.list", limit=limit, offset=offset, mesh=mesh)

    def of(
        self,
        entity_type: str,
        entity_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/entities/{type}/{id}/tags — the tags on one entity."""
        return self._c._list(
            "tags.entity_list",
            path={"entity_type": entity_type, "entity_id": entity_id},
            limit=limit,
            offset=offset,
            mesh=mesh,
        )

    def attach(
        self,
        entity_type: str,
        entity_id: str,
        name: str | None = None,
        *,
        tag_id: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """Attach a tag by NAME (created in the dictionary if new) or by id."""
        if (name is None) == (tag_id is None):
            raise MeshbookError("bad_argument", "Pass exactly one of name= or tag_id=.")
        body = {"tagId": tag_id} if tag_id else {"name": self._require_nonempty(name, "tag name")}
        return as_dict(
            self._c._call(
                "tags.attach",
                path={"entity_type": entity_type, "entity_id": entity_id},
                body=body,
                mesh=mesh,
            )
        )

    def detach(
        self, entity_type: str, entity_id: str, tag_id: str, *, mesh: str | None = None
    ) -> dict[str, Any]:
        """Remove one tag (by tag id) from an entity."""
        return as_dict(
            self._c._call(
                "tags.detach",
                path={"entity_type": entity_type, "entity_id": entity_id, "tag_id": tag_id},
                mesh=mesh,
            )
        )

    def add(
        self,
        entity_type: str,
        entity_id: str,
        names: Iterable[str],
        *,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """Attach each tag in *names* (by name; new names are created in the
        mesh's dictionary). Never removes a tag — this is what ``tags=`` on
        the create/update methods does, matching @meshbook/sdk. Returns the
        entity's tags afterwards."""
        clean = [n.strip() for n in names if n and n.strip()]
        for n in clean:
            self.attach(entity_type, entity_id, n, mesh=mesh)
        return self.of(entity_type, entity_id, mesh=mesh)

    def set(
        self,
        entity_type: str,
        entity_id: str,
        names: Iterable[str],
        *,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """Make the entity's tags exactly *names* (attach missing, DETACH
        extra) — the explicit, destructive form; ``tags=`` on update methods
        only ever adds.

        Names are compared the way the server stores them (trimmed,
        lower-case, spaces as hyphens). Returns the entity's tags afterwards.
        """
        wanted: dict[str, str] = {}
        for n in names:
            if n and n.strip():
                wanted.setdefault(_tag_key(n), n.strip())
        current = self.of(entity_type, entity_id, mesh=mesh)
        have = {str(t.get("name") or ""): t for t in current}
        for key, original in wanted.items():
            if key not in have:
                self.attach(entity_type, entity_id, original, mesh=mesh)
        for key, row in have.items():
            if key not in wanted and row.get("id"):
                self.detach(entity_type, entity_id, str(row["id"]), mesh=mesh)
        return self.of(entity_type, entity_id, mesh=mesh)


class Tasks(Namespace):
    """``client.tasks`` — project tasks (and time logged against them)."""

    def list(
        self,
        limit: int | None = 50,
        project_id: str | None = None,
        assignee_id: str | None = None,
        status: str | None = None,
        *,
        offset: int | None = None,
        project: str | None = None,
        assignee: str | None = None,
        search: str | None = None,
        sort: str | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/tasks. Rows carry ``priority``, ``dueDate`` / ``dueAt``.

        * ``status``: NotStarted / InProgress / Blocked / Review / Done /
          Cancelled, in any case or spacing (``"done"`` sends ``Done``,
          ``"not started"`` sends ``NotStarted``). Anything else is
          ``bad_argument`` and nothing is sent: the production server
          matches the status exactly, so a misspelt one returned an empty
          page (its 2026-12-01 packet answers 422 ``invalid_status``).
        * ``project`` / ``assignee`` take a name or id (resolved);
          ``project_id`` / ``assignee_id`` are ids sent as-is.
        * ``sort``: ``due`` (dated rows by ``dueDate``, then ``dueAt``;
          undated last), ``priority`` (Urgent first), ``created`` or
          ``title``; prefix ``-`` to reverse. The SERVER sorts the whole set
          and the page comes back in its order (0.4.3 also re-sorted the
          page with a rule of its own, which put a ``dueAt``-only task first
          where the server put it last: critique C-33). Default: the
          server's board order.
        """
        status = vocab.canon(status, "task_status", "status")
        if sort is not None:
            wanted = str(sort).strip().lower()
            if wanted not in TASK_SORTS:
                raise MeshbookError(
                    "bad_argument",
                    f"sort must be one of {', '.join(TASK_SORTS)} (got {sort!r}).",
                    details={"field": "sort", "allowed": list(TASK_SORTS), "got": sort},
                )
            sort = wanted
        if project is not None:
            project_id = str(self._c.projects.resolve(project, mesh=mesh)["id"])
        if assignee is not None:
            assignee_id = self._user_id(assignee, mesh=mesh)
        params = {
            "projectId": project_id,
            "assigneeId": assignee_id,
            "status": status,
            "search": search,
            "sort": sort,
        }
        return self._c._list("tasks.list", params=params, limit=limit, offset=offset, mesh=mesh)

    def list_mine(
        self,
        status: str | None = None,
        limit: int | None = 50,
        *,
        open_only: bool = False,
        offset: int | None = None,
        sort: str | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """Tasks assigned to you (own id via /api/me, cached per client).

        ``open_only=True`` leaves out Done/Cancelled tasks. The server's
        ``status=`` filter matches ONE status, so:

        * with a non-terminal ``status`` the server already filters, and the
          page is returned as-is (paging intact); a terminal ``status``
          (Done / Cancelled) with ``open_only=True`` is ``bad_argument``;
        * without ``status`` the page is filtered client-side, so the result
          can be shorter than ``limit`` while more pages exist. It then
          carries ``total=None`` (the server's figure counted closed tasks
          too; it is kept as ``meta["server_total"]``),
          ``meta["server_rows"]`` (rows the server sent), and
          :attr:`~meshbook.ItemList.has_more` / ``next_offset`` follow the
          server's page, not the filtered length: page on with
          ``offset=rows.next_offset``. (0.4.0 kept the server total and lost
          the raw page length, so offset arithmetic after it was wrong.)

        ``status`` is matched as in :meth:`list` (any case); the closed-status
        check below runs on the canonical value, so ``"done"`` with
        ``open_only=True`` is refused too.
        """
        status = vocab.canon(status, "task_status", "status")
        if open_only and status in _TERMINAL:
            raise MeshbookError(
                "bad_argument",
                f"status={status!r} contradicts open_only=True (it is a closed status).",
            )
        rows = self.list(
            limit=limit,
            assignee_id=self._c._self_user_id(),
            status=status,
            offset=offset,
            sort=sort,
            mesh=mesh,
        )
        if open_only and status is None:
            return ItemList(
                (t for t in rows if t.get("status") not in _TERMINAL),
                total=None,
                limit=rows.limit,
                offset=rows.offset,
                meta=dict(
                    rows.meta,
                    open_only=True,
                    server_rows=len(rows),
                    server_total=rows.total,
                    # An older server's total is the page length, not a count.
                    server_total_exact=rows.total_exact,
                ),
                total_exact=False,
            )
        return rows

    def get(self, task_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """GET /api/tasks/{id} (with assignees, contacts and subtasks)."""
        return as_dict(self._c._call("tasks.get", path={"task_id": task_id}, mesh=mesh))

    def create(
        self,
        project_id: str | None,
        title: str,
        priority: str | None = None,
        description: str | None = None,
        *,
        project: str | None = None,
        due: Any = None,
        assignee: str | None = None,
        tags: Iterable[str] | None = None,
        parent: str | None = None,
        status: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/tasks.

        * ``project_id`` is an id sent as-is; or pass ``project_id=None,
          project="Name"`` to resolve by name or code.
        * ``due``: a ``date`` → ``dueDate``; a timezone-aware ``datetime``
          → ``dueAt`` (naive datetimes are refused).
        * ``assignee``: UUID, @username or display name.
        * ``parent``: the parent task's id (makes this a subtask).
        * ``priority`` / ``status``: matched case-insensitively against the
          server's vocabulary (:mod:`meshbook.vocab`); unknown → ``bad_argument``.
        * ``tags``: attached by name after the task exists; the result
          then carries ``tags``. If any tag fails, ``partial_write`` is
          raised and ``details["result"]`` is the created task (its id
          included): do not create it again.

        The result carries ``meshId`` (the mesh the task was created in).
        An answer without an id raises ``bad_response`` (hint
        ``check_before_retry``).
        """
        priority = vocab.canon(priority, "task_priority", "priority")
        status = vocab.canon(status, "task_status", "status")
        if project is not None:
            project_id = str(self._c.projects.resolve(project, mesh=mesh)["id"])
        if not project_id:
            raise MeshbookError("bad_argument", "A task needs a project (project_id= or project=).")
        body: dict[str, Any] = {"projectId": project_id, "title": title}
        put_if(body, "priority", priority)
        put_if(body, "description", description)
        put_if(body, "status", status)
        if due is not None:
            body.update(due_fields(due))
        if assignee:
            body["assigneeUserId"] = self._user_id(assignee, mesh=mesh)
        put_if(body, "parentTaskId", parent)
        mesh_id = self._mesh_id(mesh)
        created = wrote(
            self._c._call("tasks.create", body=body, mesh=mesh), "Task create", mesh_id=mesh_id
        )
        if tags is not None:
            _tag_after_write(self._c, "task", str(created["id"]), tags, created, "Task", mesh)
        return created

    def update(
        self,
        task_id: str,
        *,
        title: Any = UNSET,
        priority: Any = UNSET,
        description: Any = UNSET,
        due: Any = UNSET,
        assignee: Any = UNSET,
        status: Any = UNSET,
        parent: Any = UNSET,
        tags: Iterable[str] | None = None,
        fields: Mapping[str, Any] | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """PATCH /api/tasks/{id} — edit in place, keeping the task's history
        (§102.4: the old complete-and-recreate lost it).

        Only the arguments you pass are sent; ``None`` clears (``due=None``
        clears both dueDate and dueAt; ``assignee=None`` unassigns).
        ``priority`` / ``status`` are matched case-insensitively (unknown →
        ``bad_argument``, nothing sent). ``tags`` are ADDED (never removed;
        use ``client.tags.set`` or ``client.tags.detach`` to take tags
        off); a tag that fails raises ``partial_write`` with the updated
        task in ``details["result"]``.
        """
        body: dict[str, Any] = {}
        put(body, "title", title)
        put(body, "priority", vocab.canon(priority, "task_priority", "priority"))
        put(body, "description", description)
        put(body, "status", vocab.canon(status, "task_status", "status"))
        if due is not UNSET:
            body.update(due_fields(due))
            if due is not None:
                # Moving between a date and a date-time: clear the other one.
                body.setdefault("dueAt" if "dueDate" in body else "dueDate", None)
        if assignee is not UNSET:
            body["assigneeUserId"] = None if assignee is None else self._user_id(assignee, mesh=mesh)
        put(body, "parentTaskId", parent)
        merge_fields(body, fields)
        if not body and tags is None:
            raise MeshbookError("bad_argument", "Nothing to update: pass at least one field.")
        out: dict[str, Any]
        mesh_id = self._mesh_id(mesh)
        if body:
            out = wrote(
                self._c._call("tasks.update", path={"task_id": task_id}, body=body, mesh=mesh),
                "Task update",
                mesh_id=mesh_id,
            )
        else:
            out = self.get(task_id, mesh=mesh)
        if tags is not None:
            _tag_after_write(self._c, "task", task_id, tags, out, "Task", mesh)
        return out

    def done(self, task_id: str, status: str = "Done", *, mesh: str | None = None) -> dict[str, Any]:
        """PATCH /api/tasks/{id} → a terminal status (default Done; e.g.
        ``status='Cancelled'``, any case).

        Returns the task as the server wrote it, with ``meshId``. An answer
        without the task's id raises ``bad_response`` (hint
        ``check_before_retry``): 0.4.3 returned ``{}``, and the MCP then
        reported ``status: Done`` for a task it had no evidence about.
        """
        status = vocab.canon(status, "task_status", "status")
        return wrote(
            self._c._call(
                "tasks.update", path={"task_id": task_id}, body={"status": status}, mesh=mesh
            ),
            "Task update",
            mesh_id=self._mesh_id(mesh),
        )

    def delete(self, task_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/tasks/{id} (soft delete; :meth:`restore` undoes it)."""
        return as_dict(self._c._call("tasks.delete", path={"task_id": task_id}, mesh=mesh))

    def restore(self, task_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """POST /api/tasks/{id}/restore — undo a soft delete (0.4.4).
        Returns ``{id, restored: true, meshId}``."""
        return wrote(
            self._c._call("tasks.restore", path={"task_id": task_id}, mesh=mesh),
            "Task restore",
            mesh_id=self._mesh_id(mesh),
        )

    def log_time(
        self,
        task_id: str,
        hours: float,
        date: Any = None,
        note: str | None = None,
        *,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/task-time-logs. ``hours`` in (0, 24]; ``date`` is a
        ``date`` or ``'YYYY-MM-DD'`` (default: TODAY IN THE LOCAL TIME ZONE
        of the machine running the code; 0.4.0 used the UTC date, which
        filed an 08:00 Sydney entry under yesterday). Pass ``date=`` when
        the machine's zone is not the one the work was done in."""
        if not isinstance(hours, (int, float)) or isinstance(hours, bool) or not 0 < hours <= 24:
            raise MeshbookError("bad_argument", f"hours must be > 0 and <= 24, got {hours!r}.")
        logged = (
            iso_date(date, "date")
            if date is not None
            else _dt.date.today().isoformat()
        )
        body: dict[str, Any] = {"taskId": task_id, "hours": hours, "loggedForDate": logged}
        put_if(body, "note", note)
        return wrote(
            self._c._call("time_logs.create", body=body, mesh=mesh),
            "Time log",
            mesh_id=self._mesh_id(mesh),
        )


class Projects(Namespace):
    """``client.projects`` — task-container projects."""

    def list(
        self,
        limit: int | None = 50,
        portfolio_id: str | None = None,
        status: str | None = None,
        *,
        offset: int | None = None,
        search: str | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/projects. ``status`` is the server's ``statusFilter``:
        ``active`` (Planning/Active/OnHold) or ``completed``
        (Complete/Cancelled), any case.

        The production server (2026-12-01) acts only on those two exact
        lower-case words and treats any other value as "no filter", so
        0.4.3's raw ``status="Active"`` listed every project, completed ones
        included (critique C-05); the server packet of that day answers 422
        ``invalid_status_filter`` instead. Now ``"Active"`` sends
        ``active``, and anything else (``"Planning"``, ``"done"``) is
        ``bad_argument`` with nothing sent, whichever server is running.
        """
        status = vocab.canon(status, "project_status_filter", "status")
        params = {"portfolioId": portfolio_id, "statusFilter": status, "search": search}
        return self._c._list("projects.list", params=params, limit=limit, offset=offset, mesh=mesh)

    def get(self, project_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """GET /api/projects/{id} (with ``members`` and ``tasks``)."""
        return as_dict(self._c._call("projects.get", path={"project_id": project_id}, mesh=mesh))

    def create(
        self,
        name: str,
        code: str | None = None,
        description: str | None = None,
        portfolio_id: str | None = None,
        *,
        owner: str | None = None,
        status: str | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/projects. ``owner``: UUID, @username or display name.
        ``status``: Planning / Active / OnHold / Complete / Cancelled, any
        case. The result carries ``meshId``."""
        body: dict[str, Any] = {"name": name}
        put_if(body, "code", code)
        put_if(body, "description", description)
        put_if(body, "portfolioId", portfolio_id)
        put_if(body, "status", vocab.canon(status, "project_status", "status"))
        if owner:
            body["ownerUserId"] = self._user_id(owner, mesh=mesh)
        return wrote(
            self._c._call("projects.create", body=body, mesh=mesh),
            "Project create",
            mesh_id=self._mesh_id(mesh),
        )

    def update(
        self,
        project_id: str,
        *,
        name: Any = UNSET,
        code: Any = UNSET,
        description: Any = UNSET,
        status: Any = UNSET,
        owner: Any = UNSET,
        portfolio_id: Any = UNSET,
        start_date: Any = UNSET,
        target_end_date: Any = UNSET,
        progress_pct: Any = UNSET,
        custom_fields: Any = UNSET,
        fields: Mapping[str, Any] | None = None,
        mesh: str | None = None,
    ) -> dict[str, Any]:
        """PATCH /api/projects/{id} — only the arguments you pass are sent.
        Statuses: Planning / Active / OnHold / Complete / Cancelled (any
        case; unknown → ``bad_argument``). The result carries ``meshId``."""
        body: dict[str, Any] = {}
        put(body, "name", name)
        put(body, "code", code)
        put(body, "description", description)
        put(body, "status", vocab.canon(status, "project_status", "status"))
        if owner is not UNSET:
            body["ownerUserId"] = None if owner is None else self._user_id(owner, mesh=mesh)
        put(body, "portfolioId", portfolio_id)
        if start_date is not UNSET:
            body["startDate"] = None if start_date is None else iso_date(start_date, "start_date")
        if target_end_date is not UNSET:
            body["targetEndDate"] = (
                None if target_end_date is None else iso_date(target_end_date, "target_end_date")
            )
        put(body, "progressPct", progress_pct)
        put(body, "customFields", custom_fields)
        merge_fields(body, fields)
        if not body:
            raise MeshbookError("bad_argument", "Nothing to update: pass at least one field.")
        return wrote(
            self._c._call("projects.update", path={"project_id": project_id}, body=body, mesh=mesh),
            "Project update",
            mesh_id=self._mesh_id(mesh),
        )

    def archive(
        self, project_id: str, status: str = "Complete", *, mesh: str | None = None
    ) -> dict[str, Any]:
        """Archive a project: move it to a closed status (default
        ``Complete``; pass ``"Cancelled"`` for abandoned work).

        meshbook has no ``Archived`` status: the closed statuses are what
        ``list(status="completed")`` returns and the active board hides. This
        is NOT a delete — :meth:`delete` soft-deletes into the recycle bin.
        """
        status = vocab.canon(status, vocab.CLOSED_PROJECT_STATUSES, "archive() status")
        return self.update(project_id, status=status, mesh=mesh)

    def members(
        self,
        project_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        mesh: str | None = None,
    ) -> ItemList[dict[str, Any]]:
        """GET /api/projects/{id}/members — the project's EXPLICIT members
        (``project.get()['members']`` also lists task leads/assignees)."""
        return self._c._list(
            "projects.members", path={"project_id": project_id}, limit=limit, offset=offset, mesh=mesh
        )

    def add_member(
        self, project_id: str, user: str, role: str = "Member", *, mesh: str | None = None
    ) -> dict[str, Any]:
        """POST /api/projects/{id}/members — add a mesh member (§102.6).

        ``user``: UUID, @username or display name. ``role``: Owner / Member
        / Watcher / Contributor / Reviewer (any case). Idempotent
        server-side: an existing member comes back ``created: false`` (with
        the role updated if it differs). A user who is not an accepted mesh
        member → 422 ``not_a_mesh_member``.
        """
        role = vocab.canon(role, "project_role", "role")
        uid = self._user_id(user, mesh=mesh)
        return as_dict(
            self._c._call(
                "projects.add_member",
                path={"project_id": project_id},
                body={"userId": uid, "roleOnProject": role},
                mesh=mesh,
            )
        )

    def remove_member(self, project_id: str, user: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/projects/{id}/members/{userId} → ``{projectId, userId, removed: true}``."""
        uid = self._user_id(user, mesh=mesh)
        return as_dict(
            self._c._call(
                "projects.remove_member", path={"project_id": project_id, "user_id": uid}, mesh=mesh
            )
        )

    def delete(self, project_id: str, *, mesh: str | None = None) -> dict[str, Any]:
        """DELETE /api/projects/{id} (soft delete)."""
        return as_dict(self._c._call("projects.delete", path={"project_id": project_id}, mesh=mesh))

    def resolve(self, project: str, *, mesh: str | None = None) -> dict[str, Any]:
        """A project ref (UUID, exact name, or code) → a project row.
        ``project_not_found`` / ``project_ambiguous`` otherwise."""
        target = self._require_nonempty(project, "project")
        if _is_uuid(target):
            return {"id": target}
        rows = self.list(search=target, limit=100, mesh=mesh)
        folded = target.casefold()
        hits = [
            p
            for p in rows
            if (p.get("name") or "").casefold() == folded
            or (p.get("code") or "").casefold() == folded
        ]
        if len(hits) == 1:
            return dict(hits[0])
        if not hits:
            raise MeshbookError("project_not_found", f"No project named {target!r}.", 404)
        listing = "; ".join(f"{p.get('name')} ({p.get('id')})" for p in hits)
        raise MeshbookError(
            "project_ambiguous", f"Several projects match {target!r}: {listing}. Pass the id."
        )
