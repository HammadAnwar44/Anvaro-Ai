
"""
ANVARO AI - AGENCY VIEWING BOOKINGS

Staff-session booking workflow:
- List viewing requests and appointment records
- Confirm an agreed appointment
- Reschedule confirmed appointments
- Cancel confirmed appointments
- Prevent exact-time clashes for the same property
- Record booking history

Dates and times are Europe/London local time.

Local MVP: no external calendar or customer
notification integration.
"""

import re
import sqlite3
from datetime import datetime, date, time, timezone
from zoneinfo import ZoneInfo
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import conversation_store as store
from app.agency_staff_auth_api import (
    staff_identity,
    browser_write_protection,
)


router = APIRouter(
    prefix="/v1/agency/staff/bookings",
    tags=["Anvaro AI Staff Bookings"],
)

LONDON = ZoneInfo("Europe/London")


class AppointmentRequest(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    time: str = Field(min_length=5, max_length=5)


class CancellationRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


def clean_id(value):
    value = value.strip()

    if not value or len(value) > 100:
        raise HTTPException(
            status_code=422,
            detail="Invalid request reference.",
        )

    return value


def validate_appointment(data):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data.date):
        raise HTTPException(
            status_code=422,
            detail="Date must use YYYY-MM-DD.",
        )

    if not re.fullmatch(r"\d{2}:\d{2}", data.time):
        raise HTTPException(
            status_code=422,
            detail="Time must use HH:MM.",
        )

    try:
        day = date.fromisoformat(data.date)
        hour, minute = map(int, data.time.split(":"))
        clock = time(hour, minute)
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail="Invalid date or time.",
        ) from error

    # Reject nonexistent and ambiguous local times
    # during daylight-saving clock changes.
    naive = datetime.combine(day, clock)
    first = naive.replace(tzinfo=LONDON, fold=0)
    second = naive.replace(tzinfo=LONDON, fold=1)

    if first.utcoffset() != second.utcoffset():
        raise HTTPException(
            status_code=422,
            detail=(
                "Choose an unambiguous viewing time "
                "outside the clock-change period."
            ),
        )

    roundtrip = first.astimezone(
        timezone.utc
    ).astimezone(LONDON)

    if roundtrip.replace(tzinfo=None) != naive:
        raise HTTPException(
            status_code=422,
            detail="This local time does not exist.",
        )

    if first <= datetime.now(LONDON):
        raise HTTPException(
            status_code=422,
            detail="Choose a future viewing time.",
        )

    return data.date, data.time


def initialize_tables(conn):
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS
            agency_staff_viewing_bookings (
                request_id TEXT PRIMARY KEY,
                agency_id TEXT NOT NULL,
                property_id TEXT NOT NULL,
                viewing_date TEXT NOT NULL,
                viewing_time TEXT NOT NULL,
                status TEXT NOT NULL
                    CHECK(status IN ('confirmed', 'cancelled')),
                confirmed_by TEXT NOT NULL,
                updated_by TEXT NOT NULL,
                cancellation_reason TEXT,
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_staff_booking_property_slot
            ON agency_staff_viewing_bookings (
                agency_id,
                property_id,
                viewing_date,
                viewing_time
            )
            WHERE status = 'confirmed'
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_staff_booking_agency
            ON agency_staff_viewing_bookings (
                agency_id, viewing_date
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS
            agency_staff_booking_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agency_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                staff_id TEXT NOT NULL,
                action TEXT NOT NULL,
                old_date TEXT,
                old_time TEXT,
                new_date TEXT,
                new_time TEXT,
                reason TEXT,
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
        """)


def verify_request(conn, agency_id, request_id):
    viewing = conn.execute("""
        SELECT
            request_id,
            agency_id,
            property_id,
            customer_id,
            status
        FROM browser_viewing_requests
        WHERE agency_id = ?
          AND request_id = ?
    """, (agency_id, request_id)).fetchone()

    if viewing is None:
        raise HTTPException(
            status_code=404,
            detail="Viewing request not found.",
        )

    return viewing


def booking_for_request(conn, agency_id, request_id):
    return conn.execute("""
        SELECT *
        FROM agency_staff_viewing_bookings
        WHERE agency_id = ?
          AND request_id = ?
    """, (agency_id, request_id)).fetchone()


def ensure_free_slot(
    conn, agency_id, property_id, day, clock, request_id
):
    existing = conn.execute("""
        SELECT request_id
        FROM agency_staff_viewing_bookings
        WHERE agency_id = ?
          AND property_id = ?
          AND viewing_date = ?
          AND viewing_time = ?
          AND status = 'confirmed'
          AND request_id <> ?
    """, (
        agency_id,
        property_id,
        day,
        clock,
        request_id,
    )).fetchone()

    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "This property already has a confirmed "
                "viewing at the selected start time."
            ),
        )


def record_event(
    conn, agency_id, request_id, staff_id, action,
    old_date=None, old_time=None,
    new_date=None, new_time=None, reason=None
):
    conn.execute("""
        INSERT INTO agency_staff_booking_events (
            agency_id,
            request_id,
            staff_id,
            action,
            old_date,
            old_time,
            new_date,
            new_time,
            reason
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        agency_id,
        request_id,
        staff_id,
        action,
        old_date,
        old_time,
        new_date,
        new_time,
        reason,
    ))


def database_unavailable(error):
    raise HTTPException(
        status_code=503,
        detail="Booking database unavailable.",
    ) from error


@router.get("")
def list_bookings(
    staff=Depends(staff_identity),
):
    conn = store.get_connection()

    try:
        initialize_tables(conn)

        rows = conn.execute("""
            SELECT
                v.request_id,
                v.property_id,
                v.customer_id,
                v.status AS request_status,
                b.viewing_date,
                b.viewing_time,
                b.status AS booking_status,
                b.cancellation_reason,
                b.updated_at
            FROM browser_viewing_requests v
            LEFT JOIN agency_staff_viewing_bookings b
              ON b.request_id = v.request_id
             AND b.agency_id = v.agency_id
            WHERE v.agency_id = ?
            ORDER BY v.created_at DESC, v.request_id DESC
            LIMIT 200
        """, (staff["agency_id"],)).fetchall()

        return {
            "agency_id": staff["agency_id"],
            "total": len(rows),
            "requests": [dict(row) for row in rows],
        }

    except sqlite3.Error as error:
        database_unavailable(error)

    finally:
        conn.close()


@router.post(
    "/{request_id}/confirm",
    status_code=201,
    dependencies=[Depends(browser_write_protection)],
)
def confirm_booking(
    request_id: str,
    data: AppointmentRequest,
    staff=Depends(staff_identity),
):
    request_id = clean_id(request_id)
    day, clock = validate_appointment(data)
    agency_id = staff["agency_id"]

    conn = store.get_connection()

    try:
        initialize_tables(conn)
        conn.execute("BEGIN IMMEDIATE")

        viewing = verify_request(conn, agency_id, request_id)

        if viewing["status"] == "cancelled":
            raise HTTPException(
                status_code=409,
                detail="Cancelled viewing requests cannot be booked.",
            )

        if booking_for_request(conn, agency_id, request_id):
            raise HTTPException(
                status_code=409,
                detail="This viewing already has a booking record.",
            )

        ensure_free_slot(
            conn, agency_id, viewing["property_id"],
            day, clock, request_id
        )

        conn.execute("""
            INSERT INTO agency_staff_viewing_bookings (
                request_id,
                agency_id,
                property_id,
                viewing_date,
                viewing_time,
                status,
                confirmed_by,
                updated_by
            )
            VALUES (?, ?, ?, ?, ?, 'confirmed', ?, ?)
        """, (
            request_id,
            agency_id,
            viewing["property_id"],
            day,
            clock,
            staff["staff_id"],
            staff["staff_id"],
        ))

        record_event(
            conn, agency_id, request_id,
            staff["staff_id"], "confirmed",
            new_date=day, new_time=clock,
        )

        conn.commit()

        return {
            "status": "confirmed",
            "request_id": request_id,
            "property_id": viewing["property_id"],
            "date": day,
            "time": clock,
            "timezone": "Europe/London",
        }

    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise

    except sqlite3.IntegrityError as error:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(
            status_code=409,
            detail="Booking conflict detected.",
        ) from error

    except sqlite3.Error as error:
        if conn.in_transaction:
            conn.rollback()
        database_unavailable(error)

    finally:
        conn.close()


@router.patch(
    "/{request_id}/reschedule",
    dependencies=[Depends(browser_write_protection)],
)
def reschedule_booking(
    request_id: str,
    data: AppointmentRequest,
    staff=Depends(staff_identity),
):
    request_id = clean_id(request_id)
    day, clock = validate_appointment(data)
    agency_id = staff["agency_id"]

    conn = store.get_connection()

    try:
        initialize_tables(conn)
        conn.execute("BEGIN IMMEDIATE")

        viewing = verify_request(conn, agency_id, request_id)
        booking = booking_for_request(
            conn, agency_id, request_id
        )

        if (
            booking is None
            or booking["status"] != "confirmed"
            or viewing["status"] == "cancelled"
        ):
            raise HTTPException(
                status_code=409,
                detail="Only active bookings can be rescheduled.",
            )

        if (
            booking["viewing_date"] == day
            and booking["viewing_time"] == clock
        ):
            conn.rollback()
            return {
                "status": "unchanged",
                "request_id": request_id,
                "date": day,
                "time": clock,
            }

        ensure_free_slot(
            conn, agency_id, viewing["property_id"],
            day, clock, request_id
        )

        conn.execute("""
            UPDATE agency_staff_viewing_bookings
            SET viewing_date = ?,
                viewing_time = ?,
                updated_by = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE agency_id = ?
              AND request_id = ?
              AND status = 'confirmed'
        """, (
            day,
            clock,
            staff["staff_id"],
            agency_id,
            request_id,
        ))

        record_event(
            conn, agency_id, request_id,
            staff["staff_id"], "rescheduled",
            old_date=booking["viewing_date"],
            old_time=booking["viewing_time"],
            new_date=day,
            new_time=clock,
        )

        conn.commit()

        return {
            "status": "rescheduled",
            "request_id": request_id,
            "date": day,
            "time": clock,
            "timezone": "Europe/London",
        }

    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise

    except sqlite3.IntegrityError as error:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(
            status_code=409,
            detail="Booking conflict detected.",
        ) from error

    except sqlite3.Error as error:
        if conn.in_transaction:
            conn.rollback()
        database_unavailable(error)

    finally:
        conn.close()


@router.post(
    "/{request_id}/cancel",
    dependencies=[Depends(browser_write_protection)],
)
def cancel_booking(
    request_id: str,
    data: CancellationRequest,
    staff=Depends(staff_identity),
):
    request_id = clean_id(request_id)
    reason = data.reason.strip()

    if len(reason) < 5:
        raise HTTPException(
            status_code=422,
            detail="Please provide a cancellation reason.",
        )

    agency_id = staff["agency_id"]
    conn = store.get_connection()

    try:
        initialize_tables(conn)
        conn.execute("BEGIN IMMEDIATE")

        verify_request(conn, agency_id, request_id)
        booking = booking_for_request(
            conn, agency_id, request_id
        )

        if booking is None or booking["status"] != "confirmed":
            raise HTTPException(
                status_code=409,
                detail="No active booking to cancel.",
            )

        conn.execute("""
            UPDATE agency_staff_viewing_bookings
            SET status = 'cancelled',
                cancellation_reason = ?,
                updated_by = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE agency_id = ?
              AND request_id = ?
              AND status = 'confirmed'
        """, (
            reason,
            staff["staff_id"],
            agency_id,
            request_id,
        ))

        record_event(
            conn, agency_id, request_id,
            staff["staff_id"], "cancelled",
            old_date=booking["viewing_date"],
            old_time=booking["viewing_time"],
            reason=reason,
        )

        conn.commit()

        return {
            "status": "cancelled",
            "request_id": request_id,
            "reason": reason,
        }

    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise

    except sqlite3.Error as error:
        if conn.in_transaction:
            conn.rollback()
        database_unavailable(error)

    finally:
        conn.close()


@router.get("/{request_id}/history")
def booking_history(
    request_id: str,
    staff=Depends(staff_identity),
):
    request_id = clean_id(request_id)
    conn = store.get_connection()

    try:
        initialize_tables(conn)
        verify_request(
            conn, staff["agency_id"], request_id
        )

        rows = conn.execute("""
            SELECT
                action,
                staff_id,
                old_date,
                old_time,
                new_date,
                new_time,
                reason,
                created_at
            FROM agency_staff_booking_events
            WHERE agency_id = ?
              AND request_id = ?
            ORDER BY event_id DESC
        """, (
            staff["agency_id"],
            request_id,
        )).fetchall()

        return {
            "request_id": request_id,
            "events": [dict(row) for row in rows],
        }

    except sqlite3.Error as error:
        database_unavailable(error)

    finally:
        conn.close()
