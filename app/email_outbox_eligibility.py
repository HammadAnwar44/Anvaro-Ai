
"""
ANVARO AI - EMAIL OUTBOX ELIGIBILITY

Step 3.22G

Read-only inspection of pending email jobs.

- Never sends emails
- Never changes outbox statuses
- Never prints recipient email addresses
- Never reactivates archived jobs
- Requires matching source notifications
- Requires recipient account and verification evidence

A candidate is NOT approval to send.
The verification-token workflow still requires audit.

Run:
    python -m app.email_outbox_eligibility
    python -m app.email_outbox_eligibility --include-archived
"""

import argparse
import sqlite3
import sys

from app import conversation_store as store
from app.email_recipient_resolver import resolve_recipient


def inspect(include_archived=False):
    conn = store.get_connection()

    try:
        conn.execute("PRAGMA query_only = ON")

        table = conn.execute("""
            SELECT 1 FROM sqlite_master
            WHERE type = 'table'
              AND name = 'anvaro_email_outbox'
        """).fetchone()

        if table is None:
            print("Outbox not initialised.")
            return 1

        statuses = (
            ("pending_recipient", "archived")
            if include_archived
            else ("pending_recipient",)
        )

        placeholders = ",".join("?" for _ in statuses)

        jobs = conn.execute(f"""
            SELECT
                o.outbox_id,
                o.status,
                o.agency_id,
                o.customer_id,
                o.request_id,
                o.property_id,
                o.event_type,
                n.notification_id AS matched_notification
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
        """, statuses).fetchall()

        print("\nANVARO AI - EMAIL ELIGIBILITY")
        print("Jobs inspected:", len(jobs))
        print("Sending: DISABLED")
        print("Database changes: NONE\n")

        candidates = 0
        blocked = 0

        for job in jobs:
            job_id = job["outbox_id"]

            if job["status"] == "archived":
                decision = "ARCHIVED - never send"

            elif job["matched_notification"] is None:
                decision = "BLOCKED - notification mismatch"
                blocked += 1

            else:
                recipient = resolve_recipient(
                    conn,
                    job["agency_id"],
                    job["customer_id"],
                )

                if not recipient.found:
                    decision = (
                        "BLOCKED - " + recipient.reason
                    )
                    blocked += 1

                elif not recipient.verification_record_present:
                    decision = "BLOCKED - email not verified"
                    blocked += 1

                else:
                    decision = (
                        "CANDIDATE - token verification "
                        "audit still required"
                    )
                    candidates += 1

            print(
                f"Job {job_id} [{job['status']}]: "
                f"{decision}"
            )

        print("\nSUMMARY")
        print("Candidates for further checks:", candidates)
        print("Blocked pending jobs:", blocked)
        print("Emails sent: 0")

        return 0

    except sqlite3.Error as error:
        print(
            "Eligibility check failed:",
            type(error).__name__,
        )
        return 1

    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--include-archived",
        action="store_true",
    )
    args = parser.parse_args()

    return inspect(
        include_archived=args.include_archived
    )


if __name__ == "__main__":
    sys.exit(main())
