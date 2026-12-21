
"""
STEP 33 - CUSTOMER IDENTITY AND SESSION OWNERSHIP

Local fictional-data prototype.

Customer tokens are random secrets.
Only their SHA-256 hashes are stored.

Agency + customer ownership is checked on
each conversation operation.
"""

import hashlib
import json
import secrets
import sqlite3
import uuid

from app import conversation_store as store


def hash_customer_token(token):
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def initialize_customer_sessions():
    store.initialize_conversation_store()

    conn = store.get_connection()
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_demo_customers (
                    customer_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL,
                    created_at INTEGER NOT NULL,
                    revoked_at INTEGER
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_chat_session_owners (
                    session_hash TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_chat_owner_customer
                ON agency_chat_session_owners(
                    agency_id, customer_id
                )
            """)
    finally:
        conn.close()


def create_demo_customer(agency_id):
    if not agency_id:
        raise ValueError("Agency ID required.")

    customer_id = "CUST-" + uuid.uuid4().hex[:16]
    token = secrets.token_urlsafe(32)
    current = store.now_seconds()

    conn = store.get_connection()
    try:
        with conn:
            conn.execute("""
                INSERT INTO agency_demo_customers (
                    customer_id, agency_id,
                    token_hash, created_at
                )
                VALUES (?, ?, ?, ?)
            """, (
                customer_id, agency_id,
                hash_customer_token(token), current
            ))
    finally:
        conn.close()

    return {
        "customer_id": customer_id,
        "customer_token": token,
    }


def authenticate_customer(agency_id, token):
    if not token or len(token) > 256:
        return None

    conn = store.get_connection()
    try:
        row = conn.execute("""
            SELECT customer_id
            FROM agency_demo_customers
            WHERE agency_id = ?
              AND token_hash = ?
              AND revoked_at IS NULL
        """, (
            agency_id,
            hash_customer_token(token)
        )).fetchone()

        return row["customer_id"] if row else None
    finally:
        conn.close()


def revoke_customer(agency_id, customer_id):
    conn = store.get_connection()
    try:
        with conn:
            result = conn.execute("""
                UPDATE agency_demo_customers
                SET revoked_at = ?
                WHERE agency_id = ?
                  AND customer_id = ?
                  AND revoked_at IS NULL
            """, (
                store.now_seconds(),
                agency_id, customer_id
            ))
            return result.rowcount == 1
    finally:
        conn.close()


def create_owned_session(
    agency_id, customer_id, history
):
    """
    Insert the conversation and owner
    together in one SQLite transaction.
    """
    token = secrets.token_hex(16)
    session_hash = store.token_hash(token)
    current = store.now_seconds()

    conn = store.get_connection()
    try:
        with conn:
            conn.execute("""
                INSERT INTO agency_chat_sessions (
                    session_hash, agency_id,
                    history_json, version,
                    created_at, updated_at, expires_at
                )
                VALUES (?, ?, ?, 1, ?, ?, ?)
            """, (
                session_hash,
                agency_id,
                json.dumps(
                    history[-store.MAX_HISTORY_MESSAGES:]
                ),
                current, current,
                current + store.SESSION_TTL
            ))

            conn.execute("""
                INSERT INTO agency_chat_session_owners (
                    session_hash, agency_id, customer_id
                )
                VALUES (?, ?, ?)
            """, (
                session_hash, agency_id, customer_id
            ))
    finally:
        conn.close()

    return token


def read_owned_session(
    agency_id, customer_id, token
):
    conn = store.get_connection()
    try:
        row = conn.execute("""
            SELECT s.history_json, s.version
            FROM agency_chat_sessions s
            JOIN agency_chat_session_owners o
              ON o.session_hash = s.session_hash
             AND o.agency_id = s.agency_id
            WHERE s.session_hash = ?
              AND s.agency_id = ?
              AND o.customer_id = ?
              AND s.expires_at > ?
        """, (
            store.token_hash(token),
            agency_id,
            customer_id,
            store.now_seconds()
        )).fetchone()

        if row is None:
            raise store.SessionNotFound(
                "Conversation not found."
            )

        return {
            "history": json.loads(row["history_json"]),
            "version": row["version"],
        }
    finally:
        conn.close()


def update_owned_session(
    agency_id, customer_id, token,
    history, expected_version
):
    current = store.now_seconds()
    session_hash = store.token_hash(token)

    conn = store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")

        result = conn.execute("""
            UPDATE agency_chat_sessions
            SET history_json = ?,
                version = version + 1,
                updated_at = ?,
                expires_at = ?
            WHERE session_hash = ?
              AND agency_id = ?
              AND version = ?
              AND expires_at > ?
              AND EXISTS (
                  SELECT 1
                  FROM agency_chat_session_owners o
                  WHERE o.session_hash = ?
                    AND o.agency_id = ?
                    AND o.customer_id = ?
              )
        """, (
            json.dumps(
                history[-store.MAX_HISTORY_MESSAGES:]
            ),
            current,
            current + store.SESSION_TTL,
            session_hash,
            agency_id,
            expected_version,
            current,
            session_hash,
            agency_id,
            customer_id,
        ))

        if result.rowcount != 1:
            raise store.SessionConflict(
                "Session changed or access denied."
            )

        conn.commit()
        return {"version": expected_version + 1}

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def delete_owned_session(
    agency_id, customer_id, token
):
    session_hash = store.token_hash(token)
    conn = store.get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        result = conn.execute("""
            DELETE FROM agency_chat_sessions
            WHERE session_hash = ?
              AND agency_id = ?
              AND expires_at > ?
              AND EXISTS (
                  SELECT 1
                  FROM agency_chat_session_owners o
                  WHERE o.session_hash = ?
                    AND o.agency_id = ?
                    AND o.customer_id = ?
              )
        """, (
            session_hash,
            agency_id,
            store.now_seconds(),
            session_hash,
            agency_id,
            customer_id,
        ))

        if result.rowcount == 1:
            conn.execute("""
                DELETE FROM agency_chat_session_owners
                WHERE session_hash = ?
            """, (session_hash,))

        conn.commit()
        return result.rowcount == 1

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    initialize_customer_sessions()
    print("Customer session tables initialised.")
