
"""
ANVARO AI - AUTHENTICATED STAFF PORTAL

Staff-only, read-only agency overview.

Uses the existing HttpOnly staff session.
Does not accept or expose agency API keys.

Reads:
- Existing customer viewing requests
- Existing agency CRM leads
- Existing viewing-to-CRM associations

Does not modify existing business records.
"""

import sqlite3

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from app import conversation_store
from app.database import get_connection
from app.agency_staff_auth_api import staff_identity


router = APIRouter(
    prefix="/v1/agency/staff",
    tags=["Anvaro AI Staff Portal"],
)


def database_error(error):
    # Keep SQL details out of browser responses.
    raise HTTPException(
        status_code=503,
        detail=(
            "Agency dashboard data is unavailable. "
            "Check the backend logs."
        ),
    ) from error


@router.get("/overview")
def staff_overview(
    staff=Depends(staff_identity),
):
    """
    Return data belonging to the authenticated
    staff member's agency only.

    Agency identity always comes from the server
    session, never from a URL or user-supplied ID.
    """

    agency_id = staff["agency_id"]

    # ======================================
    # CUSTOMER VIEWING REQUESTS
    # ======================================

    conn = conversation_store.get_connection()

    try:
        viewing_total = conn.execute("""
            SELECT COUNT(*)
            FROM browser_viewing_requests
            WHERE agency_id = ?
        """, (agency_id,)).fetchone()[0]

        awaiting_contact = conn.execute("""
            SELECT COUNT(*)
            FROM browser_viewing_requests
            WHERE agency_id = ?
              AND status = 'requested'
        """, (agency_id,)).fetchone()[0]

        viewing_rows = conn.execute("""
            SELECT
                request_id,
                property_id,
                status,
                created_at
            FROM browser_viewing_requests
            WHERE agency_id = ?
            ORDER BY created_at DESC, request_id DESC
            LIMIT 15
        """, (agency_id,)).fetchall()

        linked_total = conn.execute("""
            SELECT COUNT(*)
            FROM agency_viewing_crm_links
            WHERE agency_id = ?
        """, (agency_id,)).fetchone()[0]

        linked_rows = conn.execute("""
            SELECT
                l.request_id,
                l.lead_id,
                v.property_id,
                v.status AS viewing_status,
                l.created_at AS linked_at
            FROM agency_viewing_crm_links l
            INNER JOIN browser_viewing_requests v
              ON v.request_id = l.request_id
             AND v.agency_id = l.agency_id
            WHERE l.agency_id = ?
            ORDER BY l.created_at DESC, l.request_id DESC
            LIMIT 15
        """, (agency_id,)).fetchall()

    except sqlite3.Error as error:
        database_error(error)

    finally:
        conn.close()

    # ======================================
    # EXISTING AGENCY CRM DATABASE
    # ======================================

    conn = get_connection()

    try:
        lead_total = conn.execute("""
            SELECT COUNT(*)
            FROM agency_leads
            WHERE agency_id = ?
        """, (agency_id,)).fetchone()[0]

        new_leads = conn.execute("""
            SELECT COUNT(*)
            FROM agency_leads
            WHERE agency_id = ?
              AND status = 'new'
        """, (agency_id,)).fetchone()[0]

        lead_rows = conn.execute("""
            SELECT
                lead_id,
                property_id,
                status,
                created_at
            FROM agency_leads
            WHERE agency_id = ?
            ORDER BY created_at DESC, lead_id DESC
            LIMIT 15
        """, (agency_id,)).fetchall()

    except sqlite3.Error as error:
        database_error(error)

    finally:
        conn.close()

    return {
        "authenticated": True,
        "staff": {
            "staff_id": staff["staff_id"],
            "agency_id": agency_id,
            "email": staff["email"],
            "role": staff["role"],
        },
        "summary": {
            "viewing_requests": viewing_total,
            "awaiting_contact": awaiting_contact,
            "crm_leads": lead_total,
            "new_leads": new_leads,
            "linked_enquiries": linked_total,
        },
        "viewing_requests": [
            dict(row) for row in viewing_rows
        ],
        "crm_leads": [
            dict(row) for row in lead_rows
        ],
        "linked_enquiries": [
            dict(row) for row in linked_rows
        ],
    }
