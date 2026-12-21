
"""
BROWSER AUTHENTICATION TESTS

Tests:
1. Registration, login, cookie, chat, logout
2. Wrong password rejection
3. Missing browser request header
4. Untrusted origin rejection
5. Chat requires customer login

No real OpenAI calls.
"""

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import database

from app import browser_auth_api as browser


HEADERS = {
    "X-Estate-Client": "estate-angular",
    "Origin": "http://localhost:4200",
}


# ==========================================
# 1. TEST ENVIRONMENT
# ==========================================

@pytest.fixture
def client(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "browser_test.db",
    )

    monkeypatch.setenv(
        "WEB_COOKIE_SECURE",
        "0",
    )

    monkeypatch.setenv(
        "REQUIRE_VERIFIED_EMAIL",
        "0",
    )

    monkeypatch.setattr(
        browser,
        "get_web_agency_identity",
        lambda: {
            "agency_id": "AGENCY001",
            "key": "server-only-secret",
        },
    )

    def fake_chat(request, identity):

        return {
            "agency_id": identity["agency_id"],
            "session_id": "a" * 32,
            "reply": "Fictional property reply",
            "sources": [],
        }

    monkeypatch.setattr(
        browser,
        "chat",
        fake_chat,
    )

    app = FastAPI()

    app.include_router(
        browser.router
    )

    with TestClient(app) as test_client:

        yield test_client


# ==========================================
# 2. TEST HELPERS
# ==========================================

def register(client):

    return client.post(
        "/v1/browser/register",
        headers=HEADERS,
        json={
            "email": "demo@example.com",
            "password": "ExamplePassword2026!",
        },
    )


def login(
    client,
    password="ExamplePassword2026!",
):

    return client.post(
        "/v1/browser/login",
        headers=HEADERS,
        json={
            "email": "demo@example.com",
            "password": password,
        },
    )


# ==========================================
# TEST 1 - COMPLETE CUSTOMER AUTH FLOW
# ==========================================

def test_register_login_cookie_me_and_logout(
    client,
):

    registered = register(client)

    assert registered.status_code == 201

    result = login(client)

    assert result.status_code == 200

    assert (
        result.json()["status"]
        == "authenticated"
    )

    # No agency secret or customer API token
    # is exposed in the response.

    assert "customer_token" not in result.text

    assert (
        "server-only-secret"
        not in result.text
    )

    assert (
        "httponly"
        in result.headers[
            "set-cookie"
        ].lower()
    )

    me = client.get(
        "/v1/browser/me"
    )

    assert me.status_code == 200

    # The authenticated browser can chat.

    reply = client.post(
        "/v1/browser/chat",
        headers=HEADERS,
        json={
            "message": "Find AG001",
            "session_id": None,
        },
    )

    assert reply.status_code == 200

    assert (
        reply.json()["reply"]
        == "Fictional property reply"
    )

    logout = client.post(
        "/v1/browser/logout",
        headers=HEADERS,
    )

    assert logout.status_code == 200

    assert client.get(
        "/v1/browser/me"
    ).status_code == 401


# ==========================================
# TEST 2 - WRONG PASSWORD
# ==========================================

def test_wrong_password_has_no_cookie(client):

    register(client)

    response = login(
        client,
        "wrong-password",
    )

    assert response.status_code == 401

    assert (
        "set-cookie"
        not in response.headers
    )


# ==========================================
# TEST 3 - HEADER PROTECTION
# ==========================================

def test_rejects_missing_csrf_header(client):

    response = client.post(
        "/v1/browser/register",
        json={
            "email": "x@y.com",
            "password": "ExamplePassword2026!",
        },
    )

    assert response.status_code == 403


# ==========================================
# TEST 4 - ORIGIN PROTECTION
# ==========================================

def test_rejects_other_origin(client):

    response = client.post(
        "/v1/browser/register",
        headers={
            "X-Estate-Client": "estate-angular",
            "Origin": "https://untrusted.example",
        },
        json={
            "email": "x@y.com",
            "password": "ExamplePassword2026!",
        },
    )

    assert response.status_code == 403


# ==========================================
# TEST 5 - CHAT REQUIRES LOGIN
# ==========================================

def test_requires_login_for_chat(client):

    response = client.post(
        "/v1/browser/chat",
        headers=HEADERS,
        json={
            "message": "Hello",
            "session_id": None,
        },
    )

    assert response.status_code == 401
