
"""
STEP 34 - CUSTOMER AUTHENTICATION TESTS

Uses temporary SQLite databases and fake
agency keys.

No OpenAI requests and no API payments.
"""

import pytest
from fastapi.testclient import TestClient

from app import database
from app import chat_api
from app.api import app
from app import customer_sessions as customers


# ==========================================
# TEST SETUP
# ==========================================

@pytest.fixture
def auth_setup(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "customer_auth_test.db",
    )

    keys = {
        "test-agency-one": "AGENCY001",
        "test-agency-two": "AGENCY002",
    }

    monkeypatch.setattr(
        chat_api,
        "authenticate_agency",
        lambda key: keys.get(key),
    )

    def headers(agency="AGENCY001"):

        key = (
            "test-agency-one"
            if agency == "AGENCY001"
            else "test-agency-two"
        )

        return {
            "Authorization": f"Bearer {key}"
        }

    yield TestClient(app), headers


TEST_EMAIL = "john@example.com"
TEST_PASSWORD = "Testing-StrongPassword-2026!"


def register(client, headers, agency="AGENCY001"):

    return client.post(
        "/v1/customer/register",
        headers=headers(agency),
        json={
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
        },
    )


def login(client, headers, agency="AGENCY001"):

    return client.post(
        "/v1/customer/login",
        headers=headers(agency),
        json={
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
        },
    )


# ------------------------------------------
# TEST 1 - REGISTRATION
# ------------------------------------------

def test_registration(auth_setup):

    client, headers = auth_setup

    response = register(client, headers)

    assert response.status_code == 201

    result = response.json()

    assert result["status"] == "registered"
    assert result["customer_id"].startswith("CUST-")
    assert "customer_token" not in result


# ------------------------------------------
# TEST 2 - DUPLICATE EMAIL
# ------------------------------------------

def test_duplicate_registration(auth_setup):

    client, headers = auth_setup

    assert register(
        client, headers
    ).status_code == 201

    duplicate = register(client, headers)

    assert duplicate.status_code == 409


# ------------------------------------------
# TEST 3 - SUCCESSFUL LOGIN
# ------------------------------------------

def test_successful_login(auth_setup):

    client, headers = auth_setup

    created = register(client, headers).json()

    response = login(client, headers)

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "authenticated"

    assert data["customer_id"] == (
        created["customer_id"]
    )

    assert data["customer_token"]


# ------------------------------------------
# TEST 4 - INCORRECT PASSWORD
# ------------------------------------------

def test_incorrect_password(auth_setup):

    client, headers = auth_setup

    register(client, headers)

    response = client.post(
        "/v1/customer/login",
        headers=headers(),
        json={
            "email": TEST_EMAIL,
            "password": "WrongPassword123!",
        },
    )

    assert response.status_code == 401
    assert "customer_token" not in response.text


# ------------------------------------------
# TEST 5 - INVALID EMAIL
# ------------------------------------------

def test_invalid_email(auth_setup):

    client, headers = auth_setup

    response = client.post(
        "/v1/customer/register",
        headers=headers(),
        json={
            "email": "not-an-email",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 422


# ------------------------------------------
# TEST 6 - WEAK PASSWORD
# ------------------------------------------

def test_short_password(auth_setup):

    client, headers = auth_setup

    response = client.post(
        "/v1/customer/register",
        headers=headers(),
        json={
            "email": TEST_EMAIL,
            "password": "short",
        },
    )

    assert response.status_code == 422


# ------------------------------------------
# TEST 7 - TOKEN AUTHENTICATION
# ------------------------------------------

def test_login_token_is_valid(auth_setup):

    client, headers = auth_setup

    register(client, headers)

    result = login(client, headers).json()

    customer_id = customers.authenticate_customer(
        "AGENCY001",
        result["customer_token"],
    )

    assert customer_id == result["customer_id"]


# ------------------------------------------
# TEST 8 - TOKEN ROTATION
# ------------------------------------------

def test_login_rotates_token(auth_setup):

    client, headers = auth_setup

    register(client, headers)

    first = login(client, headers).json()

    second = login(client, headers).json()

    assert (
        first["customer_token"]
        != second["customer_token"]
    )

    assert customers.authenticate_customer(
        "AGENCY001",
        first["customer_token"],
    ) is None

    assert customers.authenticate_customer(
        "AGENCY001",
        second["customer_token"],
    ) == second["customer_id"]


# ------------------------------------------
# TEST 9 - AGENCY SEPARATION
# ------------------------------------------

def test_agency_isolation(auth_setup):

    client, headers = auth_setup

    assert register(
        client, headers, "AGENCY001"
    ).status_code == 201

    # Same email can be independently
    # registered at another agency.
    assert register(
        client, headers, "AGENCY002"
    ).status_code == 201

    first = login(
        client, headers, "AGENCY001"
    ).json()

    second = login(
        client, headers, "AGENCY002"
    ).json()

    assert (
        first["customer_id"]
        != second["customer_id"]
    )

    assert customers.authenticate_customer(
        "AGENCY001",
        second["customer_token"],
    ) is None


# ------------------------------------------
# TEST 10 - AGENCY AUTH REQUIRED
# ------------------------------------------

def test_registration_requires_agency(auth_setup):

    client, _ = auth_setup

    response = client.post(
        "/v1/customer/register",
        json={
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 401


# ------------------------------------------
# TEST 11 - UNKNOWN CUSTOMER LOGIN
# ------------------------------------------

def test_unknown_customer(auth_setup):

    client, headers = auth_setup

    response = login(client, headers)

    assert response.status_code == 401
    assert "customer_token" not in response.text
