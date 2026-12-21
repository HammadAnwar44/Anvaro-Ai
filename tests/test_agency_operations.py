
import json

import pytest

from app import database
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    revoke_agency_key,
)
from app.agency_import import initialise_agency_tables
from app.agency_operations import (
    initialize_operations,
    AgencyOperations,
    AgencyPermissionError,
)


# ---------------------------------------------
# 1. TEMPORARY TEST DATABASE
# ---------------------------------------------

@pytest.fixture
def setup_agencies(tmp_path, monkeypatch):

    db_file = tmp_path / "operations_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        db_file,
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
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?
                    )
                    """,
                    (
                        agency_id, "AG001", "rent",
                        area, "E14 5AB", 2400,
                        2, 1, "Flat", 1,
                        "2099-01-01", "Test property",
                        json.dumps(["Balcony"]),
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

    finally:
        conn.close()

    initialize_auth_tables()
    initialize_operations()

    key_a = create_agency_key("AGENCY001")
    key_b = create_agency_key("AGENCY002")

    agency_a = AgencyOperations(key_a["api_key"])
    agency_b = AgencyOperations(key_b["api_key"])

    return agency_a, agency_b, key_a, key_b


# ---------------------------------------------
# 2. FICTIONAL LEAD DATA
# ---------------------------------------------

def sample_lead():
    return {
        "name": "John Smith",
        "email": "john@example.com",
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "property_id": "AG001",
    }


# ---------------------------------------------
# TEST 1: CREATE VIEWING SLOTS
# ---------------------------------------------

def test_create_slots(setup_agencies):

    agency_a, _, _, _ = setup_agencies

    result = agency_a.seed_demo_slots("AG001")

    assert result["status"] == "ready"
    assert result["created"] == 2

    availability = agency_a.get_viewing_slots("AG001")

    assert availability["status"] == "slots_found"
    assert len(availability["slots"]) == 2


# ---------------------------------------------
# TEST 2: SUCCESSFUL BOOKING
# ---------------------------------------------

def test_successful_booking(setup_agencies):

    agency_a, _, _, _ = setup_agencies

    agency_a.seed_demo_slots("AG001")

    result = agency_a.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "John Smith",
        confirm=lambda _: "CONFIRM",
    )

    assert result["status"] == "confirmed"
    assert result["booking_id"].startswith("BOOK-")
    assert agency_a.summary()["bookings"] == 1


# ---------------------------------------------
# TEST 3: DOUBLE BOOKING REJECTED
# ---------------------------------------------

def test_double_booking(setup_agencies):

    agency_a, _, _, _ = setup_agencies

    agency_a.seed_demo_slots("AG001")

    first = agency_a.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "John Smith",
        confirm=lambda _: "CONFIRM",
    )

    second = agency_a.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "Sarah Jones",
        confirm=lambda _: "CONFIRM",
    )

    assert first["status"] == "confirmed"
    assert second["status"] == "unavailable"
    assert agency_a.summary()["bookings"] == 1


# ---------------------------------------------
# TEST 4: BOOKING CANCELLATION
# ---------------------------------------------

def test_cancel_booking(setup_agencies):

    agency_a, _, _, _ = setup_agencies

    agency_a.seed_demo_slots("AG001")

    result = agency_a.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "John Smith",
        confirm=lambda _: "CANCEL",
    )

    assert result["status"] == "cancelled"
    assert agency_a.summary()["bookings"] == 0


# ---------------------------------------------
# TEST 5: SAVE CUSTOMER LEAD
# ---------------------------------------------

def test_save_lead(setup_agencies):

    agency_a, _, _, _ = setup_agencies

    result = agency_a.create_lead(
        sample_lead(),
        confirm=lambda _: "CONFIRM",
    )

    assert result["status"] == "saved"
    assert agency_a.summary()["leads"] == 1


# ---------------------------------------------
# TEST 6: AGENCY LEADS STAY SEPARATE
# ---------------------------------------------

def test_lead_isolation(setup_agencies):

    agency_a, agency_b, _, _ = setup_agencies

    agency_a.create_lead(
        sample_lead(),
        confirm=lambda _: "CONFIRM",
    )

    assert agency_a.summary()["leads"] == 1
    assert agency_b.summary()["leads"] == 0


# ---------------------------------------------
# TEST 7: AGENCY BOOKINGS STAY SEPARATE
# ---------------------------------------------

def test_booking_isolation(setup_agencies):

    agency_a, agency_b, _, _ = setup_agencies

    agency_a.seed_demo_slots("AG001")

    agency_a.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "John Smith",
        confirm=lambda _: "CONFIRM",
    )

    assert agency_a.summary()["bookings"] == 1
    assert agency_b.summary()["bookings"] == 0

    # Same property ID in another agency,
    # but no viewing slots were created there.
    result = agency_b.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "Sarah Jones",
        confirm=lambda _: "CONFIRM",
    )

    assert result["status"] == "not_found"


# ---------------------------------------------
# TEST 8: REVOKED KEY BLOCKS OPERATIONS
# ---------------------------------------------

def test_revoked_key(setup_agencies):

    agency_a, _, key_a, _ = setup_agencies

    assert revoke_agency_key(
        key_a["key_id"]
    ) is True

    with pytest.raises(AgencyPermissionError):
        agency_a.summary()


# ---------------------------------------------
# TEST 9: SAME SLOT ID FOR TWO AGENCIES
# ---------------------------------------------

def test_same_slot_id_independent(setup_agencies):

    agency_a, agency_b, _, _ = setup_agencies

    agency_a.seed_demo_slots("AG001")
    agency_b.seed_demo_slots("AG001")

    first = agency_a.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "John Smith",
        confirm=lambda _: "CONFIRM",
    )

    second = agency_b.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "Sarah Jones",
        confirm=lambda _: "CONFIRM",
    )

    assert first["status"] == "confirmed"
    assert second["status"] == "confirmed"

    assert agency_a.summary()["bookings"] == 1
    assert agency_b.summary()["bookings"] == 1
