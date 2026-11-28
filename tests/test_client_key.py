"""Process-table scoping (``_client_key``) and empty-manager pruning.

Since 0.3.0 the default scope is global: one table for the whole server. That is
not just a preference -- a client whose first tool call *opens* the MCP session
sends no ``mcp-session-id`` header on that request and one on every later
request (opencode v2.4.2), so a header-based key put ``spawn`` and ``poll`` in
different tables. Pids also have to stay reachable after a reconnect and from a
subagent session.

``ASYNC_BASH_SCOPE=session`` keeps the isolation feature for shared servers.
"""

import types

import pytest

import async_bash_mcp as abm


class FakeRequest:
    def __init__(self, headers=None, query_params=None):
        self.headers = headers or {}
        self.query_params = query_params or {}


def make_ctx(*, headers=None, query=None, client_id=None, with_request=True):
    ctx = types.SimpleNamespace()
    request = None
    if with_request and (headers or query):
        request = FakeRequest(headers, query)
    ctx.request_context = types.SimpleNamespace(meta=None, request=request)
    if client_id is not None:
        ctx.client_id = client_id
    return ctx


@pytest.fixture
def session_scope(monkeypatch):
    monkeypatch.setattr(abm, "SCOPE", "session")


def test_global_is_the_default(monkeypatch):
    monkeypatch.setattr(abm, "SCOPE", "global")

    assert abm._client_key(make_ctx()) == "global"


def test_opening_request_without_a_header_shares_the_table():
    """The opencode v2.4.2 pattern: the first tool call opens the session, so it
    carries no session header, while the follow-up ``poll`` does. Both must land
    in the same table or every pid reads as not found."""
    opening_request = make_ctx()
    follow_up_request = make_ctx(headers={"mcp-session-id": "abc"})

    assert abm._client_key(opening_request) == "global"
    assert abm._client_key(follow_up_request) == "global"


def test_unknown_scope_falls_back_to_global(monkeypatch):
    monkeypatch.setattr(abm, "SCOPE", "typo")

    assert abm._client_key(make_ctx(headers={"mcp-session-id": "abc"})) == "global"


def test_session_scope_keys_on_the_header(session_scope):
    first = make_ctx(headers={"mcp-session-id": "abc"})
    second = make_ctx(headers={"mcp-session-id": "abc"})
    other = make_ctx(headers={"mcp-session-id": "def"})

    assert abm._client_key(first) == abm._client_key(second) == "http:abc"
    assert abm._client_key(first) != abm._client_key(other)


def test_session_scope_sse_query(session_scope):
    assert abm._client_key(make_ctx(query={"session_id": "s1"})) == "sse:s1"


def test_session_scope_stdio_constant(session_scope):
    assert abm._client_key(make_ctx()) == "stdio"


def test_session_scope_injected_client_id(session_scope):
    assert abm._client_key(make_ctx(client_id="legacy")) == "legacy"


def test_not_found_message_follows_the_scope(monkeypatch):
    monkeypatch.setattr(abm, "SCOPE", "global")
    assert "restart" in abm._not_found_message(7)

    monkeypatch.setattr(abm, "SCOPE", "session")
    assert "this MCP session" in abm._not_found_message(7)


def test_empty_manager_is_pruned():
    pm = abm.get_client_process_manager("prune-me")
    assert abm.client_managers["prune-me"] is pm

    abm._drop_client_manager_if_empty("prune-me", pm)

    assert "prune-me" not in abm.client_managers


def test_manager_with_processes_is_kept():
    pm = abm.get_client_process_manager("busy")
    pm._processes[1] = object()
    try:
        abm._drop_client_manager_if_empty("busy", pm)

        assert abm.client_managers["busy"] is pm
    finally:
        pm._processes.clear()
        abm.client_managers.pop("busy", None)


def test_manager_with_spawn_in_flight_is_kept():
    """The reaper must not drop a manager between spawn and registration."""
    pm = abm.get_client_process_manager("spawning")
    pm._pending = 1
    try:
        assert not pm.is_empty()

        abm._drop_client_manager_if_empty("spawning", pm)

        assert abm.client_managers["spawning"] is pm
    finally:
        pm._pending = 0
        abm.client_managers.pop("spawning", None)
