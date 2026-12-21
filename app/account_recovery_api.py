
"""
STEP 35 - ACCOUNT VERIFICATION & RECOVERY API

All endpoints require agency authentication.

Mock delivery occurs in the local server
terminal only, never in HTTP responses.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr

from app.chat_api import require_chat_agency

from app.account_recovery import (
    request_account_token,
    confirm_email_verification,
    confirm_password_reset,
    PURPOSE_VERIFY,
    PURPOSE_RESET,
    InvalidToken,
    DemoModeDisabled,
)

from app.customer_accounts import InvalidRegistration


router = APIRouter(
    prefix="/v1/customer",
    tags=["Account Verification & Recovery"],
)


class EmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class TokenRequest(BaseModel):
    token: str = Field(min_length=20, max_length=256)


class PasswordResetRequest(TokenRequest):
    new_password: SecretStr


def request_token_response(identity, email, purpose):
    try:
        return request_account_token(
            identity["agency_id"],
            email,
            purpose,
        )
    except DemoModeDisabled:
        raise HTTPException(
            status_code=503,
            detail="Local mock delivery is disabled.",
        )


@router.post("/verification/request")
def request_verification(
    request: EmailRequest,
    identity=Depends(require_chat_agency),
):
    return request_token_response(
        identity,
        request.email,
        PURPOSE_VERIFY,
    )


@router.post("/verification/confirm")
def confirm_verification(
    request: TokenRequest,
    identity=Depends(require_chat_agency),
):
    try:
        return confirm_email_verification(
            identity["agency_id"],
            request.token,
        )
    except InvalidToken:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired token.",
        )


@router.post("/password-reset/request")
def request_password_reset(
    request: EmailRequest,
    identity=Depends(require_chat_agency),
):
    return request_token_response(
        identity,
        request.email,
        PURPOSE_RESET,
    )


@router.post("/password-reset/confirm")
def reset_password(
    request: PasswordResetRequest,
    identity=Depends(require_chat_agency),
):
    try:
        return confirm_password_reset(
            identity["agency_id"],
            request.token,
            request.new_password.get_secret_value(),
        )
    except InvalidToken:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired token.",
        )
    except InvalidRegistration as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        )
