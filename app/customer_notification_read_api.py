
"""
ANVARO AI - CUSTOMER NOTIFICATION READ STATE

Step 3.20C

Features:
- Customer-scoped read/unread tracking
- Persistent notification read state
- Unread notification counts
- Mark selected notifications as read
- No changes to existing booking notifications
- No changes to original booking events

All customer identity information comes from
the authenticated browser session.
"""

import sqlite3

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
)
from pydantic import BaseModel, Field

from app import conversation_store as store
from app.browser_auth_api import browser_identity
from app.customer_booking_notifications_api import (
    initialize_notifications,
)


router = APIRouter(
    prefix="/v1/browser/booking-notifications",
    tags=["Customer Notification Read State"],
)


class MarkReadRequest(BaseModel):
    notification_ids: list[int] = Field(
        min_length=1,
        max_length=100,
    )


def initialize_read_state(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS
        customer_notification_reads (
            agency_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            notification_id INTEGER NOT NULL,
            read_at TEXT NOT NULL
                DEFAULT CURRENT_TIMESTAMP,

            PRIMARY KEY (
                agency_id,
                customer_id,
                notification_id
            )
        )
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_customer_notification_reads_customer
        ON customer_notification_reads (
            agency_id,
            customer_id
        )
    """)


def require_browser_write(
    request: Request,
    x_estate_client: str | None = Header(
        default=None,
        alias="X-Estate-Client",
    ),
):
    if x_estate_client != "estate-angular":
        raise HTTPException(
            status_code=403,
            detail="Customer application header required.",
        )

    origin = request.headers.get("origin")

    if origin:
        allowed = {
            "http://localhost:4200",
            "http://127.0.0.1:4200",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        }

        if origin not in allowed:
            raise HTTPException(
                status_code=403,
                detail="Request origin not permitted.",
            )


@router.get("/read-state")
def get_notification_read_state(
    identity=Depends(browser_identity),
):
    """
    Return the signed-in customer's unread count
    and read notification IDs.
    """

    agency_id = identity["agency_id"]
    customer_id = identity["customer_id"]

    try:
        initialize_notifications()

        conn = store.get_connection()

        try:
            initialize_read_state(conn)
            conn.commit()

            rows = conn.execute("""
                SELECT n.notification_id
                FROM customer_booking_notifications n
                INNER JOIN customer_notification_reads r
                    ON r.notification_id = n.notification_id
                   AND r.agency_id = n.agency_id
                   AND r.customer_id = n.customer_id
                WHERE n.agency_id = ?
                  AND n.customer_id = ?
                ORDER BY n.notification_id DESC
            """, (
                agency_id,
                customer_id,
            )).fetchall()

            total = conn.execute("""
                SELECT COUNT(*)
                FROM customer_booking_notifications
                WHERE agency_id = ?
                  AND customer_id = ?
            """, (
                agency_id,
                customer_id,
            )).fetchone()[0]

            read_ids = [
                row["notification_id"]
                for row in rows
            ]

            return {
                "total": total,
                "read_count": len(read_ids),
                "unread_count": max(
                    0,
                    total - len(read_ids),
                ),
                "read_notification_ids": read_ids,
            }

        finally:
            conn.close()

    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="Notification read state unavailable.",
        ) from error


@router.post(
    "/mark-read",
    dependencies=[Depends(require_browser_write)],
)
def mark_notifications_read(
    data: MarkReadRequest,
    identity=Depends(browser_identity),
):
    """
    Mark only notifications owned by the
    authenticated customer as read.

    Unknown or other-customer IDs are ignored.
    No notification content is exposed.
    """

    agency_id = identity["agency_id"]
    customer_id = identity["customer_id"]

    ids = set(data.notification_ids)

    if any(
        not isinstance(item, int)
        or isinstance(item, bool)
        or item <= 0
        for item in ids
    ):
        raise HTTPException(
            status_code=422,
            detail="Invalid notification ID.",
        )

    try:
        initialize_notifications()

        conn = store.get_connection()

        try:
            with conn:
                initialize_read_state(conn)

                placeholders = ",".join(
                    "?" for _ in ids
                )

                owned = conn.execute(
                    f"""
                    SELECT notification_id
                    FROM customer_booking_notifications
                    WHERE agency_id = ?
                      AND customer_id = ?
                      AND notification_id IN (
                          {placeholders}
                      )
                    """,
                    (
                        agency_id,
                        customer_id,
                        *ids,
                    ),
                ).fetchall()

                for row in owned:
                    conn.execute("""
                        INSERT OR IGNORE INTO
                        customer_notification_reads (
                            agency_id,
                            customer_id,
                            notification_id
                        )
                        VALUES (?, ?, ?)
                    """, (
                        agency_id,
                        customer_id,
                        row["notification_id"],
                    ))

            return {
                "status": "updated",
                "matched_notifications": len(owned),
            }

        finally:
            conn.close()

    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="Unable to update notification read state.",
        ) from error
