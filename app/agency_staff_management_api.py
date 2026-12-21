
"""
ANVARO AI - AUTHENTICATED STAFF MANAGEMENT

Staff-session endpoints for:
- Agency CRM leads
- CRM stage updates and history
- Viewing follow-up notes

Uses existing tables and CRM transition rules.
Adds separate staff attribution records.

No agency API key is sent from the browser.
"""

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import conversation_store as store
from app.database import get_connection
from app.crm_management import (
    ALLOWED_TRANSITIONS,
    CRM_STAGES,
    initialize_crm,
)
from app.agency_staff_auth_api import (
    staff_identity,
    browser_write_protection,
)


router = APIRouter(
    prefix="/v1/agency/staff/manage",
    tags=["Anvaro AI Staff Management"],
)


class LeadUpdate(BaseModel):
    status: Literal[
        "new",
        "contacted",
        "qualified",
        "viewing_scheduled",
        "converted",
        "lost",
    ]


class FollowupRequest(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


def fail_database(error):
    raise HTTPException(
        status_code=503,
        detail="Agency data temporarily unavailable.",
    ) from error


def clean_reference(value):
    value = value.strip()

    if not value or len(value) > 100:
        raise HTTPException(
            status_code=422,
            detail="Invalid record reference.",
        )

    return value


def initialize_staff_audit(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS
        agency_staff_crm_audit (
            activity_id INTEGER PRIMARY KEY,
            agency_id TEXT NOT NULL,
            lead_id TEXT NOT NULL,
            staff_id TEXT NOT NULL,
            created_at TEXT NOT NULL
                DEFAULT CURRENT_TIMESTAMP
        )
    """)


def initialize_followups(conn):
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

    conn.execute("""
        CREATE TABLE IF NOT EXISTS
        agency_staff_followup_audit (
            note_id INTEGER PRIMARY KEY,
            agency_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            staff_id TEXT NOT NULL,
            created_at TEXT NOT NULL
                DEFAULT CURRENT_TIMESTAMP
        )
    """)


def verify_viewing(conn, agency_id, request_id):
    row = conn.execute("""
        SELECT request_id, property_id, customer_id
        FROM browser_viewing_requests
        WHERE agency_id = ?
          AND request_id = ?
    """, (agency_id, request_id)).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Viewing request not found.",
        )

    return dict(row)


# ==========================================
# CRM LEADS
# ==========================================

@router.get("/crm/leads")
def staff_crm_leads(
    staff=Depends(staff_identity),
):
    initialize_crm()
    conn = get_connection()

    try:
        rows = conn.execute("""
            SELECT
                lead_id,
                property_id,
                status,
                created_at
            FROM agency_leads
            WHERE agency_id = ?
            ORDER BY created_at DESC, lead_id DESC
        """, (staff["agency_id"],)).fetchall()

        leads = [dict(row) for row in rows]

        return {
            "agency_id": staff["agency_id"],
            "total": len(leads),
            "leads": leads,
        }

    except sqlite3.Error as error:
        fail_database(error)

    finally:
        conn.close()


# ==========================================
# CRM STAGE UPDATE
# ==========================================

@router.patch(
    "/crm/leads/{lead_id}",
    dependencies=[Depends(browser_write_protection)],
)
def staff_update_lead(
    lead_id: str,
    data: LeadUpdate,
    staff=Depends(staff_identity),
):
    lead_id = clean_reference(lead_id).upper()
    agency_id = staff["agency_id"]

    initialize_crm()
    conn = get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        lead = conn.execute("""
            SELECT status
            FROM agency_leads
            WHERE agency_id = ?
              AND lead_id = ?
        """, (agency_id, lead_id)).fetchone()

        if lead is None:
            raise HTTPException(
                status_code=404,
                detail="CRM lead not found.",
            )

        previous = lead["status"]
        new_status = data.status

        if new_status not in CRM_STAGES:
            raise HTTPException(
                status_code=422,
                detail="Invalid CRM stage.",
            )

        if previous == new_status:
            conn.rollback()
            return {
                "status": "unchanged",
                "lead_id": lead_id,
                "current_stage": previous,
            }

        allowed = ALLOWED_TRANSITIONS.get(previous, set())

        if new_status not in allowed:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot move from {previous} "
                    f"to {new_status}."
                ),
            )

        initialize_staff_audit(conn)

        conn.execute("""
            UPDATE agency_leads
            SET status = ?
            WHERE agency_id = ?
              AND lead_id = ?
        """, (
            new_status,
            agency_id,
            lead_id,
        ))

        cursor = conn.execute("""
            INSERT INTO agency_crm_activity (
                agency_id,
                lead_id,
                activity_type,
                old_status,
                new_status
            )
            VALUES (?, ?, 'status_changed', ?, ?)
        """, (
            agency_id,
            lead_id,
            previous,
            new_status,
        ))

        conn.execute("""
            INSERT INTO agency_staff_crm_audit (
                activity_id,
                agency_id,
                lead_id,
                staff_id
            )
            VALUES (?, ?, ?, ?)
        """, (
            cursor.lastrowid,
            agency_id,
            lead_id,
            staff["staff_id"],
        ))

        conn.commit()

        return {
            "status": "updated",
            "lead_id": lead_id,
            "previous_stage": previous,
            "current_stage": new_status,
        }

    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise

    except sqlite3.Error as error:
        if conn.in_transaction:
            conn.rollback()
        fail_database(error)

    finally:
        conn.close()


# ==========================================
# CRM ACTIVITY HISTORY
# ==========================================

@router.get("/crm/leads/{lead_id}/history")
def staff_lead_history(
    lead_id: str,
    staff=Depends(staff_identity),
):
    lead_id = clean_reference(lead_id).upper()
    agency_id = staff["agency_id"]

    initialize_crm()
    conn = get_connection()

    try:
        lead = conn.execute("""
            SELECT 1
            FROM agency_leads
            WHERE agency_id = ?
              AND lead_id = ?
        """, (agency_id, lead_id)).fetchone()

        if lead is None:
            raise HTTPException(
                status_code=404,
                detail="CRM lead not found.",
            )

        initialize_staff_audit(conn)
        conn.commit()

        rows = conn.execute("""
            SELECT
                a.activity_type,
                a.old_status,
                a.new_status,
                a.created_at,
                s.staff_id
            FROM agency_crm_activity a
            LEFT JOIN agency_staff_crm_audit s
              ON s.activity_id = a.activity_id
             AND s.agency_id = a.agency_id
            WHERE a.agency_id = ?
              AND a.lead_id = ?
            ORDER BY a.activity_id DESC
            LIMIT 100
        """, (agency_id, lead_id)).fetchall()

        return {
            "lead_id": lead_id,
            "activities": [dict(row) for row in rows],
        }

    except sqlite3.Error as error:
        fail_database(error)

    finally:
        conn.close()


# ==========================================
# GET VIEWING FOLLOW-UP NOTES
# ==========================================

@router.get("/viewings/{request_id}/followups")
def staff_list_followups(
    request_id: str,
    staff=Depends(staff_identity),
):
    request_id = clean_reference(request_id)
    agency_id = staff["agency_id"]

    conn = store.get_connection()

    try:
        viewing = verify_viewing(
            conn, agency_id, request_id
        )

        initialize_followups(conn)
        conn.commit()

        rows = conn.execute("""
            SELECT
                n.note_id,
                n.note,
                n.created_at,
                a.staff_id
            FROM agency_viewing_followups n
            LEFT JOIN agency_staff_followup_audit a
              ON a.note_id = n.note_id
             AND a.agency_id = n.agency_id
            WHERE n.agency_id = ?
              AND n.request_id = ?
            ORDER BY n.note_id DESC
            LIMIT 100
        """, (
            agency_id,
            request_id,
        )).fetchall()

        return {
            "request_id": request_id,
            "property_id": viewing["property_id"],
            "followups": [dict(row) for row in rows],
        }

    except sqlite3.Error as error:
        fail_database(error)

    finally:
        conn.close()


# ==========================================
# SAVE VIEWING FOLLOW-UP NOTE
# ==========================================

@router.post(
    "/viewings/{request_id}/followups",
    status_code=201,
    dependencies=[Depends(browser_write_protection)],
)
def staff_add_followup(
    request_id: str,
    data: FollowupRequest,
    staff=Depends(staff_identity),
):
    request_id = clean_reference(request_id)
    agency_id = staff["agency_id"]
    note = data.note.strip()

    if not note:
        raise HTTPException(
            status_code=422,
            detail="Follow-up note cannot be empty.",
        )

    conn = store.get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        verify_viewing(conn, agency_id, request_id)
        initialize_followups(conn)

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

        conn.execute("""
            INSERT INTO agency_staff_followup_audit (
                note_id,
                agency_id,
                request_id,
                staff_id
            )
            VALUES (?, ?, ?, ?)
        """, (
            note_id,
            agency_id,
            request_id,
            staff["staff_id"],
        ))

        conn.commit()

        return {
            "status": "saved",
            "request_id": request_id,
            "note_id": note_id,
        }

    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise

    except sqlite3.Error as error:
        if conn.in_transaction:
            conn.rollback()
        fail_database(error)

    finally:
        conn.close()
