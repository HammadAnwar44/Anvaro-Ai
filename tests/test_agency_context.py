
import json

import pytest

from app import database
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    revoke_agency_key,
)
from app.agency_import import initialise_agency_tables
from app.agency_context import (
    AgencyContext,
    AgencyAccessError,
)


# ---------------------------------------------
# 1. TEMPORARY TWO-AGENCY DATABASE
# ---------------------------------------------

@pytest.fixture
def agency_setup(tmp_path, monkeypatch):

    test_db = tmp_path / "agency_context_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        test_db,
    )

    conn = database.get_connection()

    try:
        with conn:
            initialise_agency_tables(conn)

            conn.executemany(
                """
                INSERT INTO agencies (
                    agency_id, agency_name
                )
                VALUES (?, ?)
                """,
                [
                    ("AGENCY001", "Agency One"),
                    ("AGENCY002", "Agency Two"),
                ],
            )

            # Both agencies deliberately use AG001.
            # Each has a different listing.
            for agency_id, area, price in [
                ("AGENCY001", "Canary Wharf", 2400),
                ("AGENCY002", "Stratford", 1900),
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
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?
                    )
                    """,
                    (
                        agency_id,
                        "AG001",
                        "rent",
                        area,
                        "E14 5AB",
                        price,
                        2,
                        1,
                        "Flat",
                        1,
                        "2099-01-01",
                        "Fictional property",
                        json.dumps(["Balcony"]),
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

    finally:
        conn.close()

    initialize_auth_tables()

    key_one = create_agency_key("AGENCY001")
    key_two = create_agency_key("AGENCY002")

    return key_one, key_two


# ---------------------------------------------
# 2. CUSTOMER REQUIREMENTS
# ---------------------------------------------

def requirements(area, budget):
    return {
        "listing_type": "rent",
        "area": area,
        "max_price": budget,
        "min_bedrooms": 2,
        "furnished": True,
    }


# ---------------------------------------------
# TEST 1: AUTHENTICATED SESSION
# ---------------------------------------------

def test_authenticated_session(agency_setup):

    key_one, _ = agency_setup

    agency = AgencyContext(key_one["api_key"])

    info = agency.session_info()

    assert info["status"] == "authenticated"
    assert info["agency_id"] == "AGENCY001"
    assert info["property_count"] == 1


# ---------------------------------------------
# TEST 2: INVALID KEY REJECTED
# ---------------------------------------------

def test_invalid_key(agency_setup):

    with pytest.raises(AgencyAccessError):
        AgencyContext("invalid-secret")


# ---------------------------------------------
# TEST 3: AGENCY ONE PROPERTY SEARCH
# ---------------------------------------------

def test_agency_one_search(agency_setup):

    key_one, _ = agency_setup

    agency = AgencyContext(key_one["api_key"])

    result = agency.search_properties(
        requirements("Canary Wharf", 2500)
    )

    assert result["status"] == "exact_matches_found"
    assert result["agency_id"] == "AGENCY001"

    matches = result["exact_matches"]

    assert len(matches) == 1
    assert matches[0]["area"] == "Canary Wharf"
    assert matches[0]["price"] == 2400


# ---------------------------------------------
# TEST 4: AGENCY TWO PROPERTY SEARCH
# ---------------------------------------------

def test_agency_two_search(agency_setup):

    _, key_two = agency_setup

    agency = AgencyContext(key_two["api_key"])

    result = agency.search_properties(
        requirements("Stratford", 2000)
    )

    assert result["status"] == "exact_matches_found"
    assert result["agency_id"] == "AGENCY002"

    matches = result["exact_matches"]

    assert len(matches) == 1
    assert matches[0]["area"] == "Stratford"
    assert matches[0]["price"] == 1900


# ---------------------------------------------
# TEST 5: IDENTICAL PROPERTY IDS STAY SEPARATE
# ---------------------------------------------

def test_same_id_different_agencies(agency_setup):

    key_one, key_two = agency_setup

    first = AgencyContext(key_one["api_key"])
    second = AgencyContext(key_two["api_key"])

    property_one = first.property_details("AG001")
    property_two = second.property_details("AG001")

    assert property_one["found"] is True
    assert property_two["found"] is True

    assert property_one["property"]["price"] == 2400
    assert property_two["property"]["price"] == 1900

    assert property_one["agency_id"] == "AGENCY001"
    assert property_two["agency_id"] == "AGENCY002"


# ---------------------------------------------
# TEST 6: UNKNOWN PROPERTY NOT DISCLOSED
# ---------------------------------------------

def test_unknown_property(agency_setup):

    key_one, _ = agency_setup

    agency = AgencyContext(key_one["api_key"])

    result = agency.property_details("SECRET999")

    assert result["found"] is False
    assert "property" not in result


# ---------------------------------------------
# TEST 7: REVOKED KEY STOPS EXISTING SESSION
# ---------------------------------------------

def test_revoked_key_blocks_session(agency_setup):

    key_one, _ = agency_setup

    agency = AgencyContext(key_one["api_key"])

    assert agency.session_info()["property_count"] == 1

    assert revoke_agency_key(
        key_one["key_id"]
    ) is True

    with pytest.raises(AgencyAccessError):
        agency.load_properties()


# ---------------------------------------------
# TEST 8: NO CROSS-AGENCY PROPERTY LEAK
# ---------------------------------------------

def test_no_cross_agency_leak(agency_setup):

    key_one, _ = agency_setup

    agency = AgencyContext(key_one["api_key"])

    properties = agency.load_properties()

    assert len(properties) == 1

    assert all(
        item.area != "Stratford"
        for item in properties
    )
