
"""
ANVARO AI - STAFF VIEWING MANAGEMENT

A secure, staff-session-based viewing API.

Allows:
- Viewing requests for the signed-in agency
- Marking a new viewing request as contacted

Does not require an agency API key in the browser.
Does not change confirmed bookings or CRM records.
"""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from app import conversation_store
from app.agency_staff_auth_api import (
    staff_identity,
    browser_write_protection,
)


router = APIRouter(
    prefix="/v1/agency/staff/viewings",
    tags=["Anvaro AI Staff Viewing Management"],
)


@router.get("")
def list_staff_viewings(
    staff=Depends(staff_identity),
):
    agency_id = staff["agency_id"]
    conn = conversation_store.get_connection()

    try:
        rows = conn.execute("""
            SELECT
                request_id,
                customer_id,
                property_id,
                status,
                created_at
            FROM browser_viewing_requests
            WHERE agency_id = ?
            ORDER BY created_at DESC, request_id DESC
        """, (agency_id,)).fetchall()

        return {
            "agency_id": agency_id,
            "total": len(rows),
            "requests": [dict(row) for row in rows],
        }

    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="Viewing requests are unavailable.",
        ) from error

    finally:
        conn.close()


@router.patch(
    "/{request_id}/contact",
    dependencies=[Depends(browser_write_protection)],
)
def mark_viewing_contacted(
    request_id: str,
    staff=Depends(staff_identity),
):
    """
    Only allows:
        requested -> contacted

    The agency is determined by the staff session.
    An agency cannot update another agency's records.
    """

    request_id = request_id.strip()

    if not request_id or len(request_id) > 100:
        raise HTTPException(
            status_code=422,
            detail="Invalid viewing request reference.",
        )

    agency_id = staff["agency_id"]

    conn = conversation_store.get_connection()

    try:
        with conn:
            cursor = conn.execute("""
                UPDATE browser_viewing_requests
                SET status = 'contacted'
                WHERE agency_id = ?
                  AND request_id = ?
                  AND status = 'requested'
            """, (
                agency_id,
                request_id,
            ))

        if cursor.rowcount == 1:
            return {
                "status": "updated",
                "request_id": request_id,
                "viewing_status": "contacted",
                "message": "Viewing request marked as contacted.",
            }

        row = conn.execute("""
            SELECT status
            FROM browser_viewing_requests
            WHERE agency_id = ?
              AND request_id = ?
        """, (
            agency_id,
            request_id,
        )).fetchone()

        if row is None:
            raise HTTPException(
                status_code=404,
                detail="Viewing request not found.",
            )

        raise HTTPException(
            status_code=409,
            detail=(
                "Only requests currently at the "
                "'requested' stage can be marked as contacted."
            ),
        )

    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="Unable to update viewing request.",
        ) from error

    finally:
        conn.close()
