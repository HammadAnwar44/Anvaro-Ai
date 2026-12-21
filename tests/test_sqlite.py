
import sqlite3

import pytest

from app import database
from app.sqlite_services import (
    load_properties_db,
    recommend_properties_db,
    get_property_details_db,
    get_viewing_slots_db,
    book_viewing_db,
    create_lead_db,
)


@pytest.fixture
def test_db(tmp_path, monkeypatch):

    path = tmp_path / "test_estate.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        path,
    )

    database.initialize_database()

    conn = database.get_connection()

    with conn:
        conn.execute(
            """
            INSERT INTO properties (
                id, listing_type, area, postcode,
                price, bedrooms, bathrooms,
                property_type, furnished,
                available_from, description, features
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "PROP001", "rent", "Canary Wharf",
                "E14 5AB", 2400, 2, 2, "Apartment",
                1, "2099-01-01", "Test apartment",
                '["Gym", "Balcony"]',
            ),
        )

        conn.execute(
            """
            INSERT INTO viewing_slots (
                slot_id, property_id, date, time, status
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "SLOT001", "PROP001",
                "2099-06-10", "14:00", "available",
            ),
        )

    conn.close()

    return path


def test_load_properties(test_db):

    properties = load_properties_db()

    assert len(properties) == 1
    assert properties[0].id == "PROP001"


def test_recommend_properties(test_db):

    result = recommend_properties_db({
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "furnished": True,
    })

    assert result["status"] == "exact_matches_found"
    assert result["exact_matches"][0]["id"] == "PROP001"


def test_property_details(test_db):

    result = get_property_details_db("PROP001")

    assert result["found"] is True
    assert "Gym" in result["property"]["features"]


def test_viewing_slots(test_db):

    result = get_viewing_slots_db("PROP001")

    assert result["status"] == "slots_found"
    assert result["slots"][0]["slot_id"] == "SLOT001"


def test_booking_and_double_booking(
    test_db,
    monkeypatch,
):

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CONFIRM",
    )

    first = book_viewing_db(
        "PROP001",
        "SLOT001",
        "John Smith",
    )

    second = book_viewing_db(
        "PROP001",
        "SLOT001",
        "Sarah Jones",
    )

    assert first["status"] == "confirmed"
    assert second["status"] == "unavailable"

    conn = sqlite3.connect(test_db)

    count = conn.execute(
        "SELECT COUNT(*) FROM bookings"
    ).fetchone()[0]

    assert count == 1

    conn.close()


def test_create_lead(test_db, monkeypatch):

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CONFIRM",
    )

    result = create_lead_db({
        "name": "John Smith",
        "email": "john@example.com",
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "property_id": "PROP001",
    })

    assert result["status"] == "saved"

    conn = sqlite3.connect(test_db)

    count = conn.execute(
        "SELECT COUNT(*) FROM leads"
    ).fetchone()[0]

    assert count == 1

    conn.close()


def test_cancelled_lead(test_db, monkeypatch):

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CANCEL",
    )

    result = create_lead_db({
        "name": "Sarah Jones",
        "email": "sarah@example.com",
        "listing_type": "rent",
        "area": None,
        "max_price": None,
        "min_bedrooms": None,
        "property_id": None,
    })

    assert result["status"] == "cancelled"

    conn = sqlite3.connect(test_db)

    count = conn.execute(
        "SELECT COUNT(*) FROM leads"
    ).fetchone()[0]

    assert count == 0

    conn.close()
