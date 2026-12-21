
"""
ANVARO AI - CUSTOMER BOOKING NOTIFICATIONS

Step 3.20A

Features:
- Store booking events as customer notifications
- Confirmation, rescheduling and cancellation events
- Prevent duplicate notifications
- Show only the authenticated customer's records
- Preserve earlier booking history
- Automatically capture new booking events

This is an in-app notification system.
No emails, SMS or push messages are sent.
"""

import sqlite3

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from app import conversation_store as store
from app.browser_auth_api import browser_identity


router = APIRouter(
    prefix="/v1/browser",
    tags=["Customer Booking Notifications"],
)


def table_exists(conn, name):
    row = conn.execute("""
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
    """, (name,)).fetchone()

    return row is not None


def initialize_notifications():
    """
    Create the notification table.

    When the booking event table exists:
    - attach a trigger to future booking events
    - import earlier events without duplicates

    The notification insert occurs in the same
    SQLite transaction as the booking event.
    """

    conn = store.get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                customer_booking_notifications (
                    notification_id INTEGER
                        PRIMARY KEY AUTOINCREMENT,

                    source_event_id INTEGER NOT NULL UNIQUE,

                    agency_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    property_id TEXT NOT NULL,

                    event_type TEXT NOT NULL,
                    old_date TEXT,
                    old_time TEXT,
                    new_date TEXT,
                    new_time TEXT,
                    reason TEXT,

                    created_at TEXT NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_customer_booking_notifications
                ON customer_booking_notifications (
                    agency_id,
                    customer_id,
                    notification_id
                )
            """)

            events_ready = table_exists(
                conn,
                "agency_staff_booking_events",
            )

            viewings_ready = table_exists(
                conn,
                "browser_viewing_requests",
            )

            if not events_ready or not viewings_ready:
                return

            # Record future events automatically.
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS
                trg_anvaro_booking_notification

                AFTER INSERT
                ON agency_staff_booking_events

                WHEN NEW.action IN (
                    'confirmed',
                    'rescheduled',
                    'cancelled'
                )

                BEGIN

                    INSERT OR IGNORE INTO
                    customer_booking_notifications (
                        source_event_id,
                        agency_id,
                        customer_id,
                        request_id,
                        property_id,
                        event_type,
                        old_date,
                        old_time,
                        new_date,
                        new_time,
                        reason,
                        created_at
                    )

                    SELECT
                        NEW.event_id,
                        v.agency_id,
                        v.customer_id,
                        v.request_id,
                        v.property_id,
                        NEW.action,
                        NEW.old_date,
                        NEW.old_time,
                        NEW.new_date,
                        NEW.new_time,
                        NEW.reason,
                        NEW.created_at

                    FROM browser_viewing_requests v

                    WHERE v.agency_id = NEW.agency_id
                      AND v.request_id = NEW.request_id;

                END
            """)

            # Import previously recorded events.
            # UNIQUE source_event_id prevents duplicates.
            conn.execute("""
                INSERT OR IGNORE INTO
                customer_booking_notifications (
                    source_event_id,
                    agency_id,
                    customer_id,
                    request_id,
                    property_id,
                    event_type,
                    old_date,
                    old_time,
                    new_date,
                    new_time,
                    reason,
                    created_at
                )

                SELECT
                    e.event_id,
                    v.agency_id,
                    v.customer_id,
                    v.request_id,
                    v.property_id,
                    e.action,
                    e.old_date,
                    e.old_time,
                    e.new_date,
                    e.new_time,
                    e.reason,
                    e.created_at

                FROM agency_staff_booking_events e

                JOIN browser_viewing_requests v
                  ON v.agency_id = e.agency_id
                 AND v.request_id = e.request_id

                WHERE e.action IN (
                    'confirmed',
                    'rescheduled',
                    'cancelled'
                )
            """)

    finally:
        conn.close()


def notification_message(row):
    """
    Format a customer-friendly notification.

    Event history is retained even if the booking
    subsequently changes again.
    """

    action = row["event_type"]

    if action == "confirmed":
        return (
            "Your viewing for property "
            f"{row['property_id']} was confirmed."
        )

    if action == "rescheduled":
        return (
            "Your viewing for property "
            f"{row['property_id']} was rescheduled."
        )

    if action == "cancelled":
        return (
            "Your viewing for property "
            f"{row['property_id']} was cancelled."
        )

    return "Your viewing appointment was updated."


@router.get("/booking-notifications")
def customer_booking_notifications(
    identity=Depends(browser_identity),
):
    """
    A customer can see only their own notifications.

    Agency and customer IDs are taken exclusively
    from their authenticated browser session.
    """

    agency_id = identity["agency_id"]
    customer_id = identity["customer_id"]

    try:
        initialize_notifications()

        conn = store.get_connection()

        try:
            rows = conn.execute("""
                SELECT
                    notification_id,
                    request_id,
                    property_id,
                    event_type,
                    old_date,
                    old_time,
                    new_date,
                    new_time,
                    reason,
                    created_at

                FROM customer_booking_notifications

                WHERE agency_id = ?
                  AND customer_id = ?

                ORDER BY notification_id DESC

                LIMIT 100
            """, (
                agency_id,
                customer_id,
            )).fetchall()

        finally:
            conn.close()

        notifications = []

        for row in rows:
            item = dict(row)

            item["message"] = notification_message(
                row
            )

            item["timezone"] = "Europe/London"

            notifications.append(item)

        return {
            "total": len(notifications),
            "notifications": notifications,
        }

    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Booking notifications are "
                "temporarily unavailable."
            ),
        ) from error
