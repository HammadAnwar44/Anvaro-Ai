
import json
import sqlite3

import pytest

from app import database
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    authenticate_agency,
    list_authenticated_properties,
    revoke_agency_key,
)


# ---------------------------------------------
# TEST DATABASE
# ---------------------------------------------

@pytest.fixture
def setup_auth(tmp_path, monkeypatch):

    test_database = tmp_path / "auth_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        test_database,
    )

    conn = database.get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE agencies (
                    agency_id TEXT PRIMARY KEY,
                    agency_name TEXT NOT NULL
                )
            """)

            conn.execute("""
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
                    imported_at TEXT NOT NULL,
                    PRIMARY KEY(agency_id, property_id),
                    FOREIGN KEY(agency_id)
                        REFERENCES agencies(agency_id)
                )
            """)

            conn.executemany(
                """
                INSERT INTO agencies
                    (agency_id, agency_name)
                VALUES (?, ?)
                """,
                [
                    ("AGENCY001", "Agency One"),
                    ("AGENCY002", "Agency Two"),
                ],
            )

            for agency_id, area in [
                ("AGENCY001", "Canary Wharf"),
                ("AGENCY002", "Stratford"),
            ]:
                conn.execute(
                    """
                    INSERT INTO agency_properties (
                        agency_id, property_id,
                        listing_type, area, postcode,
                        price, bedrooms, bathrooms,
                        property_type, furnished,
                        available_from, description,
                        features, imported_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        agency_id,
                        "PROP001",
                        "rent",
                        area,
                        "E14 5AB",
                        2000,
                        2,
                        1,
                        "Flat",
                        1,
                        "2099-01-01",
                        "Fictional test property",
                        json.dumps(["Balcony"]),
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

    finally:
        conn.close()

    initialize_auth_tables()

    return test_database


# ---------------------------------------------
# TEST 1: CREATE AND VERIFY KEY
# ---------------------------------------------

def test_create_and_authenticate(setup_auth):

    credential = create_agency_key("AGENCY001")

    assert credential["api_key"].startswith("agk_")

    agency_id = authenticate_agency(
        credential["api_key"]
    )

    assert agency_id == "AGENCY001"


# ---------------------------------------------
# TEST 2: INVALID KEY REJECTED
# ---------------------------------------------

def test_invalid_key_rejected(setup_auth):

    assert authenticate_agency(
        "invalid-secret"
    ) is None

    result = list_authenticated_properties(
        "invalid-secret"
    )

    assert result["status"] == "unauthorized"
    assert result["properties"] == []


# ---------------------------------------------
# TEST 3: AGENCY DATA ISOLATION
# ---------------------------------------------

def test_agency_isolation(setup_auth):

    agency_one = create_agency_key("AGENCY001")
    agency_two = create_agency_key("AGENCY002")

    result_one = list_authenticated_properties(
        agency_one["api_key"]
    )

    result_two = list_authenticated_properties(
        agency_two["api_key"]
    )

    assert result_one["status"] == "success"
    assert result_two["status"] == "success"

    assert result_one["agency_id"] == "AGENCY001"
    assert result_two["agency_id"] == "AGENCY002"

    assert len(result_one["properties"]) == 1
    assert len(result_two["properties"]) == 1

    assert result_one["properties"][0]["area"] == (
        "Canary Wharf"
    )

    assert result_two["properties"][0]["area"] == (
        "Stratford"
    )


# ---------------------------------------------
# TEST 4: REVOKED KEY REJECTED
# ---------------------------------------------

def test_revocation(setup_auth):

    credential = create_agency_key("AGENCY001")

    assert revoke_agency_key(
        credential["key_id"]
    ) is True

    assert authenticate_agency(
        credential["api_key"]
    ) is None

    result = list_authenticated_properties(
        credential["api_key"]
    )

    assert result["status"] == "unauthorized"


# ---------------------------------------------
# TEST 5: UNKNOWN AGENCY
# ---------------------------------------------

def test_unknown_agency(setup_auth):

    with pytest.raises(ValueError):
        create_agency_key("AGENCY999")


# ---------------------------------------------
# TEST 6: KEY NOT STORED IN PLAINTEXT
# ---------------------------------------------

def test_secret_not_stored(setup_auth):

    credential = create_agency_key("AGENCY001")

    conn = database.get_connection()

    try:
        record = conn.execute(
            """
            SELECT key_hash, salt
            FROM agency_credentials
            WHERE key_id = ?
            """,
            (credential["key_id"],),
        ).fetchone()

        assert record is not None

        assert len(record["key_hash"]) == 32
        assert len(record["salt"]) == 16

        raw_database = setup_auth.read_bytes()

        assert (
            credential["api_key"].encode("utf-8")
            not in raw_database
        )

    finally:
        conn.close()


# ---------------------------------------------
# TEST 7: MODIFIED SECRET REJECTED
# ---------------------------------------------

def test_modified_secret(setup_auth):

    credential = create_agency_key("AGENCY001")

    api_key = credential["api_key"]

    replacement = "A" if api_key[-1] != "A" else "B"

    tampered_key = api_key[:-1] + replacement

    assert authenticate_agency(tampered_key) is None


# ---------------------------------------------
# TEST 8: UNKNOWN KEY ID REJECTED
# ---------------------------------------------

def test_unknown_key_id(setup_auth):

    fake_key = (
        "agk_"
        + "0" * 24
        + "_"
        + "A" * 43
    )

    assert authenticate_agency(fake_key) is None
