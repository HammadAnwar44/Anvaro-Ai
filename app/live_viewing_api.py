
"""
ANVARO AI - LIVE AGENCY VIEWING MANAGEMENT

Features:
- Agency-scoped viewing requests
- Viewing request status updates
- Follow-up notes and history
- Automatic cancellation of active appointments
  when their viewing request is cancelled
- Booking cancellation audit event

Local development MVP using fictional data.
"""

import sqlite3
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from pydantic import BaseModel, Field

from app import conversation_store as store


class UpdateViewingStatus(BaseModel):
    status: Literal[
        "requested",
        "contacted",
        "cancelled",
    ]


class CreateFollowupNote(BaseModel):
    note: str = Field(
        min_length=1,
        max_length=1000,
    )


def create_live_viewing_router(require_agency):

    router = APIRouter(
        prefix="/v1/agency/viewing-requests",
        tags=["Agency Viewing Management"],
    )

    def agency_identity(
        identity=Depends(require_agency),
    ):
        agency_id = identity.get("agency_id")

        if not agency_id:
            raise HTTPException(
                status_code=403,
                detail="Agency identity unavailable.",
            )

        return agency_id

    def connection():
        return store.get_connection()

    def table_exists(conn, table_name):
        row = conn.execute("""
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
              AND name = ?
        """, (table_name,)).fetchone()

        return row is not None

    def verify_requests_table(conn):
        if not table_exists(
            conn,
            "browser_viewing_requests",
        ):
            raise HTTPException(
                status_code=503,
                detail="Viewing requests not initialised.",
            )

    def initialize_followups(conn):
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_viewing_followups (
                    note_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agency_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                        DEFAULT CURRENT_TIMESTAMP
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_agency_viewing_followups
                ON agency_viewing_followups (
                    agency_id,
                    request_id,
                    note_id
                )
            """)

    def verify_request(
        conn,
        agency_id,
        request_id,
    ):
        row = conn.execute("""
            SELECT
                request_id,
                agency_id,
                customer_id,
                property_id,
                status,
                created_at
            FROM browser_viewing_requests
            WHERE request_id = ?
              AND agency_id = ?
        """, (
            request_id,
            agency_id,
        )).fetchone()

        if row is None:
            raise HTTPException(
                status_code=404,
                detail="Viewing request not found.",
            )

        return dict(row)

    def cancel_active_booking(
        conn,
        agency_id,
        request_id,
    ):
        """
        Called inside the viewing-status transaction.

        Cancel an active appointment in the SAME
        transaction as the viewing-request update.

        Older installations may have no booking
        tables yet, so handle that case safely.
        """

        if not table_exists(
            conn,
            "agency_staff_viewing_bookings",
        ):
            return False

        booking = conn.execute("""
            SELECT
                viewing_date,
                viewing_time
            FROM agency_staff_viewing_bookings
            WHERE agency_id = ?
              AND request_id = ?
              AND status = 'confirmed'
        """, (
            agency_id,
            request_id,
        )).fetchone()

        if booking is None:
            return False

        reason = "Viewing request cancelled by agency"

        cursor = conn.execute("""
            UPDATE agency_staff_viewing_bookings
            SET
                status = 'cancelled',
                cancellation_reason = ?,
                updated_by = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE agency_id = ?
              AND request_id = ?
              AND status = 'confirmed'
        """, (
            reason,
            "AGENCY_API_KEY",
            agency_id,
            request_id,
        ))

        if cursor.rowcount != 1:
            raise HTTPException(
                status_code=409,
                detail="Booking changed. Retry the request.",
            )

        if table_exists(
            conn,
            "agency_staff_booking_events",
        ):
            conn.execute("""
                INSERT INTO agency_staff_booking_events (
                    agency_id,
                    request_id,
                    staff_id,
                    action,
                    old_date,
                    old_time,
                    reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                agency_id,
                request_id,
                "AGENCY_API_KEY",
                "cancelled",
                booking["viewing_date"],
                booking["viewing_time"],
                reason,
            ))

        return True

    # ======================================
    # LIST VIEWING REQUESTS
    # ======================================

    @router.get("")
    def list_viewing_requests(
        agency_id=Depends(agency_identity),
    ):
        conn = connection()

        try:
            verify_requests_table(conn)
            initialize_followups(conn)

            rows = conn.execute("""
                SELECT
                    request_id,
                    agency_id,
                    customer_id,
                    property_id,
                    status,
                    created_at
                FROM browser_viewing_requests
                WHERE agency_id = ?
                ORDER BY created_at DESC, request_id DESC
                LIMIT 100
            """, (
                agency_id,
            )).fetchall()

            counts = conn.execute("""
                SELECT
                    status,
                    COUNT(*) AS total
                FROM browser_viewing_requests
                WHERE agency_id = ?
                GROUP BY status
            """, (
                agency_id,
            )).fetchall()

            summary = {
                row["status"]: row["total"]
                for row in counts
            }

            return {
                "agency_id": agency_id,
                "total": sum(summary.values()),
                "summary": summary,
                "requests": [
                    dict(row)
                    for row in rows
                ],
            }

        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="Viewing data unavailable.",
            ) from error

        finally:
            conn.close()

    # ======================================
    # UPDATE VIEWING REQUEST STATUS
    # ======================================

    @router.patch("/{request_id}")
    def update_viewing_request(
        request_id: str,
        request: UpdateViewingStatus,
        agency_id=Depends(agency_identity),
    ):
        request_id = request_id.strip()

        if not request_id or len(request_id) > 100:
            raise HTTPException(
                status_code=422,
                detail="Invalid viewing reference.",
            )

        conn = connection()

        try:
            verify_requests_table(conn)

            # Serialise concurrent booking/status changes.
            conn.execute("BEGIN IMMEDIATE")

            existing = verify_request(
                conn,
                agency_id,
                request_id,
            )

            previous = existing["status"]

            if previous not in (
                "requested",
                "contacted",
                "cancelled",
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Status cannot be changed here.",
                )

            if (
                previous == "cancelled"
                and request.status != "cancelled"
            ):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Cancelled requests cannot be reopened."
                    ),
                )

            booking_cancelled = False

            if request.status == "cancelled":
                booking_cancelled = cancel_active_booking(
                    conn,
                    agency_id,
                    request_id,
                )

            conn.execute("""
                UPDATE browser_viewing_requests
                SET status = ?
                WHERE request_id = ?
                  AND agency_id = ?
            """, (
                request.status,
                request_id,
                agency_id,
            ))

            conn.commit()

            return {
                "request_id": request_id,
                "previous_status": previous,
                "status": request.status,
                "booking_cancelled": booking_cancelled,
                "message": "Viewing request updated.",
            }

        except HTTPException:
            if conn.in_transaction:
                conn.rollback()
            raise

        except sqlite3.Error as error:
            if conn.in_transaction:
                conn.rollback()

            raise HTTPException(
                status_code=503,
                detail="Unable to update viewing request.",
            ) from error

        finally:
            conn.close()

    # ======================================
    # GET FOLLOW-UP HISTORY
    # ======================================

    @router.get("/{request_id}/followups")
    def list_followups(
        request_id: str,
        agency_id=Depends(agency_identity),
    ):
        conn = connection()

        try:
            verify_requests_table(conn)

            viewing = verify_request(
                conn,
                agency_id,
                request_id,
            )

            initialize_followups(conn)

            rows = conn.execute("""
                SELECT
                    note_id,
                    note,
                    created_at
                FROM agency_viewing_followups
                WHERE agency_id = ?
                  AND request_id = ?
                ORDER BY note_id DESC
                LIMIT 100
            """, (
                agency_id,
                request_id,
            )).fetchall()

            return {
                "request_id": request_id,
                "property_id": viewing["property_id"],
                "customer_id": viewing["customer_id"],
                "followups": [
                    dict(row)
                    for row in rows
                ],
            }

        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="Unable to retrieve follow-ups.",
            ) from error

        finally:
            conn.close()

    # ======================================
    # SAVE FOLLOW-UP NOTE
    # ======================================

    @router.post(
        "/{request_id}/followups",
        status_code=201,
    )
    def add_followup(
        request_id: str,
        request: CreateFollowupNote,
        agency_id=Depends(agency_identity),
    ):
        note = request.note.strip()

        if not note:
            raise HTTPException(
                status_code=422,
                detail="Follow-up note cannot be empty.",
            )

        conn = connection()

        try:
            verify_requests_table(conn)
            initialize_followups(conn)

            with conn:
                verify_request(
                    conn,
                    agency_id,
                    request_id,
                )

                cursor = conn.execute("""
                    INSERT INTO agency_viewing_followups (
                        agency_id,
                        request_id,
                        note
                    )
                    VALUES (?, ?, ?)
                """, (
                    agency_id,
                    request_id,
                    note,
                ))

                note_id = cursor.lastrowid

            return {
                "status": "saved",
                "request_id": request_id,
                "note_id": note_id,
                "message": "Follow-up note saved.",
            }

        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="Unable to save follow-up.",
            ) from error

        finally:
            conn.close()

    return router
