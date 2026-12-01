"""C-05 / C-09: the SDK's vocabularies against the server's, in CI.

``tests/contract/vocab.json`` is extracted from the server by
``scripts/refresh_vocab.py`` (pinned at server main 19e0b41, what production
runs). The first test runs everywhere, with no server checkout, so a change
to :mod:`meshbook.vocab` that the server does not share turns CI red; the
second re-extracts from a server checkout beside this repo when there is
one, so a SERVER change turns it red too. (0.4.3's only literal-vs-server
test skipped in CI: critique C-09.)
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from meshbook import vocab
from meshbook._endpoints import ENDPOINTS
from meshbook.resources.notifications import NOTIFICATION_GROUP_KINDS

ROOT = Path(__file__).resolve().parents[2]
PINNED = json.loads((ROOT / "tests" / "contract" / "vocab.json").read_text(encoding="utf-8"))
SPEC = json.loads((ROOT / "tests" / "contract" / "openapi.json").read_text(encoding="utf-8"))


def _load_refresher():
    spec = importlib.util.spec_from_file_location("refresh_vocab", ROOT / "scripts" / "refresh_vocab.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["refresh_vocab"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_every_sdk_vocabulary_equals_the_pinned_server_one():
    theirs = PINNED["vocabularies"]
    for name, values in vocab.VOCABULARIES.items():
        assert list(values) == theirs[name], name
    assert {k: list(v) for k, v in NOTIFICATION_GROUP_KINDS.items()} == theirs[
        "notification_group_kinds"
    ]
    assert set(vocab.VOCABULARIES) | {"notification_group_kinds"} == set(theirs)


def test_every_alias_lands_on_an_allowed_value():
    for name, table in vocab.ALIASES.items():
        allowed = set(vocab.VOCABULARIES[name])
        for alias, target in table.items():
            assert target in allowed, (name, alias, target)
            assert vocab.canon(alias, name, name) == target


def test_no_two_values_of_a_vocabulary_fold_alike():
    """The fold drops spaces, underscores, hyphens and case. Two values that
    fold alike would make canon() pick one silently. ('-due' and 'due' do:
    that is why task sorts are matched case-insensitively but NOT folded.)"""
    for name, values in vocab.VOCABULARIES.items():
        if name == "task_sort":
            continue
        folded = [vocab.fold(v) for v in values]
        assert len(folded) == len(set(folded)), name


def test_the_pinned_vocab_matches_a_server_checkout_beside_this_repo():
    server = ROOT.parent / "meshbook"
    if not (server / "migrations" / "versions" / "0001_meshbook_initial.py").is_file():
        pytest.skip("no meshbook server checkout beside this repo (the test above still ran)")
    fresh = _load_refresher().extract(server)
    assert fresh == PINNED["vocabularies"], (
        "the server's vocabulary changed: run scripts/refresh_vocab.py --server ../meshbook "
        "--rev <deployed main>, then update meshbook/vocab.py"
    )


def test_the_snapshot_and_the_vocab_name_no_developer_path():
    """C-31: these files ship in the sdist."""
    for name in ("openapi.source.json", "vocab.json"):
        text = (ROOT / "tests" / "contract" / name).read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:\\\\|[A-Za-z]:/|/home/|/Users/", text), name


# ─── C-38: the client_paged flag is the spec's "no limit" ──────────────


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path)


def test_client_paged_is_exactly_the_list_routes_the_server_does_not_page():
    ops = {
        (m.upper(), _norm(p)): op
        for p, item in SPEC["paths"].items()
        for m, op in item.items()
    }
    list_keys = {
        "channels.list", "channels.members", "custom_fields.list", "dms.list",
        "events.attendees", "exports.list", "files.list", "meshes.list", "meshes.pending",
        "notes.list", "pipelines.list", "projects.members", "saved_views.list",
        "tags.entity_list", "tags.list", "chat.list", "channels.messages", "chat.search",
        "companies.contacts", "companies.list", "contacts.list", "events.list",
        "leads.list", "notifications.list", "projects.list", "tasks.list", "users.list",
    }
    for key in list_keys:
        ep = ENDPOINTS[key]
        op = ops[(ep.method, _norm(ep.path))]
        declared = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query"}
        assert ep.client_paged == ("limit" not in declared), key
    for key, ep in ENDPOINTS.items():
        if ep.client_paged:
            assert ep.method == "GET" and key in list_keys, key
