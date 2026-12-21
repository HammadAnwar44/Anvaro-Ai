
"""
ANVARO AI - EMAIL DELIVERY DRY RUN

Step 3.22D

Safely simulates preparation of booking emails.

Features:
- Reads existing outbox jobs
- Checks recipient matches
- Reports verification evidence
- Generates booking email templates in memory
- Checks whether an event has required details
- Keeps archived jobs archived
- Never sends emails
- Never modifies database records
- Never prints customer email addresses

Run:
    python -m app.email_delivery_dry_run

For historical testing:
    python -m app.email_delivery_dry_run --include-archived
"""

import argparse
import sqlite3
import sys

from app import conversation_store as store

from app.email_recipient_resolver import (
    resolve_recipient,
)

from app.booking_email_templates import (
    render_email,
)


def table_exists(conn, table_name):
    row = conn.execute("""
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
    """, (table_name,)).fetchone()

    return row is not None


def prepare_email(notification):
    """
    Build an email using existing booking data.

    This function does not send anything.
    """

    event_type = notification["event_type"]

    values = {
        "event_type": event_type,
        "property_id": notification["property_id"],
        "request_id": notification["request_id"],
    }

    if event_type == "confirmed":
        values["appointment_date"] = (
            notification["new_date"] or ""
        )
        values["appointment_time"] = (
            notification["new_time"] or ""
        )

    elif event_type == "rescheduled":
        values["previous_date"] = (
            notification["old_date"] or ""
        )
        values["previous_time"] = (
            notification["old_time"] or ""
        )
        values["appointment_date"] = (
            notification["new_date"] or ""
        )
        values["appointment_time"] = (
            notification["new_time"] or ""
        )

    elif event_type == "cancelled":
        values["reason"] = (
            notification["reason"] or ""
        )

    else:
        raise ValueError(
            "Unsupported booking event type."
        )

    return render_email(**values)


def inspect_jobs(conn, include_archived=False):

    required_tables = [
        "anvaro_email_outbox",
        "customer_booking_notifications",
        "customer_password_accounts",
        "agency_demo_customers",
    ]

    for table in required_tables:
        if not table_exists(conn, table):
            print(
                "[ERROR] Required table missing:",
                table,
            )
            return 1

    statuses = (
        ("pending_recipient", "archived")
        if include_archived
        else ("pending_recipient",)
    )

    placeholders = ",".join(
        "?" for _ in statuses
    )

    rows = conn.execute(
        f"""
        SELECT
            o.outbox_id,
            o.agency_id,
            o.customer_id,
            o.event_type,
            o.status,
            o.source_event_id,

            n.notification_id,
            n.property_id,
            n.request_id,
            n.old_date,
            n.old_time,
            n.new_date,
            n.new_time,
            n.reason

        FROM anvaro_email_outbox o

        LEFT JOIN customer_booking_notifications n
          ON n.notification_id = o.notification_id
         AND n.source_event_id = o.source_event_id
         AND n.agency_id = o.agency_id
         AND n.customer_id = o.customer_id
         AND n.request_id = o.request_id
         AND n.property_id = o.property_id
         AND n.event_type = o.event_type

        WHERE o.status IN ({placeholders})

        ORDER BY o.outbox_id DESC

        LIMIT 100
        """,
        statuses,
    ).fetchall()

    print()
    print("=" * 62)
    print("ANVARO AI - EMAIL DELIVERY DRY RUN")
    print("=" * 62)
    print()
    print("Email sending: DISABLED")
    print("Database writes: DISABLED")
    print("Provider connection: NONE")
    print("Recipient addresses printed: NO")
    print()
    print("Jobs selected:", len(rows))

    prepared = 0
    blocked = 0
    missing = 0

    for job in rows:

        print()
        print("-" * 62)

        print(
            f"Job #{job['outbox_id']} | "
            f"{job['event_type']} | "
            f"{job['status']}"
        )

        # Never revive archived historical jobs.
        if job["status"] == "archived":
            print(
                "Historical job: "
                "excluded from future delivery."
            )

        if job["notification_id"] is None:
            print(
                "[BLOCKED] Matching booking "
                "notification not found."
            )
            missing += 1
            blocked += 1
            continue

        recipient = resolve_recipient(
            conn,
            job["agency_id"],
            job["customer_id"],
        )

        if not recipient.found:
            print(
                "[BLOCKED] Recipient:",
                recipient.reason,
            )
            blocked += 1
            continue

        print("[PASS] Recipient account matched")

        # Record presence is not proof of verification.
        if recipient.verification_record_present:
            print(
                "[CHECK] Verification record exists, "
                "but its meaning needs validation."
            )
        else:
            print(
                "[BLOCKED] No email verification "
                "record found."
            )

        try:
            email = prepare_email(job)

            if not email.text or not email.html:
                raise ValueError(
                    "Email template is empty."
                )

            print("[PASS] Email content prepared")
            print("Subject:", email.subject)

            print(
                "Plain-text characters:",
                len(email.text),
            )

            print(
                "HTML characters:",
                len(email.html),
            )

            prepared += 1

        except (ValueError, TypeError) as error:
            print(
                "[BLOCKED] Template could not "
                "be prepared:",
                str(error),
            )
            blocked += 1
            continue

        # This audit intentionally never approves
        # real delivery, even if a verification
        # record is present.
        print(
            "Delivery decision: BLOCKED - "
            "dry-run only."
        )

        blocked += 1

    print()
    print("=" * 62)
    print("DRY-RUN SUMMARY")
    print("=" * 62)

    print("Jobs inspected:", len(rows))
    print("Templates prepared:", prepared)
    print("Jobs blocked from delivery:", blocked)
    print("Missing source notifications:", missing)

    print()
    print("No emails were sent.")
    print("No database records were modified.")
    print("No archived jobs were reactivated.")

    return 0 if missing == 0 else 1


def main():

    parser = argparse.ArgumentParser(
        description="Anvaro AI email dry run"
    )

    parser.add_argument(
        "--include-archived",
        action="store_true",
        help=(
            "Inspect archived historical jobs "
            "without changing their status."
        ),
    )

    args = parser.parse_args()

    conn = store.get_connection()

    try:
        # Enforce read-only behaviour at SQLite level.
        conn.execute("PRAGMA query_only = ON")

        return inspect_jobs(
            conn,
            include_archived=args.include_archived,
        )

    except sqlite3.Error as error:
        print(
            "[ERROR] Dry run failed:",
            type(error).__name__,
        )
        return 1

    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
