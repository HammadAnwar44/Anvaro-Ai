
"""
AI ESTATE AGENT
BROWSER CUSTOMER API

Features:
- Customer registration and login
- Server-side browser sessions
- HttpOnly session cookies
- Session expiry and logout
- Authenticated OpenAI chat
- Agency-scoped property listings
- Customer viewing requests saved to SQLite

Viewing requests are NOT confirmed bookings.

Development MVP using fictional property records.
"""

# Anvaro inventory v1
from app import agency_publication as _anvaro_stock

import hashlib
import os
import secrets
import sqlite3
import uuid

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
)

from pydantic import BaseModel, Field

from app import conversation_store as store
from app import customer_accounts
from app import customer_auth_api

from app.agency_auth import (
    list_authenticated_properties,
)

from app.chat_api import (
    ChatRequest,
    ChatResponse,
    chat,
)

from app.customer_web_api import (
    get_web_agency_identity,
)


# ==========================================
# 1. CONFIGURATION
# ==========================================

router = APIRouter(
    prefix="/v1/browser",
    tags=["Browser Customer Authentication"],
)

COOKIE_NAME = "estate_browser_session"

SESSION_SECONDS = 8 * 60 * 60

ALLOWED_ORIGINS = {
    "http://localhost:4200",
    "http://127.0.0.1:4200",
}


# ==========================================
# 2. REQUEST MODELS
# ==========================================

class BrowserViewingRequest(BaseModel):
    property_id: str = Field(
        min_length=1,
        max_length=80,
    )


# ==========================================
# 3. INITIALISE BROWSER DATABASE
# ==========================================

def initialize_browser_sessions():

    customer_accounts.initialize_customer_accounts()

    conn = store.get_connection()

    try:
        with conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                browser_customer_sessions (
                    session_hash TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_browser_expiry
                ON browser_customer_sessions (
                    expires_at
                )
            """)

    finally:
        conn.close()


# ==========================================
# 4. INITIALISE VIEWING REQUEST DATABASE
# ==========================================

def initialize_viewing_requests():

    conn = store.get_connection()

    try:
        with conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                browser_viewing_requests (
                    request_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    property_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_browser_viewing_agency
                ON browser_viewing_requests (
                    agency_id,
                    created_at
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_browser_viewing_customer
                ON browser_viewing_requests (
                    agency_id,
                    customer_id
                )
            """)

    finally:
        conn.close()


# ==========================================
# 5. HASH SESSION TOKEN
# ==========================================

def _hash(token: str) -> str:

    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


# ==========================================
# 6. BROWSER REQUEST PROTECTION
# ==========================================

def _require_browser_request(
    request: Request,
    x_estate_client: str | None = Header(
        default=None,
        alias="X-Estate-Client",
    ),
):

    if x_estate_client != "estate-angular":

        raise HTTPException(
            status_code=403,
            detail="Browser request header required.",
        )

    origin = request.headers.get("origin")

    if (
        origin is not None
        and origin not in ALLOWED_ORIGINS
    ):

        raise HTTPException(
            status_code=403,
            detail="Origin not allowed.",
        )


# ==========================================
# 7. COOKIE MANAGEMENT
# ==========================================

def _set_cookie(
    response: Response,
    token: str,
):

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=(
            os.getenv(
                "WEB_COOKIE_SECURE",
                "0",
            ).strip() == "1"
        ),
        samesite="lax",
        path="/v1/browser",
        max_age=SESSION_SECONDS,
    )


def _clear_cookie(response: Response):

    response.delete_cookie(
        key=COOKIE_NAME,
        path="/v1/browser",
        samesite="lax",
    )


# ==========================================
# 8. CREATE BROWSER SESSION
# ==========================================

def _create_session(
    agency_id: str,
    customer_id: str,
    response: Response,
):

    initialize_browser_sessions()

    token = secrets.token_urlsafe(32)

    expires = (
        store.now_seconds()
        + SESSION_SECONDS
    )

    conn = store.get_connection()

    try:
        with conn:

            conn.execute("""
                DELETE FROM browser_customer_sessions
                WHERE expires_at <= ?
            """, (
                store.now_seconds(),
            ))

            conn.execute("""
                DELETE FROM browser_customer_sessions
                WHERE agency_id = ?
                  AND customer_id = ?
            """, (
                agency_id,
                customer_id,
            ))

            conn.execute("""
                INSERT INTO browser_customer_sessions (
                    session_hash,
                    agency_id,
                    customer_id,
                    expires_at
                )
                VALUES (?, ?, ?, ?)
            """, (
                _hash(token),
                agency_id,
                customer_id,
                expires,
            ))

    finally:
        conn.close()

    _set_cookie(
        response,
        token,
    )


# ==========================================
# 9. CHECK BROWSER SESSION
# ==========================================

def browser_identity(request: Request):

    token = request.cookies.get(
        COOKIE_NAME
    )

    if not token or len(token) > 256:

        raise HTTPException(
            status_code=401,
            detail="Sign in required.",
        )

    initialize_browser_sessions()

    conn = store.get_connection()

    try:

        row = conn.execute("""
            SELECT
                s.agency_id,
                s.customer_id

            FROM browser_customer_sessions s

            JOIN agency_demo_customers c
              ON c.agency_id = s.agency_id
             AND c.customer_id = s.customer_id

            WHERE s.session_hash = ?
              AND s.expires_at > ?
              AND c.revoked_at IS NULL
        """, (
            _hash(token),
            store.now_seconds(),
        )).fetchone()

    finally:
        conn.close()

    if row is None:

        raise HTTPException(
            status_code=401,
            detail="Session expired. Sign in again.",
        )

    agency = get_web_agency_identity()

    if row["agency_id"] != agency["agency_id"]:

        raise HTTPException(
            status_code=401,
            detail="Session invalid.",
        )

    return {
        "agency_id": row["agency_id"],
        "customer_id": row["customer_id"],
        "key": agency["key"],
    }


# ==========================================
# 10. CUSTOMER REGISTRATION
# ==========================================

@router.post(
    "/register",
    status_code=201,
    dependencies=[
        Depends(_require_browser_request)
    ],
)
def browser_register(
    request: customer_auth_api.RegisterRequest,
):

    agency = get_web_agency_identity()

    return customer_auth_api.register(
        request=request,
        identity=agency,
    )


# ==========================================
# 11. CUSTOMER LOGIN
# ==========================================

@router.post(
    "/login",
    dependencies=[
        Depends(_require_browser_request)
    ],
)
def browser_login(
    request: customer_auth_api.LoginRequest,
    response: Response,
):

    agency = get_web_agency_identity()

    result = customer_auth_api.login(
        request=request,
        identity=agency,
    )

    _create_session(
        agency["agency_id"],
        result["customer_id"],
        response,
    )

    # Never return the customer API token.

    return {
        "status": "authenticated",
        "customer_id": result["customer_id"],
    }


# ==========================================
# 12. CURRENT CUSTOMER
# ==========================================

@router.get("/me")
def browser_me(
    identity=Depends(browser_identity),
):

    return {
        "authenticated": True,
        "customer_id": identity["customer_id"],
    }


# ==========================================
# 13. CUSTOMER LOGOUT
# ==========================================

@router.post(
    "/logout",
    dependencies=[
        Depends(_require_browser_request)
    ],
)
def browser_logout(
    request: Request,
    response: Response,
):

    token = request.cookies.get(
        COOKIE_NAME
    )

    if token:

        initialize_browser_sessions()

        conn = store.get_connection()

        try:
            with conn:

                conn.execute("""
                    DELETE FROM browser_customer_sessions
                    WHERE session_hash = ?
                """, (
                    _hash(token),
                ))

        finally:
            conn.close()

    _clear_cookie(response)

    return {
        "status": "logged_out",
    }


# ==========================================
# 14. AUTHENTICATED AI CHAT
# ==========================================

@router.post(
    "/chat",
    response_model=ChatResponse,
    dependencies=[
        Depends(_require_browser_request)
    ],
)
def browser_chat(
    request: ChatRequest,
    identity=Depends(browser_identity),
):

    return chat(
        request=request,
        identity=identity,
    )


# ==========================================
# 15. AUTHENTICATED PROPERTY LISTINGS
# ==========================================

@router.get(
    "/properties",
    dependencies=[
        Depends(_require_browser_request)
    ],
)
def browser_properties(
    identity=Depends(browser_identity),
):

    result = _anvaro_stock.inventory(list_authenticated_properties(
        identity["key"]
    ), pictures=True)

    if (
        result.get("status") != "success"
        or result.get("agency_id")
        != identity["agency_id"]
    ):

        raise HTTPException(
            status_code=403,
            detail="Property access denied.",
        )

    return {
        "agency_id": identity["agency_id"],
        "properties": result.get(
            "properties",
            []
        ),
    }


# ==========================================
# 16. CUSTOMER VIEWING REQUESTS
# ==========================================

@router.post(
    "/viewing-requests",
    status_code=201,
    dependencies=[
        Depends(_require_browser_request)
    ],
)
def create_browser_viewing_request(
    request: BrowserViewingRequest,
    identity=Depends(browser_identity),
):
    """
    Save a customer viewing enquiry.

    This creates a REQUEST, not a confirmed
    calendar reservation or booking.

    The customer and agency are taken from
    the authenticated browser session.
    """

    property_id = request.property_id.strip()

    if not property_id:

        raise HTTPException(
            status_code=422,
            detail="Property ID is required.",
        )

    # Validate that the property belongs
    # to the authenticated agency.

    result = _anvaro_stock.inventory(list_authenticated_properties(
        identity["key"]
    ))

    if (
        result.get("status") != "success"
        or result.get("agency_id")
        != identity["agency_id"]
    ):

        raise HTTPException(
            status_code=403,
            detail="Property access denied.",
        )

    properties = result.get(
        "properties",
        []
    )

    matched = next(
        (
            item
            for item in properties
            if str(
                item.get("property_id", "")
            ).upper() == property_id.upper()
        ),
        None,
    )

    if matched is None:

        raise HTTPException(
            status_code=404,
            detail="Property not found.",
        )

    initialize_viewing_requests()

    request_id = (
        "VR-" + uuid.uuid4().hex[:16]
    )

    conn = store.get_connection()

    try:

        with conn:

            _anvaro_stock.check_viewing(conn,identity["agency_id"],str(matched["property_id"]))
            conn.execute("""
                INSERT INTO browser_viewing_requests (
                    request_id,
                    agency_id,
                    customer_id,
                    property_id,
                    status,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                request_id,
                identity["agency_id"],
                identity["customer_id"],
                str(matched["property_id"]),
                "requested",
                store.now_seconds(),
            ))

    except sqlite3.Error as error:

        raise HTTPException(
            status_code=503,
            detail="Unable to save viewing request.",
        ) from error

    finally:
        conn.close()

    return {
        "status": "requested",
        "request_id": request_id,
        "property_id": matched["property_id"],
        "message": (
            "Your viewing request has been received. "
            "An estate agent must confirm availability."
        ),
    }

    
@router.get("/listing-photos/{photo_id}",dependencies=[Depends(_require_browser_request)],
            response_class=Response)
def anvaro_customer_image(photo_id: str, size: str="thumb", identity=Depends(browser_identity)):
    result = _anvaro_stock.inventory(list_authenticated_properties(identity["key"]))
    if result.get("status")!="success" or result.get("agency_id")!=identity["agency_id"]:
        raise HTTPException(403,"Property access denied.")
    refs={str(p["property_id"]) for p in result.get("properties",[]) if p.get("property_id") is not None}
    return _anvaro_stock.customer_photo(identity["agency_id"],photo_id,size,refs)
