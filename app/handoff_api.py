
"""
AI ESTATE AGENT - HUMAN HANDOFF API

Endpoints:

POST  /v1/handoffs
GET   /v1/handoffs/mine
GET   /v1/handoffs
PATCH /v1/handoffs/{handoff_id}

Customer requests require:
- Valid agency bearer key
- Valid customer token
- Explicit consent

Agency review uses the agency bearer key.

No email, SMS, WhatsApp message or
staff notification is sent by this module.
"""

from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from pydantic import BaseModel, Field

from app import conversation_store as store
from app import customer_sessions

from app.chat_api import (
    require_chat_agency,
    require_customer,
    get_agency_inventory,
)

from app import handoff_management as handoffs


# ==========================================
# 1. ROUTER
# ==========================================

router = APIRouter(
    prefix="/v1/handoffs",
    tags=["Human Handoff"],
)


# ==========================================
# 2. REQUEST MODELS
# ==========================================

class HandoffRequest(BaseModel):

    reason: Literal[
        "speak_to_agent",
        "negotiation",
        "complaint",
        "other",
    ]

    message: str = Field(
        min_length=5,
        max_length=2000,
    )

    property_id: str | None = Field(
        default=None,
        max_length=64,
    )

    session_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{32}$",
    )

    consent_to_share: bool


class HandoffUpdate(BaseModel):

    status: Literal[
        "open",
        "in_progress",
        "resolved",
    ]

    staff_note: str = Field(
        default="",
        max_length=2000,
    )


# ==========================================
# 3. CUSTOMER REQUESTS HANDOFF
# ==========================================

@router.post(
    "",
    status_code=201,
)
def request_handoff(
    request: HandoffRequest,
    identity=Depends(require_customer),
):

    # Explicit customer consent is required.

    if not request.consent_to_share:

        raise HTTPException(
            status_code=422,
            detail=(
                "Consent required to share "
                "enquiry with agency staff."
            ),
        )

    if not request.message.strip():

        raise HTTPException(
            status_code=422,
            detail="Message must not be blank.",
        )

    # Validate property ownership.

    property_id = (
        request.property_id.upper().strip()
        if request.property_id
        else None
    )

    if property_id:

        inventory = get_agency_inventory(
            identity
        )

        valid_ids = {
            str(
                property_item.get(
                    "property_id",
                    "",
                )
            ).upper()
            for property_item in inventory
        }

        if property_id not in valid_ids:

            raise HTTPException(
                status_code=404,
                detail=(
                    "Property not found "
                    "for this agency."
                ),
            )

    # Optionally attach recent conversation
    # context from the same customer.

    context = []

    if request.session_id:

        try:

            session = (
                customer_sessions.read_owned_session(
                    identity["agency_id"],
                    identity["customer_id"],
                    request.session_id,
                )
            )

        except store.SessionNotFound:

            raise HTTPException(
                status_code=404,
                detail="Conversation not found.",
            )

        context = [
            {
                "role": item["role"],
                "content": str(
                    item["content"]
                )[:1000],
            }
            for item in session["history"][-6:]
            if item.get("role") in {
                "user",
                "assistant",
            }
        ]

    # Create real SQLite record.
    # This is not a simulated database write.

    item = handoffs.create_handoff(
        identity["agency_id"],
        identity["customer_id"],
        request.reason,
        request.message.strip(),
        property_id=property_id,
        context=context,
    )

    return {
        "status": "submitted",
        "handoff_id": item["handoff_id"],
        "message": (
            "Request saved for agency staff "
            "review; no notification was sent."
        ),
    }


# ==========================================
# 4. CUSTOMER VIEWS OWN REQUESTS
# ==========================================

@router.get("/mine")
def my_handoffs(
    identity=Depends(require_customer),
):

    items = handoffs.list_handoffs(
        identity["agency_id"]
    )

    customer_items = [
        {
            "handoff_id": item["handoff_id"],
            "property_id": item["property_id"],
            "reason": item["reason"],
            "status": item["status"],
            "created_at": item["created_at"],
        }
        for item in items
        if item["customer_id"]
        == identity["customer_id"]
    ]

    return {
        "handoffs": customer_items,
    }


# ==========================================
# 5. AGENCY VIEWS REQUESTS
# ==========================================

@router.get("")
def agency_handoffs(

    status: Literal[
        "open",
        "in_progress",
        "resolved",
    ] | None = None,

    identity=Depends(require_chat_agency),
):

    items = handoffs.list_handoffs(
        identity["agency_id"],
        status=status,
    )

    return {
        "handoffs": items,
    }


# ==========================================
# 6. AGENCY UPDATES REQUEST
# ==========================================

@router.patch("/{handoff_id}")
def agency_update(
    handoff_id: str,
    request: HandoffUpdate,
    identity=Depends(require_chat_agency),
):

    updated = handoffs.update_handoff(
        identity["agency_id"],
        handoff_id,
        request.status,
        request.staff_note,
    )

    if not updated:

        raise HTTPException(
            status_code=404,
            detail="Handoff not found.",
        )

    return handoffs.get_handoff(
        identity["agency_id"],
        handoff_id,
    )
