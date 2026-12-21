
"""
ANVARO AI - CUSTOMER VIEWING STATUS

Allows signed-in customers to see their own:
- Viewing requests
- Booking status
- Confirmed appointment dates and times
- Cancelled appointments

Read-only API.

The customer and agency identities come from the
existing browser session, never from query parameters.

Uses existing booking and viewing tables.
Does not alter booking records.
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
    tags=["Customer Viewing Status"],
)


def has_table(conn, table_name):
    row = conn.execute("""
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
    """, (table_name,)).fetchone()

    return row is not None


def customer_status(request_status, booking_status):
    """
    Return a customer-friendly appointment status.

    A cancelled viewing request should never appear
    as an active appointment.
    """

    if request_status == "cancelled":
        return "cancelled"

    if booking_status == "cancelled":
        return "cancelled"

    if booking_status == "confirmed":
        return "confirmed"

    return "awaiting_confirmation"


@router.get("/my-viewings")
def my_viewing_requests(
    identity=Depends(browser_identity),
):
    agency_id = identity["agency_id"]
    customer_id = identity["customer_id"]

    conn = store.get_connection()

    try:
        if not has_table(
            conn,
            "browser_viewing_requests",
        ):
            return {
                "total": 0,
                "viewings": [],
            }

        bookings_exist = has_table(
            conn,
            "agency_staff_viewing_bookings",
        )

        if bookings_exist:
            rows = conn.execute("""
                SELECT
                    v.request_id,
                    v.property_id,
                    v.status AS request_status,
                    v.created_at,
                    b.status AS booking_status,
                    b.viewing_date,
                    b.viewing_time,
                    b.cancellation_reason

                FROM browser_viewing_requests v

                LEFT JOIN agency_staff_viewing_bookings b
                  ON b.request_id = v.request_id
                 AND b.agency_id = v.agency_id

                WHERE v.agency_id = ?
                  AND v.customer_id = ?

                ORDER BY
                    v.created_at DESC,
                    v.request_id DESC
            """, (
                agency_id,
                customer_id,
            )).fetchall()

        else:
            rows = conn.execute("""
                SELECT
                    request_id,
                    property_id,
                    status AS request_status,
                    created_at,
                    NULL AS booking_status,
                    NULL AS viewing_date,
                    NULL AS viewing_time,
                    NULL AS cancellation_reason

                FROM browser_viewing_requests

                WHERE agency_id = ?
                  AND customer_id = ?

                ORDER BY
                    created_at DESC,
                    request_id DESC
            """, (
                agency_id,
                customer_id,
            )).fetchall()

        viewings = []

        for row in rows:
            status = customer_status(
                row["request_status"],
                row["booking_status"],
            )

            active_appointment = (
                status == "confirmed"
            )

            viewings.append({
                "request_id": row["request_id"],
                "property_id": row["property_id"],
                "request_status": row["request_status"],
                "booking_status": row["booking_status"],
                "display_status": status,

                "appointment_date": (
                    row["viewing_date"]
                    if active_appointment else None
                ),

                "appointment_time": (
                    row["viewing_time"]
                    if active_appointment else None
                ),

                "timezone": (
                    "Europe/London"
                    if active_appointment else None
                ),

                "cancellation_reason": (
                    row["cancellation_reason"]
                    if status == "cancelled"
                    else None
                ),

                "created_at": row["created_at"],
            })

        return {
            "total": len(viewings),
            "viewings": viewings,
        }

    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="Viewing information is unavailable.",
        ) from error

    finally:
        conn.close()
