
"""
ANVARO AI - AGENCY STAFF AUTHENTICATION

Local-development milestone:
- First owner account created using an existing agency API key
- Email/password login
- PBKDF2-SHA256 password hashing
- Login attempt protection
- Hashed, server-side sessions
- HttpOnly session cookie
- Session verification and logout

This module does not replace existing agency API-key routes.
"""

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
import uuid

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
)
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from app.agency_auth import authenticate_agency
from app.database import get_connection


router = APIRouter(
    prefix="/v1/agency/staff",
    tags=["Anvaro AI Staff Authentication"],
)

bearer = HTTPBearer(auto_error=False)

COOKIE_NAME = "anvaro_staff_session"
SESSION_SECONDS = 8 * 60 * 60
PASSWORD_ITERATIONS = 600_000
MAX_FAILURES = 5
FAILURE_WINDOW = 15 * 60

DEFAULT_ORIGINS = {
    "http://localhost:4200",
    "http://127.0.0.1:4200",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
}


class BootstrapRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)


class LoginRequest(BaseModel):
    agency_id: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


def now():
    return int(time.time())


def normalise_email(email):
    email = email.strip().lower()

    if (
        "@" not in email
        or email.startswith("@")
        or email.endswith("@")
        or any(char.isspace() for char in email)
    ):
        raise HTTPException(
            status_code=422,
            detail="Enter a valid email address.",
        )

    return email


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS,
    )


def session_hash(token):
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def initialise_staff_tables():
    conn = get_connection()

    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS agency_staff_users (
                staff_id TEXT PRIMARY KEY,
                agency_id TEXT NOT NULL,
                email TEXT NOT NULL,
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                role TEXT NOT NULL
                    CHECK(role IN ('owner', 'staff')),
                active INTEGER NOT NULL DEFAULT 1
                    CHECK(active IN (0, 1)),
                created_at INTEGER NOT NULL,
                UNIQUE (agency_id, email)
            );

            CREATE INDEX IF NOT EXISTS idx_staff_agency
            ON agency_staff_users (agency_id);

            CREATE TABLE IF NOT EXISTS agency_staff_sessions (
                session_hash TEXT PRIMARY KEY,
                staff_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                FOREIGN KEY(staff_id)
                    REFERENCES agency_staff_users(staff_id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_staff_session_expiry
            ON agency_staff_sessions(expires_at);

            CREATE TABLE IF NOT EXISTS agency_staff_login_attempts (
                agency_id TEXT NOT NULL,
                email TEXT NOT NULL,
                attempts INTEGER NOT NULL,
                window_started INTEGER NOT NULL,
                PRIMARY KEY (agency_id, email)
            );

            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_one_owner_per_agency
            ON agency_staff_users (agency_id)
            WHERE role = 'owner';
        """)

    finally:
        conn.close()


def allowed_origins():
    configured = os.getenv(
        "ANVARO_ALLOWED_ORIGINS",
        "",
    )

    return DEFAULT_ORIGINS | {
        item.strip().rstrip("/")
        for item in configured.split(",")
        if item.strip()
    }


def browser_write_protection(
    request: Request,
    x_anvaro_client: str | None = Header(
        default=None,
        alias="X-Anvaro-Client",
    ),
):
    if x_anvaro_client != "agency-portal":
        raise HTTPException(
            status_code=403,
            detail="Agency portal request header required.",
        )

    origin = request.headers.get("origin")

    if origin and origin not in allowed_origins():
        raise HTTPException(
            status_code=403,
            detail="Origin not allowed.",
        )


def set_session_cookie(response, token):
    secure = (
        os.getenv("WEB_COOKIE_SECURE", "0").strip()
        == "1"
    )

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/v1/agency/staff",
        max_age=SESSION_SECONDS,
    )


def clear_session_cookie(response):
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/v1/agency/staff",
        samesite="strict",
    )


def create_session(conn, staff_id, response):
    token = secrets.token_urlsafe(32)

    with conn:
        conn.execute("""
            DELETE FROM agency_staff_sessions
            WHERE expires_at <= ?
        """, (now(),))

        conn.execute("""
            INSERT INTO agency_staff_sessions (
                session_hash,
                staff_id,
                expires_at
            )
            VALUES (?, ?, ?)
        """, (
            session_hash(token),
            staff_id,
            now() + SESSION_SECONDS,
        ))

    set_session_cookie(response, token)


def staff_identity(request: Request):
    token = request.cookies.get(COOKIE_NAME)

    if not token or len(token) > 256:
        raise HTTPException(
            status_code=401,
            detail="Staff sign-in required.",
        )

    initialise_staff_tables()
    conn = get_connection()

    try:
        row = conn.execute("""
            SELECT
                u.staff_id,
                u.agency_id,
                u.email,
                u.role
            FROM agency_staff_sessions s
            JOIN agency_staff_users u
              ON u.staff_id = s.staff_id
            WHERE s.session_hash = ?
              AND s.expires_at > ?
              AND u.active = 1
        """, (
            session_hash(token),
            now(),
        )).fetchone()

    finally:
        conn.close()

    if row is None:
        raise HTTPException(
            status_code=401,
            detail="Session expired. Sign in again.",
        )

    return dict(row)


@router.post(
    "/bootstrap",
    status_code=201,
)
def bootstrap_owner(
    data: BootstrapRequest,
    credentials: HTTPAuthorizationCredentials | None
        = Depends(bearer),
):
    """
    Create the FIRST staff owner for an existing agency.
    Requires a valid, existing agency API key.
    No public self-registration.
    """

    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Agency API key required.",
        )

    agency_id = authenticate_agency(
        credentials.credentials
    )

    if agency_id is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid agency credentials.",
        )

    email = normalise_email(data.email)
    salt = secrets.token_bytes(16)
    hashed = password_hash(data.password, salt)
    staff_id = "STAFF-" + uuid.uuid4().hex[:16]

    initialise_staff_tables()
    conn = get_connection()

    try:
        # Prevent two simultaneous first-owner registrations.
        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT staff_id
            FROM agency_staff_users
            WHERE agency_id = ?
            LIMIT 1
        """, (agency_id,)).fetchone()

        if existing is not None:
            conn.rollback()
            raise HTTPException(
                status_code=409,
                detail=(
                    "Staff setup already exists for this agency."
                ),
            )

        conn.execute("""
            INSERT INTO agency_staff_users (
                staff_id,
                agency_id,
                email,
                password_salt,
                password_hash,
                role,
                active,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, 'owner', 1, ?)
        """, (
            staff_id,
            agency_id,
            email,
            salt,
            hashed,
            now(),
        ))

        conn.commit()

    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise HTTPException(
            status_code=409,
            detail="Staff account already exists.",
        ) from error

    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise

    finally:
        conn.close()

    return {
        "status": "created",
        "staff_id": staff_id,
        "agency_id": agency_id,
        "email": email,
        "role": "owner",
    }


@router.post(
    "/login",
    dependencies=[Depends(browser_write_protection)],
)
def staff_login(
    data: LoginRequest,
    response: Response,
):
    email = normalise_email(data.email)
    agency_id = data.agency_id.strip()

    if not agency_id:
        raise HTTPException(
            status_code=422,
            detail="Agency ID required.",
        )

    initialise_staff_tables()
    conn = get_connection()
    timestamp = now()

    try:
        attempts = conn.execute("""
            SELECT attempts, window_started
            FROM agency_staff_login_attempts
            WHERE agency_id = ? AND email = ?
        """, (agency_id, email)).fetchone()

        if (
            attempts is not None
            and timestamp - attempts["window_started"]
                < FAILURE_WINDOW
            and attempts["attempts"] >= MAX_FAILURES
        ):
            raise HTTPException(
                status_code=429,
                detail="Too many login attempts. Try later.",
            )

        staff = conn.execute("""
            SELECT
                staff_id,
                agency_id,
                email,
                role,
                password_salt,
                password_hash
            FROM agency_staff_users
            WHERE agency_id = ?
              AND email = ?
              AND active = 1
        """, (
            agency_id,
            email,
        )).fetchone()

        # Derive a hash even when the account is unknown.
        salt = (
            staff["password_salt"]
            if staff is not None
            else b"\x00" * 16
        )

        candidate = password_hash(
            data.password,
            salt,
        )

        valid = (
            staff is not None
            and hmac.compare_digest(
                candidate,
                staff["password_hash"],
            )
        )

        if not valid:
            if (
                attempts is None
                or timestamp - attempts["window_started"]
                    >= FAILURE_WINDOW
            ):
                with conn:
                    conn.execute("""
                        INSERT INTO agency_staff_login_attempts (
                            agency_id, email,
                            attempts, window_started
                        )
                        VALUES (?, ?, 1, ?)
                        ON CONFLICT(agency_id, email)
                        DO UPDATE SET
                            attempts = 1,
                            window_started = excluded.window_started
                    """, (
                        agency_id,
                        email,
                        timestamp,
                    ))
            else:
                with conn:
                    conn.execute("""
                        UPDATE agency_staff_login_attempts
                        SET attempts = attempts + 1
                        WHERE agency_id = ? AND email = ?
                    """, (
                        agency_id,
                        email,
                    ))

            raise HTTPException(
                status_code=401,
                detail="Invalid sign-in credentials.",
            )

        with conn:
            conn.execute("""
                DELETE FROM agency_staff_login_attempts
                WHERE agency_id = ? AND email = ?
            """, (
                agency_id,
                email,
            ))

        create_session(
            conn,
            staff["staff_id"],
            response,
        )

        return {
            "status": "authenticated",
            "staff_id": staff["staff_id"],
            "agency_id": staff["agency_id"],
            "email": staff["email"],
            "role": staff["role"],
        }

    finally:
        conn.close()


@router.get("/me")
def staff_me(
    identity=Depends(staff_identity),
):
    return {
        "authenticated": True,
        **identity,
    }


@router.post(
    "/logout",
    dependencies=[Depends(browser_write_protection)],
)
def staff_logout(
    request: Request,
    response: Response,
):
    token = request.cookies.get(COOKIE_NAME)

    if token and len(token) <= 256:
        initialise_staff_tables()
        conn = get_connection()

        try:
            with conn:
                conn.execute("""
                    DELETE FROM agency_staff_sessions
                    WHERE session_hash = ?
                """, (session_hash(token),))

        finally:
            conn.close()

    clear_session_cookie(response)

    return {
        "status": "logged_out",
    }
