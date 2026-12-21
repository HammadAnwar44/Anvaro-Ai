
"""
AI ESTATE AGENT
STEP 36 - CUSTOMER AUTHENTICATION API

Features:
- Agency-authenticated customer registration
- Customer email and password login
- Password verification
- Login attempt protection
- Temporary login restrictions
- Customer access token generation
- Compatibility with Step 35 email verification

Endpoints:
POST /v1/customer/register
POST /v1/customer/login

Requires:
- app/customer_accounts.py
- app/login_protection.py
- app/chat_api.py

Local development using fictional customer data.
"""

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from pydantic import (
    BaseModel,
    Field,
    SecretStr,
)

from app.chat_api import require_chat_agency

from app.customer_accounts import (
    register_customer,
    login_customer,
    AccountExists,
    InvalidCredentials,
    InvalidRegistration,
)

from app.login_protection import (
    login_allowed,
    record_login_failure,
    clear_login_failures,
)


# ==========================================
# 1. API ROUTER
# ==========================================

router = APIRouter(
    prefix="/v1/customer",
    tags=["Customer Authentication"],
)


# ==========================================
# 2. REQUEST MODELS
# ==========================================

class RegisterRequest(BaseModel):

    email: str = Field(
        min_length=3,
        max_length=254,
    )

    password: SecretStr


class LoginRequest(BaseModel):

    email: str = Field(
        min_length=3,
        max_length=254,
    )

    password: SecretStr


# ==========================================
# 3. CUSTOMER REGISTRATION
# ==========================================

@router.post(
    "/register",
    status_code=201,
)
def register(
    request: RegisterRequest,
    identity=Depends(require_chat_agency),
):
    """
    Register a fictional customer account
    under the authenticated estate agency.
    """

    agency_id = identity["agency_id"]

    email = request.email

    password = (
        request.password.get_secret_value()
    )

    try:

        result = register_customer(
            agency_id=agency_id,
            email=email,
            password=password,
        )

        return result

    except AccountExists:

        raise HTTPException(
            status_code=409,
            detail=(
                "Registration could not be completed."
            ),
        )

    except InvalidRegistration as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        )


# ==========================================
# 4. CUSTOMER LOGIN
# ==========================================

@router.post("/login")
def login(
    request: LoginRequest,
    identity=Depends(require_chat_agency),
):
    """
    Authenticate an existing customer.

    Step 36:
    - Check whether login is permitted
    - Verify email/password
    - Count incorrect login attempts
    - Temporarily restrict repeated failures
    - Clear failures after successful login

    Verified-email enforcement is handled
    by customer_accounts.login_customer()
    when REQUIRE_VERIFIED_EMAIL=1.
    """

    agency_id = identity["agency_id"]

    email = request.email

    password = (
        request.password.get_secret_value()
    )

    # --------------------------------------
    # CHECK LOGIN RESTRICTIONS
    # --------------------------------------

    if not login_allowed(
        agency_id,
        email,
    ):

        raise HTTPException(
            status_code=429,
            detail=(
                "Too many login attempts. "
                "Please try again later."
            ),
        )

    # --------------------------------------
    # AUTHENTICATE CUSTOMER
    # --------------------------------------

    try:

        result = login_customer(
            agency_id=agency_id,
            email=email,
            password=password,
        )

    except InvalidCredentials:

        # Record unsuccessful attempt.
        still_allowed = record_login_failure(
            agency_id,
            email,
        )

        if not still_allowed:

            raise HTTPException(
                status_code=429,
                detail=(
                    "Too many login attempts. "
                    "Please try again later."
                ),
            )

        # Generic error prevents revealing
        # whether the customer email exists.
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
        )

    # --------------------------------------
    # SUCCESSFUL LOGIN
    # --------------------------------------

    clear_login_failures(
        agency_id,
        email,
    )

    return result
