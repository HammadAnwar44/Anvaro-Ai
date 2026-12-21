
"""
ANVARO AI - TRANSACTIONAL EMAIL OUTBOX

Step 3.22A

Purpose:
- Persist email delivery jobs for booking events
- Prevent duplicate jobs for the same source event
- Archive historical test notifications
- Queue future booking notifications automatically
- Prepare for recipient validation and email delivery

IMPORTANT:
This module DOES NOT send emails.
It does not contact an email provider.
It does not resolve or store recipient email addresses.

Run:
    python -m app.email_outbox init
    python -m app.email_outbox status
"""

import argparse
import sqlite3
import sys

from app import conversation_store as store
from app.customer_booking_notifications_api import (
    initialize_notifications,
)


OUTBOX_TABLE = "anvaro_email_outbox"

EVENT_TYPES = (
    "confirmed",
    "rescheduled",
    "cancelled",
)


def initialize_outbox():
    """
    Initialise the outbox using the same SQLite
    database as customer booking notifications.

    Existing notifications are archived.
    Future notifications create pending jobs.

    Initialisation is idempotent.
    """

    # Ensure customer notification tables and
    # booking-event capture already exist.
    initialize_notifications()

    conn = store.get_connection()

    try:
        # Keep table creation, historical import
        # and trigger installation together.
        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS
            anvaro_email_outbox (

                outbox_id INTEGER
                    PRIMARY KEY AUTOINCREMENT,

                source_event_id INTEGER
                    NOT NULL UNIQUE,

                notification_id INTEGER
                    NOT NULL UNIQUE,

                agency_id TEXT NOT NULL,
                customer_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                property_id TEXT NOT NULL,

                event_type TEXT NOT NULL
                    CHECK (
                        event_type IN (
                            'confirmed',
                            'rescheduled',
                            'cancelled'
                        )
                    ),

                status TEXT NOT NULL
                    CHECK (
                        status IN (
                            'archived',
                            'pending_recipient',
                            'ready',
                            'sending',
                            'sent',
                            'failed'
                        )
                    ),

                recipient_email TEXT,

                attempt_count INTEGER
                    NOT NULL DEFAULT 0,

                last_error TEXT,

                provider_message_id TEXT,

                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                updated_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                sent_at TEXT
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_anvaro_email_outbox_status
            ON anvaro_email_outbox (
                status,
                outbox_id
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_anvaro_email_outbox_customer
            ON anvaro_email_outbox (
                agency_id,
                customer_id
            )
        """)

        # Backfill EXISTING notifications as archived.
        # They were created before outbound email
        # delivery was introduced.
        #
        # This prevents sending old test events later.

        conn.execute("""
            INSERT OR IGNORE INTO
            anvaro_email_outbox (
                source_event_id,
                notification_id,
                agency_id,
                customer_id,
                request_id,
                property_id,
                event_type,
                status
            )

            SELECT
                source_event_id,
                notification_id,
                agency_id,
                customer_id,
                request_id,
                property_id,
                event_type,
                'archived'

            FROM customer_booking_notifications

            WHERE event_type IN (
                'confirmed',
                'rescheduled',
                'cancelled'
            )
        """)

        # Any NEW notification saved after this trigger
        # is installed creates one pending outbox row.
        #
        # It is created in the notification's existing
        # SQLite transaction.
        #
        # No email is sent by the trigger.

        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS
            trg_anvaro_email_outbox_on_notification

            AFTER INSERT
            ON customer_booking_notifications

            WHEN NEW.event_type IN (
                'confirmed',
                'rescheduled',
                'cancelled'
            )

            BEGIN

                INSERT OR IGNORE INTO
                anvaro_email_outbox (
                    source_event_id,
                    notification_id,
                    agency_id,
                    customer_id,
                    request_id,
                    property_id,
                    event_type,
                    status
                )

                VALUES (
                    NEW.source_event_id,
                    NEW.notification_id,
                    NEW.agency_id,
                    NEW.customer_id,
                    NEW.request_id,
                    NEW.property_id,
                    NEW.event_type,
                    'pending_recipient'
                );

            END
        """)

        conn.commit()

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()


def report_outbox():
    """
    Print a safe outbox summary.

    No email addresses, passwords, session
    tokens or other secrets are displayed.
    """

    conn = store.get_connection()

    try:
        tables = conn.execute("""
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
              AND name = ?
        """, (OUTBOX_TABLE,)).fetchone()

        if tables is None:
            print(
                "Outbox is not initialised. "
                "Run the init command first."
            )
            return 1

        print()
        print("=" * 60)
        print("ANVARO AI - EMAIL OUTBOX")
        print("=" * 60)

        total = conn.execute("""
            SELECT COUNT(*)
            FROM anvaro_email_outbox
        """).fetchone()[0]

        print(f"Total email jobs: {total}")

        rows = conn.execute("""
            SELECT
                status,
                COUNT(*) AS total

            FROM anvaro_email_outbox

            GROUP BY status
            ORDER BY status
        """).fetchall()

        print()
        print("JOB STATUS SUMMARY")

        counts = {
            row["status"]: row["total"]
            for row in rows
        }

        for status in (
            "archived",
            "pending_recipient",
            "ready",
            "sending",
            "sent",
            "failed",
        ):
            print(
                f"{status}: {counts.get(status, 0)}"
            )

        print()
        print("RECENT OUTBOX EVENTS")

        recent = conn.execute("""
            SELECT
                outbox_id,
                event_type,
                status,
                attempt_count,
                created_at
            FROM anvaro_email_outbox
            ORDER BY outbox_id DESC
            LIMIT 10
        """).fetchall()

        if not recent:
            print("No email jobs yet.")

        for row in recent:
            print(
                f"Job {row['outbox_id']} | "
                f"{row['event_type']} | "
                f"{row['status']} | "
                f"Attempts: {row['attempt_count']} | "
                f"{row['created_at']}"
            )

        print()
        print("Email delivery: NOT ENABLED")
        print("No external messages have been sent.")
        print("=" * 60)

        return 0

    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(
        description="Anvaro AI email outbox"
    )

    parser.add_argument(
        "command",
        choices=["init", "status"],
    )

    args = parser.parse_args()

    try:
        if args.command == "init":
            initialize_outbox()

            print(
                "Anvaro AI email outbox "
                "initialised successfully."
            )

        return report_outbox()

    except sqlite3.Error as error:
        print(
            "Database error:",
            type(error).__name__,
            str(error),
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
