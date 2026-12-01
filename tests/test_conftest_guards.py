"""The suite's own guards (tests/conftest.py) can fail (critique C-09).

A guard that cannot go red proves nothing, so each one is shown red here on
a request the server would silently mishandle.
"""
from __future__ import annotations

from tests.conftest import _registered, _undeclared_body, _undeclared_query

BASE = "https://meshbook.org"
CH = "c0c0c0c0-0000-0000-0000-000000000001"


def test_the_query_guard_catches_a_parameter_the_route_ignores():
    assert _undeclared_query("GET", f"{BASE}/api/saved-views?entityType=leads") == ["entityType"]
    assert _undeclared_query("GET", f"{BASE}/api/saved-views?module=leads") == []
    # client-paged routes may carry limit/offset (the SDK pages them itself)
    assert _undeclared_query("GET", f"{BASE}/api/tags?limit=5&offset=2") == []


def test_the_body_guard_catches_a_key_the_model_drops():
    url = f"{BASE}/api/channels/{CH}/messages"
    assert _undeclared_body("POST", url, {"bodyMd": "hi", "parentMessageId": None}) == []
    assert _undeclared_body("POST", url, {"bodyMd": "hi", "replyTo": "m1"}) == ["replyTo"]
    # snake_case twins declared through AliasChoices count as declared
    att = f"{BASE}/api/chat-messages/m1/attachments/json"
    assert _undeclared_body("POST", att, {"filename": "a", "mimeType": "x", "base64Bytes": "y"}) == []
    assert _undeclared_body("POST", att, {"filename": "a", "contentB64": "y"}) == ["contentB64"]
    # a raw-dict PATCH cannot be checked from the spec: never a false alarm
    assert _undeclared_body("PATCH", f"{BASE}/api/tasks/t1", {"anything": 1}) == []


def test_the_registry_guard_catches_an_unregistered_route():
    assert _registered("GET", f"{BASE}/api/tasks")
    assert not _registered("GET", f"{BASE}/api/taskz")
