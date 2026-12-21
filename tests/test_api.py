
import json

import pytest

from fastapi.testclient import TestClient

from app import database
from app.api import app
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    revoke_agency_key,
)


# ==========================================
# STEP 30 - API TESTS
# ==========================================


# ------------------------------------------
# 1. TEMPORARY TEST DATABASE
# ------------------------------------------

@pytest.fixture
def api_setup(tmp_path, monkeypatch):

    test_db = tmp_path / "api_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        test_db,
    )

    conn = database.get_connection()

    try:
        with conn:
            conn.executescript("""
                CREATE TABLE agencies (
                    agency_id TEXT PRIMARY KEY,
                    agency_name TEXT NOT NULL
                );

                CREATE TABLE agency_properties (
                    agency_id TEXT NOT NULL,
                    property_id TEXT NOT NULL,
                    listing_type TEXT NOT NULL,
                    area TEXT NOT NULL,
                    postcode TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    bedrooms INTEGER NOT NULL,
                    bathrooms INTEGER NOT NULL,
                    property_type TEXT NOT NULL,
                    furnished INTEGER NOT NULL,
                    available_from TEXT NOT NULL,
                    description TEXT NOT NULL,
                    features TEXT NOT NULL,
                    PRIMARY KEY (agency_id, property_id)
                );

                CREATE TABLE agency_leads (
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    status TEXT NOT NULL
                );

                CREATE TABLE agency_bookings (
                    agency_id TEXT NOT NULL,
                    booking_id TEXT NOT NULL
                );

                CREATE TABLE agency_followups (
                    agency_id TEXT NOT NULL,
                    followup_id TEXT NOT NULL,
                    status TEXT NOT NULL
                );

                CREATE TABLE agency_message_outbox (
                    agency_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    status TEXT NOT NULL
                );
            """)

            conn.executemany(
                """
                INSERT INTO agencies (
                    agency_id, agency_name
                )
                VALUES (?, ?)
                """,
                [
                    ("AGENCY001", "Demo London Estates"),
                    ("AGENCY002", "Another Agency"),
                ],
            )

            for (
                agency_id,
                property_id,
                area,
                price,
            ) in [
                ("AGENCY001", "AG001", "Canary Wharf", 2450),
                ("AGENCY001", "AG002", "Stratford", 1950),
                ("AGENCY002", "AG999", "Chelsea", 3000),
            ]:

                conn.execute(
                    """
                    INSERT INTO agency_properties (
                        agency_id,
                        property_id,
                        listing_type,
                        area,
                        postcode,
                        price,
                        bedrooms,
                        bathrooms,
                        property_type,
                        furnished,
                        available_from,
                        description,
                        features
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        agency_id,
                        property_id,
                        "rent",
                        area,
                        "E14 5AB",
                        price,
                        2,
                        1,
                        "Flat",
                        1,
                        "2099-01-01",
                        "Fictional test property",
                        json.dumps(["Balcony"]),
                    ),
                )

            conn.execute(
                """
                INSERT INTO agency_leads (
                    agency_id, lead_id, status
                )
                VALUES (?, ?, ?)
                """,
                ("AGENCY001", "LEAD001", "new"),
            )

    finally:
        conn.close()

    initialize_auth_tables()

    key_a = create_agency_key("AGENCY001")
    key_b = create_agency_key("AGENCY002")

    client = TestClient(app)

    def headers(key):
        return {
            "Authorization": f"Bearer {key}"
        }

    return client, key_a, key_b, headers


# ------------------------------------------
# TEST 1 - PUBLIC HEALTH CHECK
# ------------------------------------------

def test_health_check(api_setup):

    client, _, _, _ = api_setup

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# ------------------------------------------
# TEST 2 - MISSING TOKEN
# ------------------------------------------

def test_missing_token(api_setup):

    client, _, _, _ = api_setup

    response = client.get("/v1/properties")

    assert response.status_code == 401


# ------------------------------------------
# TEST 3 - INVALID TOKEN
# ------------------------------------------

def test_invalid_token(api_setup):

    client, _, _, headers = api_setup

    response = client.get(
        "/v1/agency/me",
        headers=headers("invalid-secret"),
    )

    assert response.status_code == 401


# ------------------------------------------
# TEST 4 - AUTHENTICATED AGENCY
# ------------------------------------------

def test_agency_identity(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/agency/me",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 200
    assert response.json()["agency_id"] == "AGENCY001"


# ------------------------------------------
# TEST 5 - AGENCY PROPERTY LIST
# ------------------------------------------

def test_property_list(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/properties",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["count"] == 2

    ids = {
        item["property_id"]
        for item in result["properties"]
    }

    assert ids == {"AG001", "AG002"}


# ------------------------------------------
# TEST 6 - INDIVIDUAL PROPERTY
# ------------------------------------------

def test_property_details(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/properties/AG001",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 200
    assert response.json()["property"]["price"] == 2450


# ------------------------------------------
# TEST 7 - UNKNOWN PROPERTY
# ------------------------------------------

def test_unknown_property(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/properties/UNKNOWN",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 404


# ------------------------------------------
# TEST 8 - CROSS-AGENCY PROPERTY BLOCK
# ------------------------------------------

def test_cross_agency_property(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/properties/AG999",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 404


# ------------------------------------------
# TEST 9 - AGENCY B SEPARATION
# ------------------------------------------

def test_second_agency(api_setup):

    client, _, key_b, headers = api_setup

    response = client.get(
        "/v1/properties",
        headers=headers(key_b["api_key"]),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["agency_id"] == "AGENCY002"
    assert result["count"] == 1

    assert (
        result["properties"][0]["property_id"]
        == "AG999"
    )


# ------------------------------------------
# TEST 10 - AUTHENTICATED DASHBOARD
# ------------------------------------------

def test_dashboard(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/dashboard",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 200

    result = response.json()

    assert result["agency_id"] == "AGENCY001"
    assert result["properties"]["total"] == 2
    assert result["leads"]["total"] == 1


# ------------------------------------------
# TEST 11 - REVOKED ACCESS KEY
# ------------------------------------------

def test_revoked_access_key(api_setup):

    client, key_a, _, headers = api_setup

    assert revoke_agency_key(
        key_a["key_id"]
    ) is True

    response = client.get(
        "/v1/properties",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 401


# ------------------------------------------
# TEST 12 - SECRET NEVER IN RESPONSE
# ------------------------------------------

def test_secret_not_exposed(api_setup):

    client, key_a, _, headers = api_setup

    response = client.get(
        "/v1/properties",
        headers=headers(key_a["api_key"]),
    )

    assert response.status_code == 200

    assert (
        key_a["api_key"]
        not in response.text
    )


# ------------------------------------------
# TEST 13 - DASHBOARD ISOLATION
# ------------------------------------------

def test_dashboard_isolation(api_setup):

    client, key_a, key_b, headers = api_setup

    first = client.get(
        "/v1/dashboard",
        headers=headers(key_a["api_key"]),
    )

    second = client.get(
        "/v1/dashboard",
        headers=headers(key_b["api_key"]),
    )

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["properties"]["total"] == 2
    assert second.json()["properties"]["total"] == 1

    assert first.json()["leads"]["total"] == 1
    assert second.json()["leads"]["total"] == 0


# ------------------------------------------
# TEST 14 - WRONG AUTHENTICATION SCHEME
# ------------------------------------------

def test_wrong_auth_scheme(api_setup):

    client, key_a, _, _ = api_setup

    response = client.get(
        "/v1/properties",
        headers={
            "Authorization": (
                "Basic " + key_a["api_key"]
            )
        },
    )

    assert response.status_code == 401
