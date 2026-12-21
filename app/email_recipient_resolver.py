
"""
ANVARO AI - CUSTOMER EMAIL RECIPIENT RESOLVER

Step 3.23C - Trusted Email Verification

Features:
- Agency-scoped customer email resolution
- Reject revoked or inactive customer accounts
- Validate email address format
- Validate verification timestamp
- Require trusted verification method
- Block legacy and demo verification records
- Preserve archived email jobs
- Read-only database inspection
- Never expose recipient emails in terminal output
- Never send emails

IMPORTANT:
Only verification_method='mailbox_verified'
qualifies as trusted verification.

This value must only be assigned by a future
genuine mailbox-verification workflow.

Email delivery remains disabled.

Usage:
    python -m app.email_recipient_resolver

    python -m app.email_recipient_resolver --include-archived
"""

import argparse
import re
import sqlite3
import sys
import time

from dataclasses import dataclass

from app import conversation_store as store


EMAIL_PATTERN = re.compile(
    r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
)

TRUSTED_VERIFICATION_METHOD = "mailbox_verified"


@dataclass(frozen=True)
class RecipientResult:
    found: bool
    email: str | None
    verification_record_present: bool
    reason: str


def table_exists(conn, table_name):
    row = conn.execute("""
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
    """, (table_name,)).fetchone()

    return row is not None


def valid_email(email):
    if not isinstance(email, str):
        return False

    return (
        3 <= len(email) <= 254
        and EMAIL_PATTERN.fullmatch(email) is not None
    )


def verified_timestamp_valid(value):
    """
    Validate a Unix verification timestamp.

    The timestamp must be a positive integer
    and must not be in the future.
    """

    if isinstance(value, bool):
        return False

    if not isinstance(value, int):
        return False

    if value <= 0:
        return False

    return value <= int(time.time())


def resolve_recipient(conn, agency_id, customer_id):
    """
    Resolve an active customer's email address.

    A customer is matched using BOTH agency_id
    and customer_id.

    The email address is returned internally for
    compatibility with existing services.

    verification_record_present is True only for
    trusted mailbox verification.

    This function never sends emails.
    """

    if not agency_id or not customer_id:
        return RecipientResult(
            found=False,
            email=None,
            verification_record_present=False,
            reason="missing_identity",
        )

    required_tables = (
        "customer_password_accounts",
        "agency_demo_customers",
    )

    for name in required_tables:
        if not table_exists(conn, name):
            return RecipientResult(
                found=False,
                email=None,
                verification_record_present=False,
                reason="customer_table_missing",
            )

    rows = conn.execute("""
        SELECT
            p.email_normalized

        FROM customer_password_accounts p

        INNER JOIN agency_demo_customers c
          ON c.customer_id = p.customer_id
         AND c.agency_id = p.agency_id

        WHERE p.agency_id = ?
          AND p.customer_id = ?
          AND c.revoked_at IS NULL

        LIMIT 2
    """, (
        agency_id,
        customer_id,
    )).fetchall()

    if len(rows) != 1:
        return RecipientResult(
            found=False,
            email=None,
            verification_record_present=False,
            reason="account_not_found_or_inactive",
        )

    email = rows[0]["email_normalized"]

    if not valid_email(email):
        return RecipientResult(
            found=False,
            email=None,
            verification_record_present=False,
            reason="invalid_email",
        )

    if not table_exists(
        conn,
        "customer_email_verifications",
    ):
        return RecipientResult(
            found=True,
            email=email,
            verification_record_present=False,
            reason="verification_table_missing",
        )

    columns = {
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(customer_email_verifications)"
        ).fetchall()
    }

    if "verification_method" not in columns:
        return RecipientResult(
            found=True,
            email=email,
            verification_record_present=False,
            reason="verification_method_missing",
        )

    record = conn.execute("""
        SELECT
            verified_at,
            verification_method

        FROM customer_email_verifications

        WHERE customer_id = ?

        LIMIT 1
    """, (
        customer_id,
    )).fetchone()

    if record is None:
        return RecipientResult(
            found=True,
            email=email,
            verification_record_present=False,
            reason="email_not_verified",
        )

    timestamp_valid = verified_timestamp_valid(
        record["verified_at"]
    )

    trusted_method = (
        record["verification_method"]
        == TRUSTED_VERIFICATION_METHOD
    )

    verification_present = (
        timestamp_valid and trusted_method
    )

    if not timestamp_valid:
        reason = "invalid_verification_timestamp"

    elif not trusted_method:
        reason = "untrusted_verification_method"

    else:
        reason = "trusted_mailbox_verification"

    return RecipientResult(
        found=True,
        email=email,
        verification_record_present=verification_present,
        reason=reason,
    )


def inspect_outbox(conn, include_archived=False):
    """
    Inspect email outbox jobs without modifying
    delivery statuses or exposing email addresses.

    Archived jobs are only included when requested.
    """

    if not table_exists(
        conn,
        "anvaro_email_outbox",
    ):
        print(
            "Email outbox not initialised. "
            "Run: python -m app.email_outbox init"
        )
        return 1

    if include_archived:
        where_clause = ""
    else:
        where_clause = (
            "WHERE status = 'pending_recipient'"
        )

    rows = conn.execute(f"""
        SELECT
            outbox_id,
            agency_id,
            customer_id,
            event_type,
            status

        FROM anvaro_email_outbox

        {where_clause}

        ORDER BY outbox_id DESC

        LIMIT 100
    """).fetchall()

    print()
    print("=" * 60)
    print("ANVARO AI - EMAIL RECIPIENT RESOLUTION")
    print("=" * 60)

    print("Jobs inspected:", len(rows))
    print("Database changes: NONE")
    print("Email sending: DISABLED")
    print()

    resolved = 0
    unresolved = 0
    trusted = 0
    untrusted = 0

    for job in rows:

        result = resolve_recipient(
            conn,
            job["agency_id"],
            job["customer_id"],
        )

        if result.found:
            resolved += 1
        else:
            unresolved += 1

        if result.verification_record_present:
            trusted += 1
        else:
            untrusted += 1

        print(
            f"Job {job['outbox_id']} | "
            f"{job['event_type']} | "
            f"{job['status']}"
        )

        print(
            "  Recipient match:",
            (
                "FOUND"
                if result.found
                else "NOT FOUND"
            ),
        )

        print(
            "  Trusted verification:",
            (
                "YES"
                if result.verification_record_present
                else "NO"
            ),
        )

        print(
            "  Result:",
            result.reason,
        )

        print()

    print("-" * 60)
    print("SUMMARY")
    print("-" * 60)

    print("Resolved:", resolved)
    print("Unresolved:", unresolved)
    print("Trusted verification matches:", trusted)
    print("Untrusted or unavailable:", untrusted)

    print()
    print("Delivery eligibility: NOT YET APPROVED")
    print("No recipient details were printed.")
    print("No database records were modified.")
    print("No emails were sent.")

    return 0


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Anvaro AI trusted email recipient resolver"
        )
    )

    parser.add_argument(
        "--include-archived",
        action="store_true",
        help=(
            "Inspect archived historical jobs "
            "without reactivating them."
        ),
    )

    args = parser.parse_args()

    conn = store.get_connection()

    try:
        # Enforce read-only inspection at SQLite level.
        conn.execute("PRAGMA query_only = ON")

        return inspect_outbox(
            conn,
            include_archived=args.include_archived,
        )

    except sqlite3.Error as error:
        print(
            "Recipient resolution failed:",
            type(error).__name__,
        )
        return 1

    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
