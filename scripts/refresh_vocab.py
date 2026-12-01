#!/usr/bin/env python3
"""refresh_vocab — extract the server's closed vocabularies into
``tests/contract/vocab.json`` (stdlib only; critique C-05 / C-09).

The SDK's :mod:`meshbook.vocab` must match the values the server's database
and routers accept. A test compares the SDK with the VENDORED
``vocab.json`` on every CI run (no server checkout needed), and another
re-extracts it from a server checkout beside this repo when there is one,
so a server change turns CI red instead of shipping a filter that silently
matches nothing (the 2026-12-01 cron incident: 'done' vs 'Done').

Sources, all read as TEXT (nothing from the server is imported or run):

* ``migrations/versions/0001_meshbook_initial.py`` — the CHECK constraints
  (``<column> IN ('A','B',...)``) and the ``ENTITY_TYPES`` tuple;
* ``migrations/versions/0013_channels_dms_broadcasts.py`` — channel types
  and broadcast severities;
* ``app/routers/projects.py`` — the two ``statusFilter`` words;
* ``app/routers/tasks.py`` — ``_TASK_SORTS``;
* ``app/models/mesh.py`` — ``MeshMemberRole``;
* ``app/routers/notifications.py`` — ``GROUP_KINDS``.

  python scripts/refresh_vocab.py --server ../meshbook          # rewrite
  python scripts/refresh_vocab.py --server ../meshbook --check  # exit 1 on drift
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent.parent / "tests" / "contract" / "vocab.json"

#: vocabulary name -> CHECK constraint name in the initial migration.
CHECKS = {
    "task_status": "ck_tasks_status",
    "task_priority": "ck_tasks_priority",
    "project_status": "ck_projects_status",
    "project_role": "ck_project_members_role",
    "event_type": "ck_calendar_events_type",
    "recurrence_frequency": "ck_calendar_recurrence_freq",
    "attendee_response": "ck_calendar_attendees_response",
    "custom_field_entity": "ck_custom_field_definitions_entity",
    "saved_view_module": "ck_saved_views_module",
}


def _in_list(text: str) -> list[str]:
    m = re.search(r"\bIN\s*\(([^)]*)\)", text)
    if not m:
        raise SystemExit(f"refresh_vocab: no IN (...) list in {text!r}")
    return re.findall(r"'([^']*)'", m.group(1))


def _check_constraints(source: str) -> dict[str, str]:
    """constraint name -> its SQL text, from sa.CheckConstraint(sql, name=...) calls."""
    out: dict[str, str] = {}
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "CheckConstraint"):
            continue
        name = next((k.value for k in node.keywords if k.arg == "name"), None)
        if not (isinstance(name, ast.Constant) and node.args):
            continue
        sql = node.args[0]
        if isinstance(sql, ast.Constant) and isinstance(sql.value, str):
            out[str(name.value)] = sql.value
    return out


def _assigned(source: str, target: str) -> Any:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == target for t in targets):
                return ast.literal_eval(node.value) if node.value is not None else None
    raise SystemExit(f"refresh_vocab: {target} not found")


def _dict_keys(source: str, target: str) -> list[str]:
    """Keys of a dict literal whose VALUES need not be literals (f-strings)."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == target for t in targets):
                assert isinstance(node.value, ast.Dict)
                return [ast.literal_eval(k) for k in node.value.keys if k is not None]
    raise SystemExit(f"refresh_vocab: {target} not found")


def _enum_values(source: str, cls: str) -> list[str]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            return [
                stmt.value.value
                for stmt in node.body
                if isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ]
    raise SystemExit(f"refresh_vocab: class {cls} not found")


def extract(server: Path, rev: str | None = None) -> dict[str, Any]:
    """Every vocabulary, from a server checkout at *server* (its working
    tree, or the commit *rev* when given: ``git show rev:path``, read-only)."""
    def read(rel: str) -> str:
        if rev is None:
            return (server / rel).read_text(encoding="utf-8")
        out = subprocess.run(
            ["git", "-C", str(server), "show", f"{rev}:{rel}"],
            capture_output=True, timeout=30, check=False,
        )
        if out.returncode != 0:
            raise SystemExit(f"refresh_vocab: git show {rev}:{rel} failed")
        return out.stdout.decode("utf-8")

    initial = read("migrations/versions/0001_meshbook_initial.py")
    checks = _check_constraints(initial)
    vocab: dict[str, Any] = {name: _in_list(checks[ck]) for name, ck in CHECKS.items()}
    vocab["entity_type"] = list(_assigned(initial, "ENTITY_TYPES"))
    channels = _check_constraints(read("migrations/versions/0013_channels_dms_broadcasts.py"))
    # 'dm' channels are made only by the DM route (dms.open), never created by name.
    vocab["channel_type"] = [t for t in _in_list(channels["ck_channels_type"]) if t != "dm"]
    severity_sql = channels["ck_channels_broadcast_severity"]
    vocab["broadcast_severity"] = _in_list(severity_sql[severity_sql.index("broadcast_severity"):])
    vocab["project_status_filter"] = re.findall(
        r'status_filter\s*==\s*"([^"]+)"', read("app/routers/projects.py")
    )
    vocab["task_sort"] = _dict_keys(read("app/routers/tasks.py"), "_TASK_SORTS")
    vocab["mesh_role"] = _enum_values(read("app/models/mesh.py"), "MeshMemberRole")
    kinds = _assigned(read("app/routers/notifications.py"), "GROUP_KINDS")
    vocab["notification_group_kinds"] = {k: list(v) for k, v in kinds.items()}
    return vocab


def _server_head(server: Path, rev: str | None = None) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(server), "rev-parse", "--short", rev or "HEAD"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="refresh_vocab")
    ap.add_argument("--server", required=True, help="a meshbook server checkout")
    ap.add_argument("--rev", default=None,
                    help="read the files at this commit (git show) instead of the working tree; "
                         "use what production runs, e.g. the deployed main")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--check", action="store_true", help="compare only; exit 1 on drift")
    args = ap.parse_args(argv)
    server = Path(args.server)
    vocab = extract(server, args.rev)
    out = Path(args.out)
    if args.check:
        pinned = json.loads(out.read_text(encoding="utf-8"))["vocabularies"]
        if pinned != vocab:
            for key in sorted(set(pinned) | set(vocab)):
                if pinned.get(key) != vocab.get(key):
                    print(f"DRIFT {key}: pinned {pinned.get(key)!r} server {vocab.get(key)!r}")
            return 1
        print("vocab.json matches the server checkout")
        return 0
    doc = {
        "source": "../meshbook (server repo, read as text)",
        "serverCommit": _server_head(server, args.rev),
        "files": [
            "migrations/versions/0001_meshbook_initial.py",
            "migrations/versions/0013_channels_dms_broadcasts.py",
            "app/routers/projects.py",
            "app/routers/tasks.py",
            "app/models/mesh.py",
            "app/routers/notifications.py",
        ],
        "vocabularies": vocab,
    }
    out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out} ({len(vocab)} vocabularies, server {doc['serverCommit']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
