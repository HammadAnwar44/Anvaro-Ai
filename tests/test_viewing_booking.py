
import json

import pytest

from app.models import Property
from app import booking
from app import viewing_availability


# -----------------------------------------
# CREATE TEMPORARY TEST DATA
# -----------------------------------------

@pytest.fixture
def setup_viewings(tmp_path, monkeypatch):

    property_obj = Property(
        id="PROP001",
        listing_type="rent",
        area="Canary Wharf",
        postcode="E14 5AB",
        price=2400,
        bedrooms=2,
        bathrooms=2,
        property_type="Apartment",
        furnished=True,
        available_from="2099-01-01",
        description="Test property.",
        features=["Balcony"],
    )

    test_file = tmp_path / "viewing_slots.json"

    slots = [
        {
            "slot_id": "SLOT001",
            "property_id": "PROP001",
            "date": "2099-06-10",
            "time": "14:00",
            "status": "available",
        },
        {
            "slot_id": "SLOT002",
            "property_id": "PROP001",
            "date": "2099-06-11",
            "time": "11:00",
            "status": "booked",
        },
    ]

    test_file.write_text(
        json.dumps(slots),
        encoding="utf-8",
    )

    # Redirect both modules to the temporary file
    monkeypatch.setattr(
        booking,
        "DATA_FILE",
        test_file,
    )

    monkeypatch.setattr(
        viewing_availability,
        "DATA_FILE",
        test_file,
    )

    return [property_obj], test_file


# -----------------------------------------
# TEST 1: AVAILABLE SLOTS
# -----------------------------------------

def test_available_slots(setup_viewings):

    properties, _ = setup_viewings

    result = viewing_availability.get_viewing_slots(
        properties,
        "PROP001",
    )

    assert result["status"] == "slots_found"
    assert len(result["slots"]) == 1
    assert result["slots"][0]["slot_id"] == "SLOT001"


# -----------------------------------------
# TEST 2: BOOKED SLOTS ARE EXCLUDED
# -----------------------------------------

def test_booked_slot_excluded(setup_viewings):

    properties, _ = setup_viewings

    result = viewing_availability.get_viewing_slots(
        properties,
        "PROP001",
        "2099-06-11",
    )

    assert result["status"] == "no_slots"
    assert result["slots"] == []


# -----------------------------------------
# TEST 3: SUCCESSFUL BOOKING
# -----------------------------------------

def test_successful_booking(
    setup_viewings,
    monkeypatch,
):

    properties, test_file = setup_viewings

    # Simulate typing CONFIRM
    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CONFIRM",
    )

    result = booking.book_viewing(
        properties,
        "PROP001",
        "SLOT001",
        "John Smith",
    )

    assert result["status"] == "confirmed"
    assert result["booking"]["booking_id"].startswith(
        "BOOK-"
    )

    saved_slots = json.loads(
        test_file.read_text(encoding="utf-8")
    )

    assert saved_slots[0]["status"] == "booked"
    assert saved_slots[0]["booking"]["customer_name"] == (
        "John Smith"
    )


# -----------------------------------------
# TEST 4: DOUBLE BOOKING PREVENTION
# -----------------------------------------

def test_double_booking(
    setup_viewings,
    monkeypatch,
):

    properties, _ = setup_viewings

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CONFIRM",
    )

    first = booking.book_viewing(
        properties,
        "PROP001",
        "SLOT001",
        "John Smith",
    )

    second = booking.book_viewing(
        properties,
        "PROP001",
        "SLOT001",
        "Sarah Jones",
    )

    assert first["status"] == "confirmed"
    assert second["status"] == "unavailable"


# -----------------------------------------
# TEST 5: CUSTOMER CANCELS BOOKING
# -----------------------------------------

def test_cancelled_booking(
    setup_viewings,
    monkeypatch,
):

    properties, test_file = setup_viewings

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CANCEL",
    )

    result = booking.book_viewing(
        properties,
        "PROP001",
        "SLOT001",
        "John Smith",
    )

    assert result["status"] == "cancelled"

    saved_slots = json.loads(
        test_file.read_text(encoding="utf-8")
    )

    assert saved_slots[0]["status"] == "available"


# -----------------------------------------
# TEST 6: WRONG PROPERTY ID
# -----------------------------------------

def test_invalid_property_booking(setup_viewings):

    properties, _ = setup_viewings

    result = booking.book_viewing(
        properties,
        "PROP999",
        "SLOT001",
        "John Smith",
    )

    assert result["status"] == "error"
