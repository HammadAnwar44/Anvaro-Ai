
"""
ESTATE AI - VIEWING REQUEST TO CRM LEAD LINKS

Connects an existing viewing request to an
existing CRM lead for the same agency.

Features:
- Agency authentication
- Verify viewing request ownership
- Verify CRM lead ownership
- Verify matching property
- Save association to SQLite
- Prevent conflicting duplicate links
- List linked records

No new CRM leads are created.
No existing CRM statuses are changed.

Local development using fictional data.
"""

import sqlite3

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from pydantic import BaseModel, Field

from app import conversation_store as store

from app.crm_management import CRMService

from app.agency_operations import (
    AgencyPermissionError,
)


class LinkViewingLeadRequest(BaseModel):
    request_id: str = Field(
        min_length=1,
        max_length=100,
    )

    lead_id: str = Field(
        min_length=1,
        max_length=100,
    )


def create_viewing_crm_router(require_agency):

    router = APIRouter(
        prefix="/v1/agency/viewing-crm-links",
        tags=["Viewing CRM Integration"],
    )

    # ======================================
    # AUTHENTICATED AGENCY
    # ======================================

    def agency_identity(
        identity=Depends(require_agency),
    ):

        agency_id = identity.get("agency_id")
        api_key = identity.get("api_key")

        if not agency_id or not api_key:
            raise HTTPException(
                status_code=403,
                detail="Agency access denied.",
            )

        return {
            "agency_id": agency_id,
            "api_key": api_key,
        }

    # ======================================
    # INITIALISE ASSOCIATION TABLE
    # ======================================

    def initialize_links(conn):

        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_viewing_crm_links (
                    agency_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                        DEFAULT CURRENT_TIMESTAMP,

                    PRIMARY KEY (
                        agency_id,
                        request_id
                    )
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_viewing_crm_lead
                ON agency_viewing_crm_links (
                    agency_id,
                    lead_id
                )
            """)

    # ======================================
    # VERIFY EXISTING CRM LEAD
    # ======================================

    def get_existing_lead(
        identity,
        lead_id,
    ):

        try:
            crm = CRMService(
                identity["api_key"]
            )

            if crm.agency_id != identity["agency_id"]:
                raise HTTPException(
                    status_code=403,
                    detail="Agency access denied.",
                )

            leads = crm.list_leads()

        except AgencyPermissionError as error:
            raise HTTPException(
                status_code=403,
                detail="CRM access denied.",
            ) from error

        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="CRM database unavailable.",
            ) from error

        return next(
            (
                lead for lead in leads
                if lead["lead_id"] == lead_id
            ),
            None,
        )

    # ======================================
    # LINK EXISTING VIEWING AND LEAD
    # ======================================

    @router.post("", status_code=201)
    def link_viewing_to_lead(
        request: LinkViewingLeadRequest,
        identity=Depends(agency_identity),
    ):

        agency_id = identity["agency_id"]

        request_id = request.request_id.strip()
        lead_id = request.lead_id.strip().upper()

        lead = get_existing_lead(
            identity,
            lead_id,
        )

        if lead is None:
            raise HTTPException(
                status_code=404,
                detail="CRM lead not found.",
            )

        conn = store.get_connection()

        try:
            initialize_links(conn)

            viewing = conn.execute("""
                SELECT
                    request_id,
                    property_id
                FROM browser_viewing_requests
                WHERE agency_id = ?
                  AND request_id = ?
            """, (
                agency_id,
                request_id,
            )).fetchone()

            if viewing is None:
                raise HTTPException(
                    status_code=404,
                    detail="Viewing request not found.",
                )

            if (
                str(viewing["property_id"]).upper()
                != str(lead["property_id"]).upper()
            ):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Viewing request and CRM lead "
                        "refer to different properties."
                    ),
                )

            existing = conn.execute("""
                SELECT lead_id
                FROM agency_viewing_crm_links
                WHERE agency_id = ?
                  AND request_id = ?
            """, (
                agency_id,
                request_id,
            )).fetchone()

            if existing is not None:

                if existing["lead_id"] == lead_id:
                    return {
                        "status": "already_linked",
                        "request_id": request_id,
                        "lead_id": lead_id,
                    }

                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Viewing request is already linked "
                        "to another CRM lead."
                    ),
                )

            with conn:
                conn.execute("""
                    INSERT INTO agency_viewing_crm_links (
                        agency_id,
                        request_id,
                        lead_id
                    )
                    VALUES (?, ?, ?)
                """, (
                    agency_id,
                    request_id,
                    lead_id,
                ))

            return {
                "status": "linked",
                "agency_id": agency_id,
                "request_id": request_id,
                "lead_id": lead_id,
                "property_id": viewing["property_id"],
                "message": (
                    "Viewing request linked to CRM lead."
                ),
            }

        except sqlite3.IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Viewing request already linked.",
            ) from error

        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="Unable to save CRM association.",
            ) from error

        finally:
            conn.close()

    # ======================================
    # LIST LINKED RECORDS
    # ======================================

    @router.get("")
    def list_viewing_crm_links(
        identity=Depends(agency_identity),
    ):

        conn = store.get_connection()

        try:
            initialize_links(conn)

            rows = conn.execute("""
                SELECT
                    links.request_id,
                    links.lead_id,
                    viewing.property_id,
                    viewing.status AS viewing_status,
                    links.created_at AS linked_at

                FROM agency_viewing_crm_links links

                JOIN browser_viewing_requests viewing
                  ON viewing.agency_id = links.agency_id
                 AND viewing.request_id = links.request_id

                WHERE links.agency_id = ?

                ORDER BY links.created_at DESC
            """, (
                identity["agency_id"],
            )).fetchall()

            links = [
                dict(row)
                for row in rows
            ]

            return {
                "agency_id": identity["agency_id"],
                "total": len(links),
                "links": links,
            }

        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="Unable to retrieve CRM links.",
            ) from error

        finally:
            conn.close()

    return router
