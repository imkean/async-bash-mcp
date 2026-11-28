"""Every test starts from empty process tables.

Since 0.3.0 the default scope is global, so all callers share one table and a
process left behind by an earlier test would be visible to the next one. The
teardown signals anything still running before forgetting it, so the suite does
not leak child processes either.
"""

import pytest

import async_bash_mcp as abm


def _drain() -> None:
    with abm.client_lock:
        keys = list(abm.client_managers)
    for key in keys:
        abm.cleanup_client_manager(key)  # SIGTERM, then forget
    with abm.client_lock:
        abm.client_managers.clear()


@pytest.fixture(autouse=True)
def clean_process_tables():
    _drain()
    yield
    _drain()
