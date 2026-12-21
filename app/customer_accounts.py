
"""
AI ESTATE AGENT
STEP 36 - CUSTOMER ACCOUNT MANAGEMENT

Features:
- Agency-scoped customer registration
- Email normalisation
- Secure salted password hashing with scrypt
- Customer login
- Optional email verification enforcement
- Customer token rotation
- Generic authentication errors
- SQLite transaction handling

Works with:
- Step 33: customer_sessions.py
- Step 34: customer_auth_api.py
- Step 35: account_recovery.py
- Step 36: login_protection.py
"""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import uuid

from app import customer_sessions as customers
from app import conversation_store as store


# ==========================================
# 1. CONFIGURATION
# ==========================================

EMAIL_PATTERN = re.compile(
    r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
)

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


# ==========================================
# 2. CUSTOM EXCEPTIONS
# ==========================================

class AccountExists(Exception):
    pass


class InvalidCredentials(Exception):
    pass


class InvalidRegistration(Exception):
    pass


# ==========================================
# 3. INITIALISE CUSTOMER DATABASE
# ==========================================

def initialize_customer_accounts():

    customers.initialize_customer_sessions()

    conn = store.get_connection()

    try:

        with conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                customer_password_accounts (
                    customer_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    email_normalized TEXT NOT NULL,
                    password_salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL,

                    UNIQUE (
                        agency_id,
                        email_normalized
                    )
                )
            """)

    finally:
        conn.close()


# ==========================================
# 4. NORMALISE EMAIL
# ==========================================

def normalize_email(email):

    if not isinstance(email, str):
        raise InvalidRegistration(
            "Invalid email address."
        )

    normalized = email.strip().lower()

    if (
        len(normalized) > 254
        or not EMAIL_PATTERN.fullmatch(normalized)
    ):
        raise InvalidRegistration(
            "Invalid email address."
        )

    return normalized


# ==========================================
# 5. VALIDATE PASSWORD
# ==========================================

def validate_password(password):

    if not isinstance(password, str):
        raise InvalidRegistration(
            "Invalid password."
        )

    if not (
        MIN_PASSWORD_LENGTH
        <= len(password)
        <= MAX_PASSWORD_LENGTH
    ):
        raise InvalidRegistration(
            "Password must be 12-128 characters."
        )

    return password


# ==========================================
# 6. HASH PASSWORD
# ==========================================

def derive_password_hash(password, salt):

    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )


# ==========================================
# 7. REGISTER CUSTOMER
# ==========================================

def register_customer(
    agency_id,
    email,
    password,
):

    if not agency_id:
        raise InvalidRegistration(
            "Agency required."
        )

    email = normalize_email(email)

    password = validate_password(password)

    initialize_customer_accounts()

    customer_id = (
        "CUST-" + uuid.uuid4().hex[:16]
    )

    salt = secrets.token_bytes(16)

    password_hash = derive_password_hash(
        password,
        salt,
    )

    # Inaccessible placeholder token.
    # A usable token is issued on login.

    placeholder_token = secrets.token_urlsafe(32)

    current = store.now_seconds()

    conn = store.get_connection()

    try:

        with conn:

            # Create customer identity.

            conn.execute("""
                INSERT INTO agency_demo_customers (
                    customer_id,
                    agency_id,
                    token_hash,
                    created_at
                )
                VALUES (?, ?, ?, ?)
            """, (
                customer_id,
                agency_id,
                customers.hash_customer_token(
                    placeholder_token
                ),
                current,
            ))

            # Create password account.

            conn.execute("""
                INSERT INTO customer_password_accounts (
                    customer_id,
                    agency_id,
                    email_normalized,
                    password_salt,
                    password_hash,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                customer_id,
                agency_id,
                email,
                salt.hex(),
                password_hash.hex(),
                current,
            ))

    except sqlite3.IntegrityError as error:

        raise AccountExists(
            "Registration could not be completed."
        ) from error

    finally:
        conn.close()

    return {
        "status": "registered",
        "customer_id": customer_id,
    }


# ==========================================
# 8. CHECK EMAIL VERIFICATION
# ==========================================

def is_email_verified(conn, customer_id):
    """
    Read verification status from Step 35.

    An unverified or missing record returns
    False. The Step 35 table must be
    initialised before enabling enforcement.
    """

    row = conn.execute("""
        SELECT 1
        FROM customer_email_verifications
        WHERE customer_id = ?
        LIMIT 1
    """, (
        customer_id,
    )).fetchone()

    return row is not None


# ==========================================
# 9. CUSTOMER LOGIN
# ==========================================

def login_customer(
    agency_id,
    email,
    password,
):

    # --------------------------------------
    # NORMALISE CUSTOMER EMAIL
    # --------------------------------------

    try:
        email = normalize_email(email)

    except InvalidRegistration as error:
        raise InvalidCredentials(
            "Invalid email or password."
        ) from error

    if not isinstance(password, str):
        raise InvalidCredentials(
            "Invalid email or password."
        )

    initialize_customer_accounts()

    conn = store.get_connection()

    try:

        conn.execute("BEGIN IMMEDIATE")

        # ----------------------------------
        # RETRIEVE CUSTOMER ACCOUNT
        # ----------------------------------

        row = conn.execute("""
            SELECT
                p.customer_id,
                p.password_salt,
                p.password_hash

            FROM customer_password_accounts p

            JOIN agency_demo_customers c
              ON c.customer_id = p.customer_id
             AND c.agency_id = p.agency_id

            WHERE p.agency_id = ?
              AND p.email_normalized = ?
              AND c.revoked_at IS NULL

            LIMIT 1
        """, (
            agency_id,
            email,
        )).fetchone()

        if row is None:
            raise InvalidCredentials(
                "Invalid email or password."
            )

        # ----------------------------------
        # VERIFY PASSWORD
        # ----------------------------------

        salt = bytes.fromhex(
            row["password_salt"]
        )

        expected_hash = bytes.fromhex(
            row["password_hash"]
        )

        calculated_hash = derive_password_hash(
            password,
            salt,
        )

        if not hmac.compare_digest(
            calculated_hash,
            expected_hash,
        ):
            raise InvalidCredentials(
                "Invalid email or password."
            )

        # ==================================
        # STEP 36 - EMAIL VERIFICATION GATE
        # ==================================

        require_verified_email = (
            os.getenv(
                "REQUIRE_VERIFIED_EMAIL",
                "0",
            ).strip() == "1"
        )

        if require_verified_email:

            verified = is_email_verified(
                conn,
                row["customer_id"],
            )

            if not verified:
                raise InvalidCredentials(
                    "Invalid email or password."
                )

        # ==================================
        # ISSUE NEW CUSTOMER TOKEN
        # ==================================

        customer_token = (
            secrets.token_urlsafe(32)
        )

        token_hash = (
            customers.hash_customer_token(
                customer_token
            )
        )

        updated = conn.execute("""
            UPDATE agency_demo_customers
            SET token_hash = ?

            WHERE agency_id = ?
              AND customer_id = ?
              AND revoked_at IS NULL
        """, (
            token_hash,
            agency_id,
            row["customer_id"],
        ))

        if updated.rowcount != 1:
            raise InvalidCredentials(
                "Invalid email or password."
            )

        conn.commit()

        return {
            "status": "authenticated",
            "customer_id": row["customer_id"],
            "customer_token": customer_token,
        }

    except Exception:

        if conn.in_transaction:
            conn.rollback()

        raise

    finally:
        conn.close()


# ==========================================
# 10. RUN DIRECTLY
# ==========================================

if __name__ == "__main__":

    initialize_customer_accounts()

    print(
        "Customer account tables initialised."
    )
