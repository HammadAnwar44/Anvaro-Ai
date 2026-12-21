
"""
CUSTOMER WEB GATEWAY TESTS

Tests:
- Missing customer token
- Invalid customer token
- Authenticated gateway response
- Missing agency configuration
- Local Angular CORS policy

No real OpenAI requests.
No real customer records.
"""

import pytest

from fastapi.testclient import TestClient

from app.api import app
from app import customer_web_api as gateway


@pytest.fixture
def client_environment(monkeypatch):

    monkeypatch.setenv(
        "WEB_AGENCY_KEY",
        "fake-test-agency-key",
    )

    monkeypatch.setattr(
        gateway,
        "authenticate_agency",
        lambda key: (
            "AGENCY001"
            if key == "fake-test-agency-key"
            else None
        ),
    )

    monkeypatch.setattr(
        gateway.customer_sessions,
        "initialize_customer_sessions",
        lambda: None,
    )

    monkeypatch.setattr(
        gateway.customer_sessions,
        "authenticate_customer",
        lambda agency_id, token: (
            "TEST-CUSTOMER"
            if (
                agency_id == "AGENCY001"
                and token == "valid-test-token"
            )
            else None
        ),
    )

    calls = []

    def fake_chat(request, identity):
        calls.append({
            "message": request.message,
            "identity": identity,
        })

        return {
            "agency_id": "AGENCY001",
            "session_id": "a" * 32,
            "reply": "This is a mocked AI reply.",
            "sources": [],
        }

    monkeypatch.setattr(
        gateway,
        "chat",
        fake_chat,
    )

    with TestClient(app) as client:
        yield client, calls


def test_missing_customer_token(
    client_environment,
):

    client, calls = client_environment

    response = client.post(
        "/v1/web/chat",
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 401
    assert calls == []


def test_invalid_customer_token(
    client_environment,
):

    client, calls = client_environment

    response = client.post(
        "/v1/web/chat",
        headers={
            "X-Customer-Token": "invalid"
        },
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 401
    assert calls == []


def test_authenticated_web_chat(
    client_environment,
):

    client, calls = client_environment

    response = client.post(
        "/v1/web/chat",
        headers={
            "X-Customer-Token": (
                "valid-test-token"
            )
        },
        json={
            "message": (
                "Show me flats in Canary Wharf"
            ),
            "session_id": None,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["reply"] == (
        "This is a mocked AI reply."
    )

    assert len(data["session_id"]) == 32

    assert calls[0]["identity"][
        "agency_id"
    ] == "AGENCY001"

    # The agency secret must not appear
    # anywhere in the API response.

    assert (
        "fake-test-agency-key"
        not in response.text
    )


def test_missing_agency_configuration(
    client_environment,
    monkeypatch,
):

    client, calls = client_environment

    monkeypatch.delenv(
        "WEB_AGENCY_KEY",
        raising=False,
    )

    response = client.post(
        "/v1/web/chat",
        headers={
            "X-Customer-Token": (
                "valid-test-token"
            )
        },
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 503
    assert calls == []


def test_local_angular_cors(
    client_environment,
):

    client, _ = client_environment

    response = client.options(
        "/v1/web/chat",
        headers={
            "Origin": (
                "http://localhost:4200"
            ),
            "Access-Control-Request-Method": (
                "POST"
            ),
            "Access-Control-Request-Headers": (
                "content-type,x-customer-token"
            ),
        },
    )

    assert response.status_code == 200

    assert (
        response.headers[
            "access-control-allow-origin"
        ]
        == "http://localhost:4200"
    )
