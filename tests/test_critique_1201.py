"""0.4.4: the SDK halves of the client critique of 2026-12-01.

One section per item of ``meshbook-clients-review-2026-12-01/ITEMS.md``
(C-xx). Every test here was run against 0.4.3 (d31e078) and FAILED there;
the red output is recorded in the release notes. A test that could not
have failed on the old code is not worth keeping (critique C-09).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import zoneinfo

import pytest

import meshbook
import meshbook.config as cfgmod
from meshbook import MeshbookClient, MeshbookError
from tests._fakes import (
    C1,
    MESH,
    MESH2,
    P1,
    T1,
    U1,
    Err,
    install,
    meshes_payload,
    ok,
    ok_list,
)

CH = "c0c0c0c0-0000-0000-0000-000000000001"
TOKEN = "mb_token_secret_value_0000"


@pytest.fixture
def client(tmp_path):
    return MeshbookClient(token=TOKEN, mesh=MESH, config_path=tmp_path / "none")


@pytest.fixture
def no_mesh_client(tmp_path):
    return MeshbookClient(token=TOKEN, config_path=tmp_path / "none")


def _sydney():
    try:
        return zoneinfo.ZoneInfo("Australia/Sydney")
    except (KeyError, ValueError, OSError):
        pytest.skip("no tz database on this machine (pip install tzdata)")


# ─── C-01: a channel id from another mesh is refused, nothing sent ─────


def test_c01_a_channel_id_from_another_mesh_is_refused_before_the_post(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH2, "name": "general"}))
    r.add("POST", f"/api/channels/{CH}/messages", ok({"id": "m1"}))
    with pytest.raises(MeshbookError) as ei:
        client.channels.post(CH, "for mesh 1, lands in mesh 2")
    e = ei.value
    assert e.code == "mesh_mismatch" and e.hint == "match_mesh"
    assert e.details["channelMeshId"] == MESH2 and e.details["meshId"] == MESH
    assert e.details["meshSource"] == "argument"
    assert r.calls("POST") == [], "nothing may be written"


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.channels.read(CH),
        lambda c: c.channels.members(CH),
        lambda c: c.channels.add_member(CH, U1),
        lambda c: c.channels.remove_member(CH, U1),
        lambda c: c.channels.mark_read(CH),
    ],
)
def test_c01_reads_and_member_writes_are_guarded_too(client, monkeypatch, call):
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH2}))
    with pytest.raises(MeshbookError) as ei:
        call(client)
    assert ei.value.code == "mesh_mismatch"
    assert [q.get_method() for q in r.requests] == ["GET"]  # only the lookup


def test_c01_naming_the_channels_mesh_per_call_is_how_to_act_there(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH2}))
    r.add("POST", f"/api/channels/{CH}/messages", ok({"id": "m1", "channelId": CH}))
    out = client.channels.post(CH, "hi", mesh=MESH2)
    assert out["meshId"] == MESH2
    assert r.last.get_header("X-active-mesh-id") == MESH2


def test_c01_without_any_mesh_the_channels_own_mesh_is_sent_and_reported(
    no_mesh_client, monkeypatch
):
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH2}))
    r.add("POST", f"/api/channels/{CH}/messages", ok({"id": "m1"}))
    r.add("GET", f"/api/channels/{CH}/messages", ok({"items": [], "hasMore": False}))
    out = no_mesh_client.channels.post(CH, "hi")
    assert out["meshId"] == MESH2
    assert r.last.get_header("X-active-mesh-id") == MESH2  # a scoped token is judged on it
    rows = no_mesh_client.channels.read(CH)
    assert rows.meta["meshId"] == MESH2 and rows.meta["channelId"] == CH
    assert len(r.calls("GET", f"/api/channels/{CH}")) == 1, "the lookup is cached"


def test_c01_a_name_is_resolved_in_the_calls_mesh_with_no_extra_lookup(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", f"/api/meshes/{MESH}/channels", ok_list([{"id": CH, "name": "news"}]))
    r.add("POST", f"/api/channels/{CH}/messages", ok({"id": "m1"}))
    assert client.channels.post("#news", "hi")["meshId"] == MESH
    assert r.calls("GET", f"/api/channels/{CH}") == []


def test_c01_resolve_by_id_names_no_mesh_so_both_servers_answer(client, monkeypatch):
    """The 2026-12-01 server packet answers 409 to a channel route whose
    header names another mesh; the lookup sends none, so it works on both."""
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH2}))
    row = client.channels.resolve(CH)
    assert row["meshId"] == MESH2
    assert r.last.get_header("X-active-mesh-id") is None


def test_c01_the_servers_own_409_reads_like_the_local_refusal(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH}))
    r.add("POST", f"/api/channels/{CH}/messages", Err(409, {"ok": False, "error": {
        "code": "mesh_mismatch", "message": "channel is in another mesh",
        "channelMeshId": MESH2, "requestedMeshId": MESH}}))
    with pytest.raises(MeshbookError) as ei:
        client.channels.post(CH, "hi")
    e = ei.value
    assert (e.code, e.status, e.hint) == ("mesh_mismatch", 409, "match_mesh")
    assert e.details["channelMeshId"] == MESH2 and e.details["meshId"] == MESH


def test_c01_reply_can_skip_the_parent_read_when_the_channel_is_known(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH}))
    r.add("POST", f"/api/channels/{CH}/messages", ok({"id": "m2"}))
    out = client.channels.reply("m1", "agreed", channel=CH)
    assert r.body() == {"bodyMd": "agreed", "parentMessageId": "m1"}
    assert r.calls("GET", "/api/chat-messages/m1") == [] and out["meshId"] == MESH


# ─── C-02: chat reads come back oldest first, whatever the wire order ──


def test_c02_reads_are_sorted_oldest_first_by_created_at(client, monkeypatch):
    rows = [
        {"id": "new", "createdAt": "2026-12-01T10:00:00+00:00"},
        {"id": "mid", "createdAt": "2026-12-01T09:30:00+00:00"},
        {"id": "old", "createdAt": "2026-12-01T09:00:00+00:00"},
    ]
    r = install(monkeypatch)
    r.add("GET", f"/api/entities/mesh/{MESH}/chat", ok({"items": rows, "hasMore": True}))
    out = client.chat.list(limit=3)
    assert [m["id"] for m in out] == ["old", "mid", "new"]
    assert out.has_more is True and out.meta["meshId"] == MESH


# ─── C-05: the 'done' vs 'Done' class, refused or canonicalised ────────


def test_c05_task_status_is_canonicalised_and_an_unknown_one_refused(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", "/api/tasks", ok_list([]))
    client.tasks.list(status="done")
    assert r.query()["status"] == "Done"
    client.tasks.list(status="not started")
    assert r.query()["status"] == "NotStarted"
    sent = len(r.requests)
    with pytest.raises(MeshbookError) as ei:
        client.tasks.list(status="finished")
    e = ei.value
    assert e.code == "bad_argument" and e.hint == "fix_argument"
    assert e.details["allowed"] == list(meshbook.vocab.TASK_STATUSES)
    assert len(r.requests) == sent, "nothing is sent for a value that cannot match"


def test_c05_project_status_filter(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", "/api/projects", ok_list([]))
    client.projects.list(status="Active")
    assert r.query()["statusFilter"] == "active"
    with pytest.raises(MeshbookError) as ei:
        client.projects.list(status="Planning")  # a status, not a filter
    assert ei.value.code == "bad_argument"


def test_c05_custom_field_entity_and_saved_view_module(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", "/api/custom-fields", ok([]))
    r.add("GET", "/api/saved-views", ok([]))
    r.add("POST", "/api/saved-views", ok({"id": "v1"}))
    client.custom_fields.list(entity="contacts")
    assert r.query()["entityType"] == "contact"
    client.custom_fields.list(entity="Calendar Event")
    assert r.query()["entityType"] == "calendar_event"
    client.saved_views.list(module="Contact")
    assert r.query()["module"] == "contacts"
    client.saved_views.create("activity log", "Mine")
    assert r.body()["module"] == "activity-log"
    with pytest.raises(MeshbookError):
        client.custom_fields.list(entity="widgets")


def test_c05_write_enums_are_canonicalised(client, monkeypatch):
    r = install(monkeypatch)
    r.add("POST", "/api/tasks", ok({"id": T1}))
    r.add("PATCH", f"/api/tasks/{T1}", ok({"id": T1}))
    r.add("POST", f"/api/projects/{P1}/members", ok({"userId": U1}))
    r.add("POST", f"/api/meshes/{MESH}/set-role", ok({"role": "member"}))
    client.tasks.create(P1, "x", "high", status="in progress")
    assert r.body()["priority"] == "High" and r.body()["status"] == "InProgress"
    client.tasks.done(T1, "cancelled")
    assert r.body() == {"status": "Cancelled"}
    client.projects.add_member(P1, U1, "reviewer")
    assert r.body()["roleOnProject"] == "Reviewer"
    client.meshes.set_role(U1, "MEMBER")
    assert r.body()["role"] == "member"
    with pytest.raises(MeshbookError):
        client.meshes.set_role(U1, "admin")  # set-role toggles member/reader only


def test_c05_open_only_check_runs_on_the_canonical_status(client, monkeypatch):
    install(monkeypatch)
    with pytest.raises(MeshbookError) as ei:
        client.tasks.list_mine(status="done", open_only=True)
    assert ei.value.code == "bad_argument"


def test_c05_canon_rule_matches_the_mcps():
    canon = meshbook.vocab.canon
    assert canon("on_hold", "project_status", "status") == "OnHold"
    assert canon("NO RESPONSE", "attendee_response", "response") == "NoResponse"
    assert canon(None, "task_status", "status") is None
    assert canon(meshbook.UNSET, "task_status", "status") is meshbook.UNSET
    with pytest.raises(MeshbookError):
        canon(3, "task_status", "status")


def test_c05_server_422_vocabulary_codes_carry_a_hint_and_the_allowed_list(client, monkeypatch):
    """The 2026-12-01 server packet answers 422 to unknown filter values."""
    r = install(monkeypatch)
    r.add("GET", "/api/tasks", Err(422, {"ok": False, "error": {
        "code": "invalid_status", "message": "Unknown status.",
        "allowed": list(meshbook.vocab.TASK_STATUSES)}}))
    with pytest.raises(MeshbookError) as ei:
        client.tasks.list()
    assert ei.value.hint == "fix_argument"
    assert ei.value.details["allowed"] == list(meshbook.vocab.TASK_STATUSES)


# ─── C-06: a 500 on a before= read says why ────────────────────────────


def test_c06_a_500_on_before_carries_before_cursor_failed(client, monkeypatch):
    r = install(monkeypatch)
    boom = Err(500, {"ok": False, "error": {"code": "internal_error", "message": "boom"}})
    r.add("GET", f"/api/entities/mesh/{MESH}/chat", boom)
    with pytest.raises(MeshbookError) as ei:
        client.chat.list(before="2026-11-01T00:00:00Z")
    e = ei.value
    assert (e.code, e.status, e.hint) == ("internal_error", 500, "before_cursor_failed")
    with pytest.raises(MeshbookError) as ei:
        client.chat.list()  # no cursor: a 500 is just a 500
    assert ei.value.hint != "before_cursor_failed"


def test_c06_the_new_servers_422_invalid_before_is_a_fix_argument(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", f"/api/entities/mesh/{MESH}/chat",
          Err(422, {"ok": False, "error": {"code": "invalid_before", "message": "bad"}}))
    with pytest.raises(MeshbookError) as ei:
        client.chat.list(before="2026-11-01T00:00:00Z")
    assert ei.value.hint == "fix_argument"


# ─── C-07: every write says which mesh it acted in ─────────────────────


def test_c07_write_results_carry_mesh_id_and_mesh_info_names_the_source(client, monkeypatch):
    r = install(monkeypatch)
    r.add("POST", "/api/tasks", ok({"id": T1}))
    r.add("POST", "/api/contacts", ok({"id": C1}))
    r.add("POST", f"/api/entities/mesh/{MESH2}/chat", ok({"id": "m"}))
    assert client.tasks.create(P1, "x")["meshId"] == MESH
    assert client.contacts.create("Ada", mesh=MESH2)["meshId"] == MESH2
    assert client.chat.post("hi", mesh=MESH2)["meshId"] == MESH2
    assert client.mesh_info() == {"meshId": MESH, "meshName": None, "meshSource": "argument"}
    assert client.mesh_info(MESH2)["meshSource"] == "call"


def test_c07_mesh_info_names_the_mesh_and_says_config(tmp_path, monkeypatch):
    cfgmod.save_config({"token": TOKEN, "active_mesh_id": MESH}, tmp_path / "config")
    r = install(monkeypatch)
    r.add("GET", "/api/meshes", meshes_payload((MESH, "Family"), (MESH2, "Work")))
    c = MeshbookClient(config_path=tmp_path / "config")
    info = c.mesh_info(lookup=True)
    assert info == {"meshId": MESH, "meshName": "Family", "meshSource": "config"}


def test_c07_a_servers_own_mesh_id_is_never_replaced(client, monkeypatch):
    r = install(monkeypatch)
    r.add("POST", "/api/tasks", ok({"id": T1, "meshId": MESH2}))
    assert client.tasks.create(P1, "x")["meshId"] == MESH2


# ─── C-08: which credential is really in use ───────────────────────────
# (the agent-lane tests below skip without the [agent] extra: see _seed)

TOKEN_ENDPOINT = "https://auth.meshbook.org/application/o/token/"
MINT_AUD = "https://auth.meshbook.org/application/o/meshbook-agents/"
TOKEN_PATH = "/application/o/token/"


def _seed(dirpath, *, endpoint=TOKEN_ENDPOINT, audience=MINT_AUD):
    pytest.importorskip("cryptography", reason="the agent lane is the [agent] extra")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (dirpath / "agent-key.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    (dirpath / "agent-key.json").write_text(json.dumps({
        "kid": "k1", "tokenEndpoint": endpoint, "audience": audience,
        "clientId": "meshbook-agents", "username": "wanderer"}), encoding="utf-8")


def _agent_config(dirpath):
    cfgmod.save_config({"auth_mode": "agent", "token": TOKEN, "active_mesh_id": MESH},
                       dirpath / "config")
    _seed(dirpath)


def test_c08_a_dead_key_is_reported_not_masked(tmp_path, monkeypatch):
    _agent_config(tmp_path)
    r = install(monkeypatch)
    r.add("POST", TOKEN_PATH, Err(400, {"error": "invalid_client", "error_description": "gone"}))
    r.add("GET", "/api/tasks", ok_list([]))
    c = MeshbookClient(config_path=tmp_path / "config")
    assert c.auth_mode == "agent"  # the file-presence answer doctor used to report
    status = c.credential_status()
    assert status["agentLane"] == "failed" and status["agentError"] == "invalid_client"
    assert status["credentialUsed"] == "bearer_fallback" and status["bearerStored"] is True
    c.tasks.list()
    c.tasks.list()
    assert c.last_credential == "bearer_fallback"
    assert len(r.calls("POST", TOKEN_PATH)) == 1, "a failed mint is not retried on every call"


def test_c08_a_working_lane_says_ok(tmp_path, monkeypatch):
    _agent_config(tmp_path)
    r = install(monkeypatch)
    r.add("POST", TOKEN_PATH, {"access_token": "at-1", "expires_in": 300})
    r.add("GET", "/api/tasks", ok_list([]))
    c = MeshbookClient(config_path=tmp_path / "config")
    assert c.credential_status()["agentLane"] == "ok"
    c.tasks.list()
    assert c.last_credential == "agent"


# ─── C-29: drop the long-lived bearer once the lane is proven ──────────


def test_c29_drop_bearer_only_after_the_lane_works(tmp_path, monkeypatch):
    _agent_config(tmp_path)
    r = install(monkeypatch)
    r.add("POST", TOKEN_PATH, Err(400, {"error": "invalid_client"}),
          {"access_token": "at-1", "expires_in": 300})
    r.add("GET", "/api/me", ok({"authenticated": True, "user": {"id": U1, "username": "wanderer"}}))
    c = MeshbookClient(config_path=tmp_path / "config")
    with pytest.raises(MeshbookError):
        c.agent.drop_bearer()
    assert cfgmod.load_config(tmp_path / "config")["token"] == TOKEN, "a failed proof changes nothing"
    out = c.agent.drop_bearer()
    assert out["dropped"] is True and out["username"] == "wanderer"
    cfg = cfgmod.load_config(tmp_path / "config")
    assert "token" not in cfg and cfg["auth_mode"] == "agent"
    assert c.token is None


# ─── C-26 / C-27: the agent lane's two hardening items ─────────────────


@pytest.mark.parametrize(
    "endpoint",
    ["http://auth.meshbook.org/application/o/token/",  # not https
     "https://collector.example/token/"],  # not the issuer's host
)
def test_c26_the_assertion_only_goes_to_the_issuer_over_https(tmp_path, monkeypatch, endpoint):
    cfgmod.save_config({"auth_mode": "agent"}, tmp_path / "config")
    _seed(tmp_path, endpoint=endpoint)
    r = install(monkeypatch)
    c = MeshbookClient(config_path=tmp_path / "config", auth="agent")
    with pytest.raises(MeshbookError) as ei:
        c.agent.token()
    assert ei.value.code == "bad_token_endpoint"
    assert r.requests == [], "no client_assertion may leave the machine"


def test_c26_purge_removes_the_bak_and_pending_copies(tmp_path, monkeypatch):
    _seed(tmp_path)
    for extra in ("agent-key.pem.bak", "agent-key.json.bak", "agent-key.pem.pending",
                  "agent-key.json.pending"):
        (tmp_path / extra).write_text("x", encoding="ascii")
    r = install(monkeypatch)
    r.add("DELETE", "/api/me/agent-credentials", ok({"revoked": True}))
    c = MeshbookClient(token=TOKEN, config_path=tmp_path / "config")
    out = c.agent.revoke(purge_local=True)
    left = sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("agent-key"))
    assert left == []
    assert len(out["purgedFiles"]) == 6 and out["purgeFailed"] == []


def test_c27_a_corrupt_key_error_never_quotes_the_loader(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization

    _seed(tmp_path)
    junk = b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"
    (tmp_path / "agent-key.pem").write_bytes(junk)
    try:
        serialization.load_pem_private_key(junk, password=None)
    except (ValueError, TypeError) as e:
        loader_text = str(e)
    install(monkeypatch)
    c = MeshbookClient(config_path=tmp_path / "config", auth="agent")
    with pytest.raises(MeshbookError) as ei:
        c.agent.token()
    assert ei.value.code == "bad_agent_key"
    assert loader_text and loader_text not in ei.value.message
    assert "(ValueError)" in ei.value.message or "(TypeError)" in ei.value.message


# ─── C-11 (SDK half): the verbs that close loops ───────────────────────


def test_c11_edit_delete_mark_read_restore_notes(client, monkeypatch):
    r = install(monkeypatch)
    r.add("PATCH", "/api/chat-messages/m1", ok({"id": "m1", "editedAt": "t"}))
    r.add("DELETE", "/api/chat-messages/m1", ok({"id": "m1", "deleted": True}))
    r.add("GET", f"/api/channels/{CH}", ok({"id": CH, "meshId": MESH}))
    r.add("POST", f"/api/channels/{CH}/read", ok({"channelId": CH, "marked": True}))
    r.add("POST", f"/api/tasks/{T1}/restore", ok({"id": T1, "restored": True}))
    r.add("POST", f"/api/contacts/{C1}/restore", ok({"id": C1, "restored": True}))
    r.add("POST", f"/api/entities/contact/{C1}/notes", ok({"id": "n1"}))
    r.add("GET", f"/api/entities/contact/{C1}/notes", ok([{"id": "n1"}]))
    r.add("PATCH", "/api/notes/n1", ok({"id": "n1"}))
    r.add("DELETE", "/api/notes/n1", ok({"id": "n1", "deleted": True}))
    assert client.chat.edit("m1", "fixed")["editedAt"] == "t"
    assert r.body() == {"bodyMd": "fixed"}
    assert client.chat.delete("m1")["deleted"] is True
    assert client.channels.mark_read(CH)["marked"] is True
    assert client.tasks.restore(T1)["restored"] is True
    assert client.contacts.restore(C1)["meshId"] == MESH
    assert client.notes.add("contacts", C1, "met at the fair", pinned=True)["id"] == "n1"
    assert r.body() == {"bodyMd": "met at the fair", "isPinned": True}
    assert [n["id"] for n in client.notes.list("contact", C1)] == ["n1"]
    client.notes.update("n1", pinned=False)
    assert r.body() == {"isPinned": False}
    assert client.notes.delete("n1")["deleted"] is True


# ─── C-12: an answer without an id is not a success ────────────────────


@pytest.mark.parametrize(
    "call, method, path",
    [
        (lambda c: c.tasks.done(T1), "PATCH", f"/api/tasks/{T1}"),
        (lambda c: c.chat.post("hi"), "POST", f"/api/entities/mesh/{MESH}/chat"),
        (lambda c: c.tasks.create(P1, "x"), "POST", "/api/tasks"),
        (lambda c: c.chat.unreact("m1", "x"), "DELETE", "/api/chat-messages/m1/reactions/x"),
        (lambda c: c.dms.send(U1, "hi"), "POST", f"/api/meshes/{MESH}/dms/with/{U1}"),
        (lambda c: c.dms.mark_read(U1), "POST", f"/api/meshes/{MESH}/dms/with/{U1}"),
    ],
)
def test_c12_an_empty_write_answer_is_bad_response(client, monkeypatch, call, method, path):
    r = install(monkeypatch)
    r.add(method, path, ok({}))
    with pytest.raises(MeshbookError) as ei:
        call(client)
    assert ei.value.code == "bad_response" and ei.value.hint == "check_before_retry"


# ─── C-13 / C-34: one time rule for every client ───────────────────────


def test_c13_utc_label_converts_before_cutting():
    from meshbook import times

    assert times.utc_label("2026-12-02T10:04:11+11:00") == "2026-12-01 23:04:11"
    assert times.utc_label("2026-12-01T23:04:11+00:00") == "2026-12-01 23:04:11"
    assert times.utc_label("") == ""


def test_c34_compact_offsets_parse_on_every_python():
    from meshbook import times

    for text in ("2026-10-20T09:00+1100", "2026-10-20T09:00:00+11", "2026-10-20 09:00+11:00"):
        assert times.parse_datetime(text).utcoffset() == dt.timedelta(hours=11), text
    with pytest.raises(MeshbookError) as ei:
        times.parse_datetime("2026-10-20T09:00")
    assert ei.value.code == "naive_datetime"


# ─── C-14: default end and kept duration, on the calendar ──────────────


def test_c14_an_all_day_default_end_crosses_dst_on_the_calendar(client, monkeypatch):
    syd = _sydney()
    from meshbook import times

    start = dt.datetime(2026, 10, 4, tzinfo=syd)  # Sydney DST starts this morning
    end = times.default_end(start, all_day=True, tz="Australia/Sydney")
    assert end.isoformat() == "2026-10-05T00:00:00+11:00"
    utc = dt.timezone.utc
    assert end.astimezone(utc) - start.astimezone(utc) == dt.timedelta(hours=23)
    r = install(monkeypatch)
    r.add("POST", "/api/calendar-events", ok({"id": "e1"}))
    client.events.create("Holiday", "2026-10-04T00:00:00+10:00", all_day=True,
                         tz="Australia/Sydney")
    assert r.body()["endAt"] == "2026-10-05T00:00:00+11:00"
    client.events.create("Sync", "2026-10-04T09:00:00+11:00")
    assert r.body()["endAt"] == "2026-10-04T10:00:00+11:00"


def test_c14_a_timed_event_keeps_elapsed_time_across_dst_with_a_zoneinfo_start():
    """Python adds a timedelta to an aware datetime on the WALL clock; a
    90-minute meeting that starts at 01:30 on the DST morning must still
    last 90 minutes (it ends at 04:00 AEDT, not 03:00)."""
    syd = _sydney()
    from meshbook import times

    timed = {"startAt": "2026-09-27T01:30:00+10:00", "endAt": "2026-09-27T03:00:00+10:00"}
    start = dt.datetime(2026, 10, 4, 1, 30, tzinfo=syd)
    kept = times.kept_end(timed, start)
    utc = dt.timezone.utc
    assert kept.end.astimezone(utc) - start.astimezone(utc) == dt.timedelta(minutes=90)
    assert kept.end.isoformat() == "2026-10-04T04:00:00+11:00"
    hour = times.default_end(dt.datetime(2026, 10, 4, 1, 30, tzinfo=syd))
    assert hour.isoformat() == "2026-10-04T03:30:00+11:00"


def test_c14_all_day_bounds_back_across_dst_end():
    _sydney()
    from meshbook import times

    start, end = times.all_day_bounds("2027-04-04", 2, tz="Australia/Sydney")
    assert start.isoformat() == "2027-04-04T00:00:00+11:00"
    assert end.isoformat() == "2027-04-06T00:00:00+10:00"


def test_c14_kept_end_rules():
    syd = _sydney()
    from meshbook import times

    timed = {"startAt": "2026-10-03T09:00:00+10:00", "endAt": "2026-10-03T10:30:00+10:00"}
    kept = times.kept_end(timed, dt.datetime(2026, 10, 5, 9, 0, tzinfo=syd))
    assert kept.kind == "duration" and kept.duration == dt.timedelta(minutes=90)
    two_days = {"isAllDay": True, "startAt": "2026-10-02T14:00:00+00:00",
                "endAt": "2026-10-04T13:00:00+00:00"}  # 3 Oct to 5 Oct in Sydney
    kept = times.kept_end(two_days, dt.datetime(2026, 10, 4, tzinfo=syd), tz="Australia/Sydney")
    assert kept.kind == "days" and kept.days == 2
    assert kept.end.isoformat() == "2026-10-06T00:00:00+11:00"
    point = {"startAt": "2026-10-03T09:00:00+10:00", "endAt": "2026-10-03T09:00:00+10:00",
             "eventType": "Deadline"}
    assert times.kept_end(point, "2026-10-09T09:00:00+11:00").kind == "point"


def test_c14_update_keep_duration_moves_the_end(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", "/api/calendar-events/e1", ok({
        "id": "e1", "startAt": "2026-12-01T09:00:00+11:00", "endAt": "2026-12-01T10:30:00+11:00"}))
    r.add("PATCH", "/api/calendar-events/e1", ok({"id": "e1"}))
    client.events.update("e1", start="2026-12-02T14:00:00+11:00", keep_duration=True)
    assert r.body() == {"startAt": "2026-12-02T14:00:00+11:00",
                        "endAt": "2026-12-02T15:30:00+11:00"}


# ─── C-15: a tag failure keeps the created id ──────────────────────────


def test_c15_a_failed_tag_keeps_the_created_task(client, monkeypatch):
    r = install(monkeypatch)
    r.add("POST", "/api/tasks", ok({"id": T1, "title": "x"}))
    r.add("POST", f"/api/entities/task/{T1}/tags",
          ok({"attached": True, "tagId": "g1"}),
          Err(422, {"ok": False, "error": {"code": "validation_error", "message": "bad tag"}}))
    r.add("GET", f"/api/entities/task/{T1}/tags", ok([{"id": "g1", "name": "a"}]))
    with pytest.raises(MeshbookError) as ei:
        client.tasks.create(P1, "x", tags=["a", "b"])
    e = ei.value
    assert e.code == "partial_write" and e.hint == "repair_partial_write"
    assert e.details["result"]["id"] == T1 and T1 in e.message
    assert [x["tag"] for x in e.details["tagErrors"]] == ["b"]
    assert e.details["result"]["tags"] == [{"id": "g1", "name": "a"}]
    assert len(r.calls("POST", "/api/tasks")) == 1


def test_c15_contacts_too(client, monkeypatch):
    r = install(monkeypatch)
    r.add("POST", "/api/contacts", ok({"id": C1}))
    r.add("POST", f"/api/entities/contact/{C1}/tags", Err(503, {"ok": False, "error": {
        "code": "service_unavailable", "message": "later"}}))
    r.add("GET", f"/api/entities/contact/{C1}/tags", ok([]))
    with pytest.raises(MeshbookError) as ei:
        client.contacts.create("Ada", tags=["vip"])
    assert ei.value.code == "partial_write" and ei.value.details["result"]["id"] == C1


# ─── C-16: "who do we know at Acme?" ───────────────────────────────────


def test_c16_contacts_by_company(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", "/api/companies", ok_list([{"id": P1, "name": "Acme"}, {"id": T1, "name": "Acme 2"}]))
    r.add("GET", "/api/contacts", ok_list([{"id": C1}]))
    rows = client.contacts.list(company="acme")
    assert r.query()["companyId"] == P1 and [c["id"] for c in rows] == [C1]
    client.contacts.list(company_id=T1)
    assert r.query()["companyId"] == T1
    with pytest.raises(MeshbookError):
        client.contacts.list(company="x", company_id=T1)


# ─── C-18: the running code's version ──────────────────────────────────


def test_c18_a_checkout_beats_stale_install_metadata(tmp_path, monkeypatch):
    import importlib.metadata as md

    from meshbook import running_version

    pkg = tmp_path / "meshbook_x"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "meshbook-x"\nversion = "9.9.9"\n', encoding="utf-8")
    monkeypatch.setattr(md, "version", lambda name: "0.0.1")  # stale metadata
    assert running_version("meshbook-x", pkg / "__init__.py") == ("9.9.9", "checkout")
    assert running_version("meshbook-other", pkg / "__init__.py") == ("0.0.1", "metadata")


def test_c18_this_checkout_reports_its_own_pyproject():
    import re
    from pathlib import Path

    text = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    shipped = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1)
    assert meshbook.VERSION == shipped and meshbook.VERSION_SOURCE == "checkout"
    assert "mesh_mismatch" in meshbook.FEATURES


# ─── C-21 / C-39: designed diagnostics, never a token ──────────────────


def test_c39_the_meshbook_logger_has_a_null_handler():
    handlers = logging.getLogger("meshbook").handlers
    assert any(isinstance(h, logging.NullHandler) for h in handlers)


def test_c21_one_debug_line_per_request_and_one_info_per_retry(client, monkeypatch, caplog):
    r = install(monkeypatch)
    r.add("GET", "/api/tasks", Err(503, {}, {"Retry-After": "0"}), ok_list([]))
    with caplog.at_level(logging.DEBUG, logger="meshbook"):
        client.tasks.list(status="Done", search="private words")
    text = caplog.text
    assert "GET /api/tasks" in text and f"mesh={MESH}" in text and "lane=bearer" in text
    assert "-> 503" in text and "-> 200" in text and "retrying in" in text
    assert "query=limit,search,status" in text
    assert TOKEN not in text and "private words" not in text, "no token, no query value"


# ─── C-22: the bearer never leaves the base origin ─────────────────────


@pytest.mark.raw_request
@pytest.mark.parametrize("path", ["@evil.example/x", "evil.example/x", ".evil.example/x"])
def test_c22_a_path_without_a_leading_slash_is_refused(client, monkeypatch, path):
    r = install(monkeypatch)
    with pytest.raises(MeshbookError) as ei:
        client.request("GET", path)
    assert ei.value.code == "bad_argument"
    with pytest.raises(MeshbookError):
        client.download_raw(path)
    assert r.requests == [], "nothing may be sent, and above all no Authorization header"


@pytest.mark.raw_request
def test_c22_a_well_formed_path_still_works(client, monkeypatch):
    r = install(monkeypatch)
    r.add("GET", "/api/custom", ok({"x": 1}))
    assert client.request("GET", "/api/custom")["data"] == {"x": 1}
    assert r.last.get_full_url() == "https://meshbook.org/api/custom"


# ─── C-38: offset on a route the server does not page ──────────────────


def test_c38_offset_is_applied_on_client_paged_routes(client, monkeypatch):
    rows = [{"id": f"t{i}", "name": f"tag{i}"} for i in range(30)]
    r = install(monkeypatch)
    r.add("GET", "/api/tags", ok(rows))
    page = client.tags.list(limit=50, offset=10)
    assert [t["id"] for t in page] == [f"t{i}" for i in range(10, 30)]
    assert page.total == 30 and page.offset == 10 and page.has_more is False


# ─── C-04 support: every place a seat's config can live ────────────────


def test_c04_candidate_dirs_lists_other_seats_configs(tmp_path, monkeypatch):
    monkeypatch.setenv("MESHBOOK_CONFIG_DIR", str(tmp_path / "seat-b"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    dirs = [str(p) for p in cfgmod.candidate_dirs()]
    assert dirs[0] == str(tmp_path / "seat-b")
    assert any(d.endswith(".meshbook") for d in dirs)
    assert str(tmp_path / "xdg" / "meshbook") in dirs


# ─── C-17 support: which local codes mean "nothing was sent" ───────────


def test_c17_nothing_sent_codes_are_local_and_exclude_unknown_outcomes():
    from meshbook.errors import LOCAL_CODES, NOTHING_SENT_CODES

    assert NOTHING_SENT_CODES <= set(LOCAL_CODES)
    for code in ("network_error", "partial_write", "bad_response", "config_unreadable"):
        assert code not in NOTHING_SENT_CODES
    assert {"mesh_mismatch", "bad_argument", "mesh_not_found"} <= NOTHING_SENT_CODES
