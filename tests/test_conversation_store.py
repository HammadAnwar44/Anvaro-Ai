
"""
STEP 32 - CONVERSATION STORAGE TESTS

Tests use a temporary SQLite database.
No real customer data or OpenAI requests.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import database
from app import conversation_store as store


@pytest.fixture
def db(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "sessions_test.db",
    )

    store.initialize_conversation_store()

    return tmp_path / "sessions_test.db"


def example_history():
    return [
        {
            "role": "user",
            "content": "Hello",
        },
        {
            "role": "assistant",
            "content": "How can I help?",
        },
    ]


# ------------------------------------------
# TEST 1 - CREATE AND READ
# ------------------------------------------

def test_create_and_read(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    result = store.read_session(
        "AGENCY001", token
    )

    assert len(token) == 32
    assert result["version"] == 1
    assert len(result["history"]) == 2


# ------------------------------------------
# TEST 2 - TOKEN IS HASHED
# ------------------------------------------

def test_token_hashing(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    conn = store.get_connection()

    try:
        row = conn.execute(
            """
            SELECT session_hash
            FROM agency_chat_sessions
            """
        ).fetchone()
    finally:
        conn.close()

    assert row["session_hash"] != token

    assert row["session_hash"] == (
        store.token_hash(token)
    )


# ------------------------------------------
# TEST 3 - AGENCY ISOLATION
# ------------------------------------------

def test_agency_isolation(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    with pytest.raises(store.SessionNotFound):
        store.read_session("AGENCY002", token)

    assert store.delete_session(
        "AGENCY002", token
    ) is False

    assert store.count_sessions("AGENCY001") == 1


# ------------------------------------------
# TEST 4 - VERSION CONFLICT
# ------------------------------------------

def test_version_conflict(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    first = store.read_session(
        "AGENCY001", token
    )

    updated_history = (
        first["history"]
        + [{"role": "user", "content": "Next"}]
    )

    result = store.update_session(
        "AGENCY001",
        token,
        updated_history,
        expected_version=1,
    )

    assert result["version"] == 2

    with pytest.raises(store.SessionConflict):
        store.update_session(
            "AGENCY001",
            token,
            updated_history,
            expected_version=1,
        )


# ------------------------------------------
# TEST 5 - DELETE CONVERSATION
# ------------------------------------------

def test_delete_session(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    assert store.delete_session(
        "AGENCY001", token
    ) is True

    with pytest.raises(store.SessionNotFound):
        store.read_session("AGENCY001", token)


# ------------------------------------------
# TEST 6 - EXPIRATION CLEANUP
# ------------------------------------------

def test_expiration_cleanup(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    conn = store.get_connection()

    try:
        with conn:
            conn.execute(
                """
                UPDATE agency_chat_sessions
                SET expires_at = 1
                WHERE session_hash = ?
                """,
                (store.token_hash(token),),
            )
    finally:
        conn.close()

    assert store.cleanup_expired() == 1
    assert store.count_sessions("AGENCY001") == 0


# ------------------------------------------
# TEST 7 - CONCURRENT VERSION UPDATES
# ------------------------------------------

def test_concurrent_updates(db):

    token = store.create_session(
        "AGENCY001",
        example_history(),
    )

    barrier = Barrier(2)

    def update_worker(number):

        # Both workers intentionally use
        # the same old version.
        history = example_history() + [
            {
                "role": "user",
                "content": f"Update {number}",
            }
        ]

        barrier.wait(timeout=5)

        try:
            store.update_session(
                "AGENCY001",
                token,
                history,
                expected_version=1,
            )

            return "updated"

        except store.SessionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:

        results = list(
            executor.map(
                update_worker,
                [1, 2],
            )
        )

    # One update succeeds, one is rejected.
    assert sorted(results) == [
        "conflict",
        "updated",
    ]

    saved = store.read_session(
        "AGENCY001", token
    )

    assert saved["version"] == 2
