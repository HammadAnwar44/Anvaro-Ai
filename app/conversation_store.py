
"""
STEP 32 - PERSISTENT CONVERSATION STORAGE

SQLite-backed sessions with:
- Authenticated agency separation
- Hashed session tokens
- 30-minute idle expiration
- Optimistic concurrency control
- Conversation deletion
- Bounded conversation history

For local development with fictional data only.
"""

import hashlib
import json
import secrets
import sqlite3
import time

from app import database


SESSION_TTL = 30 * 60
MAX_HISTORY_MESSAGES = 12


class SessionNotFound(Exception):
    pass


class SessionConflict(Exception):
    pass


def now_seconds():
    return int(time.time())


def token_hash(token):
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def get_connection():
    conn = database.get_connection()
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


# ------------------------------------------
# 1. CREATE CONVERSATION TABLE
# ------------------------------------------

def initialize_conversation_store():

    conn = get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_chat_sessions (
                    session_hash TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    history_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_chat_sessions_expiry
                ON agency_chat_sessions(expires_at)
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_chat_sessions_agency
                ON agency_chat_sessions(agency_id)
            """)

    finally:
        conn.close()


# ------------------------------------------
# 2. REMOVE EXPIRED SESSIONS
# ------------------------------------------

def cleanup_expired():

    conn = get_connection()

    try:
        with conn:
            cursor = conn.execute(
                """
                DELETE FROM agency_chat_sessions
                WHERE expires_at <= ?
                """,
                (now_seconds(),),
            )

            return cursor.rowcount

    finally:
        conn.close()


# ------------------------------------------
# 3. CREATE A NEW CONVERSATION
# ------------------------------------------

def create_session(agency_id, history):

    if not agency_id:
        raise ValueError("Agency ID required.")

    if not isinstance(history, list):
        raise ValueError("Invalid history.")

    # This secret token is returned to the caller.
    # The database stores only its SHA-256 hash.
    token = secrets.token_hex(16)

    current = now_seconds()

    conn = get_connection()

    try:
        with conn:
            conn.execute(
                """
                INSERT INTO agency_chat_sessions (
                    session_hash,
                    agency_id,
                    history_json,
                    version,
                    created_at,
                    updated_at,
                    expires_at
                )
                VALUES (?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    token_hash(token),
                    agency_id,
                    json.dumps(
                        history[-MAX_HISTORY_MESSAGES:]
                    ),
                    current,
                    current,
                    current + SESSION_TTL,
                ),
            )

        return token

    finally:
        conn.close()


# ------------------------------------------
# 4. READ AN AUTHENTICATED CONVERSATION
# ------------------------------------------

def read_session(agency_id, token):

    conn = get_connection()

    try:
        row = conn.execute(
            """
            SELECT
                history_json,
                version,
                expires_at
            FROM agency_chat_sessions
            WHERE session_hash = ?
              AND agency_id = ?
              AND expires_at > ?
            """,
            (
                token_hash(token),
                agency_id,
                now_seconds(),
            ),
        ).fetchone()

        if row is None:
            raise SessionNotFound(
                "Conversation not found or expired."
            )

        return {
            "history": json.loads(
                row["history_json"]
            ),
            "version": row["version"],
            "expires_at": row["expires_at"],
        }

    finally:
        conn.close()


# ------------------------------------------
# 5. UPDATE SESSION SAFELY
# ------------------------------------------

def update_session(
    agency_id,
    token,
    history,
    expected_version,
):
    """
    Optimistic concurrency control.

    Two requests may read version 1.

    Only the first request can change
    version 1 to version 2.

    The second request receives a conflict
    instead of overwriting the first.
    """

    current = now_seconds()

    conn = get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute(
            """
            UPDATE agency_chat_sessions
            SET history_json = ?,
                version = version + 1,
                updated_at = ?,
                expires_at = ?
            WHERE session_hash = ?
              AND agency_id = ?
              AND version = ?
              AND expires_at > ?
            """,
            (
                json.dumps(
                    history[-MAX_HISTORY_MESSAGES:]
                ),
                current,
                current + SESSION_TTL,
                token_hash(token),
                agency_id,
                expected_version,
                current,
            ),
        )

        if cursor.rowcount != 1:
            conn.rollback()
            raise SessionConflict(
                "Conversation was changed, deleted "
                "or expired. Reload before retrying."
            )

        conn.commit()

        return {
            "status": "updated",
            "version": expected_version + 1,
        }

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()


# ------------------------------------------
# 6. DELETE ONE CONVERSATION
# ------------------------------------------

def delete_session(agency_id, token):

    conn = get_connection()

    try:
        with conn:
            cursor = conn.execute(
                """
                DELETE FROM agency_chat_sessions
                WHERE session_hash = ?
                  AND agency_id = ?
                  AND expires_at > ?
                """,
                (
                    token_hash(token),
                    agency_id,
                    now_seconds(),
                ),
            )

        return cursor.rowcount == 1

    finally:
        conn.close()


# ------------------------------------------
# 7. COUNT AGENCY SESSIONS FOR TESTING
# ------------------------------------------

def count_sessions(agency_id):

    conn = get_connection()

    try:
        return conn.execute(
            """
            SELECT COUNT(*)
            FROM agency_chat_sessions
            WHERE agency_id = ?
              AND expires_at > ?
            """,
            (
                agency_id,
                now_seconds(),
            ),
        ).fetchone()[0]

    finally:
        conn.close()


# ------------------------------------------
# 8. RUN MODULE DIRECTLY
# ------------------------------------------

def main():

    initialize_conversation_store()

    print("Conversation database initialised.")

    removed = cleanup_expired()

    print("Expired sessions removed:", removed)


if __name__ == "__main__":
    main()
