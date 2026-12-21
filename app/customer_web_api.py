
"""
AI ESTATE AGENT - CUSTOMER WEB GATEWAY

A server-side gateway for the Angular frontend.

The browser provides a customer token.
The agency API key is NEVER sent to the browser.

This module reuses:
- Existing agency authentication
- Existing customer token validation
- Existing OpenAI chat
- Existing SQLite conversation memory
- Existing RAG and area intelligence

LOCAL DEVELOPMENT ONLY.

Before public launch:
- Add customer login with HttpOnly sessions
- Implement CSRF protection where required
- Add per-customer rate limiting
- Add production monitoring
- Review permissions and data retention
"""

import os

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
)

from app import customer_sessions

from app.chat_api import (
    ChatRequest,
    ChatResponse,
    chat,
)

from app.agency_auth import authenticate_agency


router = APIRouter(
    prefix="/v1/web",
    tags=["Customer Web Chat"],
)


# ==========================================
# 1. GET SERVER-SIDE AGENCY KEY
# ==========================================

def get_web_agency_identity():

    agency_key = os.getenv(
        "WEB_AGENCY_KEY",
        "",
    ).strip()

    if not agency_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "Web gateway is not configured."
            ),
        )

    agency_id = authenticate_agency(
        agency_key
    )

    if not agency_id:
        raise HTTPException(
            status_code=503,
            detail=(
                "Web gateway agency access "
                "is unavailable."
            ),
        )

    return {
        "agency_id": agency_id,
        "key": agency_key,
    }


# ==========================================
# 2. AUTHENTICATE CUSTOMER
# ==========================================

def require_web_customer(
    x_customer_token: str | None = Header(
        default=None,
        alias="X-Customer-Token",
    ),
):

    if not x_customer_token:
        raise HTTPException(
            status_code=401,
            detail=(
                "Customer authentication required."
            ),
        )

    if len(x_customer_token) > 512:
        raise HTTPException(
            status_code=401,
            detail="Invalid customer token.",
        )

    agency = get_web_agency_identity()

    customer_sessions.initialize_customer_sessions()

    customer_id = (
        customer_sessions.authenticate_customer(
            agency["agency_id"],
            x_customer_token,
        )
    )

    if not customer_id:
        raise HTTPException(
            status_code=401,
            detail="Invalid customer token.",
        )

    return {
        "agency_id": agency["agency_id"],
        "customer_id": customer_id,
        "key": agency["key"],
    }


# ==========================================
# 3. CUSTOMER WEB CHAT
# ==========================================

@router.post(
    "/chat",
    response_model=ChatResponse,
)
def web_chat(
    request: ChatRequest,
    identity=Depends(require_web_customer),
):
    """
    Reuse the existing chatbot without
    exposing the agency key to Angular.

    Conversation ownership is still checked
    by the existing chat implementation.
    """

    return chat(
        request=request,
        identity=identity,
    )


# ==========================================
# 4. CUSTOMER WEB SESSION DELETION
# ==========================================

@router.delete(
    "/chat/sessions/{session_id}",
)
def delete_web_chat_session(
    session_id: str,
    identity=Depends(require_web_customer),
):

    if (
        len(session_id) != 32
        or any(
            char not in "0123456789abcdef"
            for char in session_id
        )
    ):
        raise HTTPException(
            status_code=422,
            detail="Invalid session ID.",
        )

    deleted = (
        customer_sessions.delete_owned_session(
            identity["agency_id"],
            identity["customer_id"],
            session_id,
        )
    )

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    return {
        "status": "deleted",
        "message": "Conversation deleted.",
    }
