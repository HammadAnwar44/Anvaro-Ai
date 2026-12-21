
"""
ANVARO AI - AUTHENTICATED AGENCY CRM API

Connects existing CRMService to FastAPI.

Endpoints:
- GET /v1/agency/crm/summary
- GET /v1/agency/crm/leads
- PATCH /v1/agency/crm/leads/{lead_id}
- GET /v1/agency/crm/leads/{lead_id}/history

Preserves existing agency API-key authentication
and CRM business rules.
"""

import sqlite3
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from pydantic import BaseModel

from app.crm_management import CRMService

from app.agency_operations import (
    AgencyPermissionError,
)


# ==========================================
# 1. REQUEST MODEL
# ==========================================

class LeadStatusUpdate(BaseModel):

    status: Literal[
        "new",
        "contacted",
        "qualified",
        "viewing_scheduled",
        "converted",
        "lost",
    ]


# ==========================================
# 2. CREATE AUTHENTICATED CRM ROUTER
# ==========================================

def create_agency_crm_router(require_agency):

    router = APIRouter(
        prefix="/v1/agency/crm",
        tags=["Agency CRM"],
    )

    # ======================================
    # 3. AUTHENTICATED CRM SERVICE
    # ======================================

    def get_crm(
        identity=Depends(require_agency),
    ):

        api_key = identity.get("api_key")
        agency_id = identity.get("agency_id")

        if not api_key or not agency_id:

            raise HTTPException(
                status_code=403,
                detail="Agency authentication required.",
            )

        try:

            crm = CRMService(api_key)

            if crm.agency_id != agency_id:

                raise HTTPException(
                    status_code=403,
                    detail="Agency access denied.",
                )

            return crm

        except AgencyPermissionError as error:

            raise HTTPException(
                status_code=403,
                detail="Agency access denied.",
            ) from error

        except sqlite3.Error as error:

            raise HTTPException(
                status_code=503,
                detail="CRM database unavailable.",
            ) from error

    # ======================================
    # 4. CRM SUMMARY
    # ======================================

    @router.get("/summary")
    def crm_summary(
        crm=Depends(get_crm),
    ):

        try:

            return crm.summary()

        except sqlite3.Error as error:

            raise HTTPException(
                status_code=503,
                detail="Unable to load CRM summary.",
            ) from error

    # ======================================
    # 5. LIST AGENCY CRM LEADS
    # ======================================

    @router.get("/leads")
    def crm_leads(
        crm=Depends(get_crm),
    ):

        try:

            leads = crm.list_leads()

            return {
                "agency_id": crm.agency_id,
                "total": len(leads),
                "leads": leads,
            }

        except sqlite3.Error as error:

            raise HTTPException(
                status_code=503,
                detail="Unable to load CRM leads.",
            ) from error

    # ======================================
    # 6. UPDATE LEAD STATUS
    # ======================================

    @router.patch("/leads/{lead_id}")
    def update_crm_lead(
        lead_id: str,
        request: LeadStatusUpdate,
        crm=Depends(get_crm),
    ):

        lead_id = lead_id.strip()

        if not lead_id:

            raise HTTPException(
                status_code=422,
                detail="Lead ID is required.",
            )

        try:

            result = crm.update_lead_status(
                lead_id,
                request.status,
            )

            if isinstance(result, dict):

                result_status = result.get("status")

                if result_status == "not_found":

                    raise HTTPException(
                        status_code=404,
                        detail="CRM lead not found.",
                    )

                if result_status in (
                    "invalid_status",
                    "invalid_transition",
                    "transition_not_allowed",
                    "conflict",
                ):

                    raise HTTPException(
                        status_code=409,
                        detail=result.get(
                            "message",
                            "CRM lead transition not allowed.",
                        ),
                    )

            return result

        except AgencyPermissionError as error:

            raise HTTPException(
                status_code=403,
                detail="Agency access denied.",
            ) from error

        except ValueError as error:

            raise HTTPException(
                status_code=409,
                detail=str(error),
            ) from error

        except sqlite3.Error as error:

            raise HTTPException(
                status_code=503,
                detail="Unable to update CRM lead.",
            ) from error

    # ======================================
    # 7. CRM LEAD HISTORY
    # ======================================

    @router.get("/leads/{lead_id}/history")
    def crm_lead_history(
        lead_id: str,
        crm=Depends(get_crm),
    ):

        lead_id = lead_id.strip()

        if not lead_id:

            raise HTTPException(
                status_code=422,
                detail="Lead ID is required.",
            )

        try:

            result = crm.lead_history(
                lead_id
            )

            if (
                isinstance(result, dict)
                and result.get("status") == "not_found"
            ):

                raise HTTPException(
                    status_code=404,
                    detail="CRM lead not found.",
                )

            return result

        except AgencyPermissionError as error:

            raise HTTPException(
                status_code=403,
                detail="Agency access denied.",
            ) from error

        except sqlite3.Error as error:

            raise HTTPException(
                status_code=503,
                detail="Unable to load CRM lead history.",
            ) from error

    return router
