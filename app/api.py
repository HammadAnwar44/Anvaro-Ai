
"""
AI ESTATE AGENT - MAIN FASTAPI APPLICATION

Features:
- Agency authentication
- Property listings
- Agency dashboard
- OpenAI chat
- Customer registration and login
- Account recovery
- Property document retrieval
- Human handoff
- Customer web gateway
- Browser-session authentication
- HTTP security headers

Local development MVP.
"""

import sqlite3

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    status,
)

from fastapi.middleware.cors import (
    CORSMiddleware,
)

from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from app.agency_auth import (
    authenticate_agency,
    list_authenticated_properties,
)

from app.agency_dashboard import (
    AgencyDashboard,
)

from app.agency_operations import (
    AgencyPermissionError,
)

from app.security_controls import (
    SecurityHeadersMiddleware,
)


# ==========================================
# 1. CREATE APPLICATION
# ==========================================

app = FastAPI(
    title="AI Estate Agent API",
    description=(
        "Local AI-powered estate agency "
        "backend and customer web gateway."
    ),
    version="0.1.0",
)


# ==========================================
# 2. SECURITY MIDDLEWARE
# ==========================================

app.add_middleware(
    SecurityHeadersMiddleware
)


# ==========================================
# 3. LOCAL ANGULAR CORS
# ==========================================

class LocalAngularCORS:
    """Allow session cookies only on staff routes for the local Angular UI."""

    def __init__(self, app):
        origins = [
            "http://localhost:4200",
            "http://127.0.0.1:4200",
        ]
        methods = ["GET", "POST", "DELETE", "OPTIONS"]
        headers = ["Content-Type", "X-Customer-Token", "X-Estate-Client"]

        self.standard = CORSMiddleware(
            app,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=methods,
            allow_headers=headers,
        )
        self.staff = CORSMiddleware(
            app,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=[*methods, "PATCH"],
            allow_headers=[*headers, "X-Anvaro-Client"],
        )

    async def __call__(self, scope, receive, send):
        is_staff = (
            scope["type"] == "http"
            and scope["path"].startswith("/v1/agency/staff/")
        )
        middleware = self.staff if is_staff else self.standard
        await middleware(scope, receive, send)


app.add_middleware(LocalAngularCORS)


bearer_scheme = HTTPBearer(
    auto_error=False
)


# ==========================================
# 4. AGENCY AUTHENTICATION
# ==========================================

def require_agency(
    credentials: HTTPAuthorizationCredentials | None
    = Depends(bearer_scheme),
):

    if credentials is None:

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    agency_id = authenticate_agency(
        credentials.credentials
    )

    if agency_id is None:

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked access key.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    return {
        "agency_id": agency_id,
        "api_key": credentials.credentials,
    }


# ==========================================
# 5. HEALTH CHECK
# ==========================================

@app.get(
    "/health",
    tags=["Health"],
)
def health():

    return {
        "status": "ok",
        "service": "ai-estate-agent",
        "version": "0.1.0",
    }


# ==========================================
# 6. AGENCY DETAILS
# ==========================================

@app.get(
    "/v1/agency/me",
    tags=["Agency"],
)
def get_current_agency(
    identity=Depends(require_agency),
):

    return {
        "status": "authenticated",
        "agency_id": identity["agency_id"],
    }


# ==========================================
# 7. PROPERTY LISTINGS
# ==========================================

@app.get(
    "/v1/properties",
    tags=["Properties"],
)
def get_properties(
    identity=Depends(require_agency),
):

    result = list_authenticated_properties(
        identity["api_key"]
    )

    if (
        result.get("status") != "success"
        or result.get("agency_id")
        != identity["agency_id"]
    ):

        raise HTTPException(
            status_code=401,
            detail="Agency access denied.",
        )

    properties = result.get(
        "properties",
        [],
    )

    return {
        "agency_id": identity["agency_id"],
        "count": len(properties),
        "properties": properties,
    }


# ==========================================
# 8. INDIVIDUAL PROPERTY
# ==========================================

@app.get(
    "/v1/properties/{property_id}",
    tags=["Properties"],
)
def get_property(
    property_id: str,
    identity=Depends(require_agency),
):

    result = list_authenticated_properties(
        identity["api_key"]
    )

    if (
        result.get("status") != "success"
        or result.get("agency_id")
        != identity["agency_id"]
    ):

        raise HTTPException(
            status_code=401,
            detail="Agency access denied.",
        )

    for property_item in result.get(
        "properties",
        [],
    ):

        if (
            str(
                property_item.get(
                    "property_id",
                    "",
                )
            ).upper()
            == property_id.upper()
        ):

            return {
                "agency_id": identity["agency_id"],
                "property": property_item,
            }

    raise HTTPException(
        status_code=404,
        detail="Property not found.",
    )


# ==========================================
# 9. AGENCY DASHBOARD
# ==========================================

@app.get(
    "/v1/dashboard",
    tags=["Dashboard"],
)
def get_dashboard(
    identity=Depends(require_agency),
):

    try:

        dashboard = AgencyDashboard(
            identity["api_key"]
        )

        return dashboard.get_report()

    except AgencyPermissionError:

        raise HTTPException(
            status_code=401,
            detail="Agency access denied.",
        )

    except (
        RuntimeError,
        sqlite3.Error,
    ):

        raise HTTPException(
            status_code=503,
            detail="Dashboard unavailable.",
        )


# ==========================================
# 10. REGISTER EXISTING ROUTERS
# ==========================================

from app.chat_api import router as chat_router

app.include_router(chat_router)


from app.customer_auth_api import (
    router as customer_auth_router,
)

app.include_router(customer_auth_router)


from app.account_recovery_api import (
    router as recovery_router,
)

app.include_router(recovery_router)


from app.property_document_api import (
    router as property_document_router,
)

app.include_router(property_document_router)


from app.handoff_api import (
    router as handoff_router,
)

app.include_router(handoff_router)


from app.customer_web_api import (
    router as customer_web_router,
)

app.include_router(customer_web_router)


# ==========================================
# 11. NEW BROWSER AUTHENTICATION ROUTER
# ==========================================

from app.browser_auth_api import (
    router as browser_auth_router,
)

app.include_router(browser_auth_router)

# Estate AI - Live agency viewing management
from app.live_viewing_api import create_live_viewing_router

app.include_router(
    create_live_viewing_router(require_agency)
)

# Estate AI - Authenticated Agency CRM
from app.agency_crm_api import create_agency_crm_router

app.include_router(
    create_agency_crm_router(require_agency)
)

# Estate AI - Viewing Request CRM Associations
from app.viewing_crm_link_api import create_viewing_crm_router

app.include_router(
    create_viewing_crm_router(require_agency)
)

# ==========================================
# ANVARO AI - AGENCY STAFF AUTHENTICATION
# ==========================================

from app.agency_staff_auth_api import router as agency_staff_router

app.include_router(agency_staff_router)

# ==========================================
# ANVARO AI - STAFF-PROTECTED AGENCY PORTAL
# ==========================================

from app.agency_staff_portal_api import (
    router as agency_staff_portal_router,
)

app.include_router(agency_staff_portal_router)

# ==========================================
# ANVARO AI - STAFF VIEWING MANAGEMENT
# ==========================================

from app.agency_staff_viewings_api import (
    router as agency_staff_viewings_router,
)

app.include_router(agency_staff_viewings_router)

# ==========================================
# ANVARO AI - STAFF CRM AND FOLLOW-UP MANAGEMENT
# ==========================================

from app.agency_staff_management_api import (
    router as agency_staff_management_router,
)

app.include_router(agency_staff_management_router)

# ==========================================
# ANVARO AI - STAFF PROPERTY MANAGEMENT
# ==========================================

from app import database as property_database
from app.agency_staff_auth_api import (
    browser_write_protection,
    staff_identity,
)
from app.agency_staff_properties_api import (
    StaffPropertyAccess,
    create_staff_properties_router,
)


def staff_property_access(staff=Depends(staff_identity)) -> StaffPropertyAccess:
    """Use only the agency and role returned by the active staff session."""
    role = staff.get("role")
    if role not in ("owner", "staff"):
        raise HTTPException(status_code=403, detail="Property access denied.")
    return StaffPropertyAccess(
        agency_id=staff["agency_id"],
        can_change_price=(role == "owner"),
    )


def staff_property_write(checked=Depends(browser_write_protection)) -> bool:
    # The existing guard raises on failure and returns None on success.
    return checked is None or checked is True


def open_property_database() -> sqlite3.Connection:
    return property_database.get_connection()


app.include_router(
    create_staff_properties_router(
        staff_access=staff_property_access,
        browser_write=staff_property_write,
        get_connection=open_property_database,
    )
)

# ==========================================
# ANVARO AI - STAFF VIEWING BOOKINGS
# ==========================================

from app.agency_staff_bookings_api import (
    router as agency_staff_bookings_router,
)

app.include_router(agency_staff_bookings_router)

# ==========================================
# ANVARO AI - CUSTOMER VIEWING STATUS
# ==========================================

from app.customer_viewing_status_api import (
    router as customer_viewing_status_router,
)

app.include_router(customer_viewing_status_router)

# ==========================================
# ANVARO AI - CUSTOMER BOOKING NOTIFICATIONS
# ==========================================

from app.customer_booking_notifications_api import (
    router as customer_booking_notifications_router,
    initialize_notifications,
)

app.include_router(customer_booking_notifications_router)

# Register the booking event trigger during startup.
initialize_notifications()

# ==========================================
# ANVARO AI - NOTIFICATION READ/UNREAD STATE
# ==========================================

from app.customer_notification_read_api import (
    router as notification_read_router,
)

app.include_router(notification_read_router)


