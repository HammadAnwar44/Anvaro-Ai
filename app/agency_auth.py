
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3

from app.database import get_connection


# ---------------------------------------------
# 1. SECURITY CONFIGURATION
# ---------------------------------------------

KEY_PREFIX = "agk"
PBKDF2_ITERATIONS = 200_000

ENV_KEY_NAME = "AGENCY_ACCESS_KEY"


# ---------------------------------------------
# 2. CREATE CREDENTIALS TABLE
# ---------------------------------------------

def initialize_auth_tables():
    """
    Create the agency authentication table.

    Store hashed secrets, never plaintext keys.
    """

    conn = get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_credentials (
                    key_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    salt BLOB NOT NULL,
                    key_hash BLOB NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                        CHECK(revoked IN (0, 1)),
                    created_at TEXT NOT NULL
                        DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(agency_id)
                        REFERENCES agencies(agency_id)
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_credentials_agency
                ON agency_credentials(agency_id)
            """)

    finally:
        conn.close()


# ---------------------------------------------
# 3. HASH SECRET
# ---------------------------------------------

def hash_secret(secret, salt):
    """
    Derive a hash using PBKDF2-HMAC-SHA256.
    """

    return hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )


# ---------------------------------------------
# 4. GENERATE AGENCY ACCESS KEY
# ---------------------------------------------

def create_agency_key(agency_id):
    """
    Create a new key for an existing agency.

    Return the complete secret only once.
    """

    if not isinstance(agency_id, str):
        raise ValueError("Invalid agency ID.")

    agency_id = agency_id.strip()

    if not agency_id:
        raise ValueError("Agency ID is required.")

    conn = get_connection()

    try:
        agency = conn.execute(
            """
            SELECT agency_id
            FROM agencies
            WHERE agency_id = ?
            """,
            (agency_id,),
        ).fetchone()

        if agency is None:
            raise ValueError(
                "Agency not found. Import the "
                "agency's fictional listings first."
            )

        key_id = secrets.token_hex(12)
        secret = secrets.token_urlsafe(32)
        salt = secrets.token_bytes(16)

        secret_hash = hash_secret(secret, salt)

        with conn:
            conn.execute(
                """
                INSERT INTO agency_credentials (
                    key_id,
                    agency_id,
                    salt,
                    key_hash
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    key_id,
                    agency_id,
                    salt,
                    secret_hash,
                ),
            )

        return {
            "key_id": key_id,
            "agency_id": agency_id,
            "api_key": (
                f"{KEY_PREFIX}_{key_id}_{secret}"
            ),
        }

    finally:
        conn.close()


# ---------------------------------------------
# 5. AUTHENTICATE AN AGENCY
# ---------------------------------------------

def authenticate_agency(api_key):
    """
    Authenticate the supplied access key.

    The agency identity comes from SQLite,
    not from a customer-supplied agency ID.
    """

    if not isinstance(api_key, str):
        return None

    match = re.fullmatch(
        r"agk_([0-9a-f]{24})_([A-Za-z0-9_-]{20,})",
        api_key,
    )

    if match is None:
        return None

    key_id = match.group(1)
    supplied_secret = match.group(2)

    conn = get_connection()

    try:
        record = conn.execute(
            """
            SELECT agency_id, salt, key_hash, revoked
            FROM agency_credentials
            WHERE key_id = ?
            """,
            (key_id,),
        ).fetchone()

        if record is None or record["revoked"]:
            return None

        candidate_hash = hash_secret(
            supplied_secret,
            record["salt"],
        )

        if not hmac.compare_digest(
            candidate_hash,
            record["key_hash"],
        ):
            return None

        return record["agency_id"]

    finally:
        conn.close()


# ---------------------------------------------
# 6. AUTHENTICATED PROPERTY SEARCH
# ---------------------------------------------

def list_authenticated_properties(api_key):
    """
    Return only properties belonging to
    the authenticated agency.
    """

    agency_id = authenticate_agency(api_key)

    if agency_id is None:
        return {
            "status": "unauthorized",
            "properties": [],
            "message": "Invalid or revoked access key.",
        }

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT
                property_id,
                listing_type,
                area,
                postcode,
                price,
                bedrooms,
                bathrooms,
                property_type,
                furnished,
                available_from,
                description,
                features
            FROM agency_properties
            WHERE agency_id = ?
            ORDER BY property_id
            """,
            (agency_id,),
        ).fetchall()

        properties = []

        for row in rows:
            item = dict(row)

            item["furnished"] = bool(
                item["furnished"]
            )

            item["features"] = json.loads(
                item["features"]
            )

            properties.append(item)

        return {
            "status": "success",
            "agency_id": agency_id,
            "properties": properties,
            "count": len(properties),
        }

    finally:
        conn.close()


# ---------------------------------------------
# 7. REVOKE AGENCY ACCESS KEY
# ---------------------------------------------

def revoke_agency_key(key_id):
    """
    Revoke an agency key by its identifier.

    This is a local administrator operation.
    """

    conn = get_connection()

    try:
        with conn:
            result = conn.execute(
                """
                UPDATE agency_credentials
                SET revoked = 1
                WHERE key_id = ?
                  AND revoked = 0
                """,
                (key_id,),
            )

        return result.rowcount == 1

    finally:
        conn.close()


# ---------------------------------------------
# 8. READ ACCESS KEY FROM ENVIRONMENT
# ---------------------------------------------

def read_agency_key():
    """
    Read the secret from a temporary
    environment variable.

    Avoid getpass() input issues in VS Code.
    """

    key = os.environ.get(
        ENV_KEY_NAME,
        "",
    ).strip()

    if not key:
        raise ValueError(
            "Agency access key not found. "
            "Set AGENCY_ACCESS_KEY in PowerShell first."
        )

    return key


# ---------------------------------------------
# 9. COMMAND LINE APPLICATION
# ---------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Local agency access-key management."
        )
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    create_parser = commands.add_parser(
        "create",
        help="Generate a key for an existing agency.",
    )

    create_parser.add_argument(
        "agency_id"
    )

    commands.add_parser(
        "list",
        help="List authenticated agency properties.",
    )

    revoke_parser = commands.add_parser(
        "revoke",
        help="Revoke an agency key by its key ID.",
    )

    revoke_parser.add_argument(
        "key_id"
    )

    args = parser.parse_args()

    initialize_auth_tables()

    try:

        # CREATE KEY
        if args.command == "create":

            result = create_agency_key(
                args.agency_id
            )

            print("\n--- NEW AGENCY ACCESS KEY ---")
            print("Agency:", result["agency_id"])
            print("Key ID:", result["key_id"])
            print("Secret key:", result["api_key"])

            print(
                "\nStore this key securely. "
                "It cannot be retrieved later."
            )

        # AUTHENTICATED PROPERTY LIST
        elif args.command == "list":

            key = read_agency_key()

            result = list_authenticated_properties(
                key
            )

            if result["status"] != "success":
                print("Access denied.")
                return

            print("\n--- AUTHENTICATED AGENCY ---")
            print("Agency:", result["agency_id"])
            print("Property count:", result["count"])

            print("\n--- AGENCY PROPERTIES ---")

            for item in result["properties"]:

                print(
                    f"{item['property_id']} | "
                    f"{item['area']} | "
                    f"£{item['price']:,}"
                )

        # REVOKE KEY
        elif args.command == "revoke":

            success = revoke_agency_key(
                args.key_id
            )

            print(
                "Key revoked."
                if success
                else "Key not found or already revoked."
            )

    except (
        ValueError,
        sqlite3.Error,
    ) as error:

        print(f"Operation failed: {error}")


if __name__ == "__main__":
    main()
