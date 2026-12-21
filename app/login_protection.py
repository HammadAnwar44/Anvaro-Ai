
"""
STEP 36 - LOGIN ATTEMPT PROTECTION

Local SQLite login throttling.

- Five incorrect attempts allowed
- 15-minute failure window
- 15-minute temporary restriction
- Agency-scoped email identifiers
- Successful login clears the counters

For local development. Production deployments
also require IP/network-level rate limiting.
"""

import hashlib

from app import conversation_store as store


MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
LOCK_SECONDS = 15 * 60


def email_key(email):
    normalized = str(email).strip().casefold()

    return hashlib.sha256(
        normalized.encode("utf-8")
    ).hexdigest()


def initialize_login_protection():

    conn = store.get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                customer_login_attempts (
                    agency_id TEXT NOT NULL,
                    email_hash TEXT NOT NULL,
                    failures INTEGER NOT NULL,
                    window_started INTEGER NOT NULL,
                    blocked_until INTEGER NOT NULL DEFAULT 0,

                    PRIMARY KEY (
                        agency_id,
                        email_hash
                    )
                )
            """)
    finally:
        conn.close()


def login_allowed(agency_id, email):

    initialize_login_protection()

    conn = store.get_connection()

    try:
        row = conn.execute("""
            SELECT blocked_until
            FROM customer_login_attempts
            WHERE agency_id = ?
              AND email_hash = ?
        """, (
            agency_id,
            email_key(email),
        )).fetchone()

        if row is None:
            return True

        return row["blocked_until"] <= (
            store.now_seconds()
        )

    finally:
        conn.close()


def record_login_failure(agency_id, email):

    initialize_login_protection()

    now = store.now_seconds()

    conn = store.get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute("""
            SELECT
                failures,
                window_started,
                blocked_until
            FROM customer_login_attempts
            WHERE agency_id = ?
              AND email_hash = ?
        """, (
            agency_id,
            email_key(email),
        )).fetchone()

        if row and row["blocked_until"] > now:
            conn.commit()
            return False

        if (
            row is None
            or now - row["window_started"]
            >= WINDOW_SECONDS
        ):
            failures = 1
            window_started = now
        else:
            failures = row["failures"] + 1
            window_started = row["window_started"]

        blocked_until = (
            now + LOCK_SECONDS
            if failures >= MAX_FAILURES
            else 0
        )

        conn.execute("""
            INSERT INTO customer_login_attempts (
                agency_id,
                email_hash,
                failures,
                window_started,
                blocked_until
            )
            VALUES (?, ?, ?, ?, ?)

            ON CONFLICT (
                agency_id,
                email_hash
            )
            DO UPDATE SET
                failures = excluded.failures,
                window_started = excluded.window_started,
                blocked_until = excluded.blocked_until
        """, (
            agency_id,
            email_key(email),
            failures,
            window_started,
            blocked_until,
        ))

        conn.commit()

        return blocked_until == 0

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()


def clear_login_failures(agency_id, email):

    initialize_login_protection()

    conn = store.get_connection()

    try:
        with conn:
            conn.execute("""
                DELETE FROM customer_login_attempts
                WHERE agency_id = ?
                  AND email_hash = ?
            """, (
                agency_id,
                email_key(email),
            ))
    finally:
        conn.close()


def login_status(agency_id, email):

    initialize_login_protection()

    conn = store.get_connection()

    try:
        row = conn.execute("""
            SELECT failures, blocked_until
            FROM customer_login_attempts
            WHERE agency_id = ?
              AND email_hash = ?
        """, (
            agency_id,
            email_key(email),
        )).fetchone()

        if row is None:
            return {
                "failures": 0,
                "blocked": False,
            }

        return {
            "failures": row["failures"],
            "blocked": (
                row["blocked_until"]
                > store.now_seconds()
            ),
        }

    finally:
        conn.close()


if __name__ == "__main__":
    initialize_login_protection()
    print("Login protection tables initialised.")
