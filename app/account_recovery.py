
"""
STEP 35 - EMAIL VERIFICATION & PASSWORD RECOVERY

Development-only mock delivery.

- No real emails sent
- One-time cryptographically random tokens
- 15-minute email verification expiry
- 10-minute password reset expiry
- Agency-scoped lookup and consumption
- Hashed tokens in SQLite
- Cooldown for repeated account requests
- Login token rotated after password reset

Use fictional accounts only.
"""

import hashlib
import os
import secrets
import sqlite3

from app import conversation_store as store
from app import customer_sessions as customers

from app.customer_accounts import (
    initialize_customer_accounts,
    normalize_email,
    validate_password,
    derive_password_hash,
    InvalidRegistration,
)


VERIFY_TTL = 15 * 60
RESET_TTL = 10 * 60
REQUEST_COOLDOWN = 60

PURPOSE_VERIFY = "verify_email"
PURPOSE_RESET = "reset_password"


class InvalidToken(Exception):
    pass


class DemoModeDisabled(Exception):
    pass


# ------------------------------------------
# 1. DATABASE INITIALISATION
# ------------------------------------------

def initialize_account_recovery():

    initialize_customer_accounts()

    conn = store.get_connection()

    try:
        with conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                customer_email_verifications (
                    customer_id TEXT PRIMARY KEY,
                    verified_at INTEGER NOT NULL
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                customer_account_tokens (
                    token_hash TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    used_at INTEGER
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_account_tokens_customer
                ON customer_account_tokens (
                    agency_id,
                    customer_id,
                    purpose,
                    created_at
                )
            """)

    finally:
        conn.close()


# ------------------------------------------
# 2. TOKEN HELPERS
# ------------------------------------------

def hash_token(token):

    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def require_demo_mode():

    if os.getenv("DEMO_AUTH_TOKENS") != "1":
        raise DemoModeDisabled(
            "Mock delivery disabled. Set "
            "DEMO_AUTH_TOKENS=1 for local testing."
        )


def find_account(conn, agency_id, email):

    return conn.execute("""
        SELECT p.customer_id
        FROM customer_password_accounts p
        JOIN agency_demo_customers c
          ON c.customer_id = p.customer_id
         AND c.agency_id = p.agency_id
        WHERE p.agency_id = ?
          AND p.email_normalized = ?
          AND c.revoked_at IS NULL
    """, (
        agency_id, email
    )).fetchone()


# ------------------------------------------
# 3. REQUEST VERIFICATION OR RESET TOKEN
# ------------------------------------------

def request_account_token(
    agency_id,
    email,
    purpose,
):
    """
    Return only a generic status.

    In local demo mode, the secret is printed
    to the server terminal for testing.
    """

    require_demo_mode()

    if purpose not in (
        PURPOSE_VERIFY,
        PURPOSE_RESET,
    ):
        raise ValueError("Invalid token purpose.")

    initialize_account_recovery()

    generic_result = {
        "status": "accepted",
        "message": (
            "If an eligible account exists, "
            "instructions have been prepared."
        ),
    }

    try:
        email = normalize_email(email)
    except InvalidRegistration:
        return generic_result

    current = store.now_seconds()

    conn = store.get_connection()
    token_to_deliver = None

    try:
        conn.execute("BEGIN IMMEDIATE")

        account = find_account(
            conn, agency_id, email
        )

        if account is not None:

            customer_id = account["customer_id"]

            if purpose == PURPOSE_VERIFY:

                verified = conn.execute("""
                    SELECT 1
                    FROM customer_email_verifications
                    WHERE customer_id = ?
                """, (customer_id,)).fetchone()

                if verified is not None:
                    conn.commit()
                    return generic_result

            recent = conn.execute("""
                SELECT 1
                FROM customer_account_tokens
                WHERE agency_id = ?
                  AND customer_id = ?
                  AND purpose = ?
                  AND created_at > ?
                  AND used_at IS NULL
                LIMIT 1
            """, (
                agency_id,
                customer_id,
                purpose,
                current - REQUEST_COOLDOWN,
            )).fetchone()

            if recent is None:

                token_to_deliver = (
                    secrets.token_urlsafe(32)
                )

                ttl = (
                    VERIFY_TTL
                    if purpose == PURPOSE_VERIFY
                    else RESET_TTL
                )

                # Invalidate earlier unused tokens
                # of the same purpose.
                conn.execute("""
                    UPDATE customer_account_tokens
                    SET used_at = ?
                    WHERE agency_id = ?
                      AND customer_id = ?
                      AND purpose = ?
                      AND used_at IS NULL
                """, (
                    current,
                    agency_id,
                    customer_id,
                    purpose,
                ))

                conn.execute("""
                    INSERT INTO customer_account_tokens (
                        token_hash,
                        agency_id,
                        customer_id,
                        purpose,
                        created_at,
                        expires_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    hash_token(token_to_deliver),
                    agency_id,
                    customer_id,
                    purpose,
                    current,
                    current + ttl,
                ))

        conn.commit()

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()

    # DEVELOPMENT ONLY:
    # Never print real recovery tokens in
    # production application logs.
    if token_to_deliver is not None:
        print(
            "\n[DEMO ACCOUNT TOKEN]",
            f"Purpose: {purpose}",
            f"Token: {token_to_deliver}",
            sep="\n",
            flush=True,
        )

    return generic_result


# ------------------------------------------
# 4. VERIFY AN EMAIL ADDRESS
# ------------------------------------------

def confirm_email_verification(
    agency_id,
    token,
):

    initialize_account_recovery()

    current = store.now_seconds()

    conn = store.get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute("""
            SELECT customer_id
            FROM customer_account_tokens
            WHERE token_hash = ?
              AND agency_id = ?
              AND purpose = ?
              AND used_at IS NULL
              AND expires_at > ?
        """, (
            hash_token(token),
            agency_id,
            PURPOSE_VERIFY,
            current,
        )).fetchone()

        if row is None:
            raise InvalidToken(
                "Invalid or expired token."
            )

        conn.execute("""
            INSERT INTO customer_email_verifications (
                customer_id,
                verified_at,
                verification_method
            )
            VALUES (?, ?, 'demo_untrusted')
            ON CONFLICT(customer_id)
            DO UPDATE SET
                verified_at = excluded.verified_at,
                verification_method = 'demo_untrusted'
        """, (
            row["customer_id"],
            current,
        ))

        conn.execute("""
            UPDATE customer_account_tokens
            SET used_at = ?
            WHERE token_hash = ?
        """, (
            current,
            hash_token(token),
        ))

        conn.commit()

        return {
            "status": "verified",
            "message": "Email verification recorded.",
        }

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()


# ------------------------------------------
# 5. RESET CUSTOMER PASSWORD
# ------------------------------------------

def confirm_password_reset(
    agency_id,
    token,
    new_password,
):

    validate_password(new_password)

    initialize_account_recovery()

    current = store.now_seconds()

    conn = store.get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute("""
            SELECT customer_id
            FROM customer_account_tokens
            WHERE token_hash = ?
              AND agency_id = ?
              AND purpose = ?
              AND used_at IS NULL
              AND expires_at > ?
        """, (
            hash_token(token),
            agency_id,
            PURPOSE_RESET,
            current,
        )).fetchone()

        if row is None:
            raise InvalidToken(
                "Invalid or expired token."
            )

        customer_id = row["customer_id"]

        salt = secrets.token_bytes(16)

        password_hash = derive_password_hash(
            new_password,
            salt,
        )

        updated = conn.execute("""
            UPDATE customer_password_accounts
            SET password_salt = ?,
                password_hash = ?
            WHERE agency_id = ?
              AND customer_id = ?
        """, (
            salt.hex(),
            password_hash.hex(),
            agency_id,
            customer_id,
        ))

        if updated.rowcount != 1:
            raise InvalidToken(
                "Invalid or expired token."
            )

        # Invalidate previously issued customer
        # login token by replacing its hash.
        rotated = conn.execute("""
            UPDATE agency_demo_customers
            SET token_hash = ?
            WHERE agency_id = ?
              AND customer_id = ?
              AND revoked_at IS NULL
        """, (
            customers.hash_customer_token(
                secrets.token_urlsafe(32)
            ),
            agency_id,
            customer_id,
        ))

        if rotated.rowcount != 1:
            raise InvalidToken(
                "Invalid or expired token."
            )

        # Invalidate all active reset tokens.
        conn.execute("""
            UPDATE customer_account_tokens
            SET used_at = ?
            WHERE agency_id = ?
              AND customer_id = ?
              AND purpose = ?
              AND used_at IS NULL
        """, (
            current,
            agency_id,
            customer_id,
            PURPOSE_RESET,
        ))

        conn.commit()

        return {
            "status": "password_reset",
            "message": (
                "Password updated. "
                "Please log in again."
            ),
        }

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()


# ------------------------------------------
# 6. INITIALISE FROM TERMINAL
# ------------------------------------------

if __name__ == "__main__":
    initialize_account_recovery()
    print("Account recovery tables initialised.")
