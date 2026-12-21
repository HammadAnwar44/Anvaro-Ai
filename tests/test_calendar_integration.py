
import json

from datetime import datetime, timezone

import pytest

from app.calendar_integration import (
    MockCalendarProvider,
    get_available_calendar_slots,
    intervals_overlap,
    parse_event_time,
)


# ---------------------------------------------
# 1. FICTIONAL TEST CALENDAR
# ---------------------------------------------

@pytest.fixture
def calendar_provider(tmp_path):

    data = {
        "slots": [
            {
                "slot_id": "CAL001",
                "agency_id": "AGENCY001",
                "property_id": "AG001",
                "date": "2099-06-10",
                "time": "14:00",
                "duration_minutes": 30,
                "status": "available",
            },
            {
                "slot_id": "CAL002",
                "agency_id": "AGENCY001",
                "property_id": "AG001",
                "date": "2099-06-10",
                "time": "15:00",
                "duration_minutes": 30,
                "status": "available",
            },
            {
                "slot_id": "CAL003",
                "agency_id": "AGENCY001",
                "property_id": "AG001",
                "date": "2099-06-11",
                "time": "11:00",
                "duration_minutes": 30,
                "status": "booked",
            },
            {
                "slot_id": "CAL004",
                "agency_id": "AGENCY002",
                "property_id": "AG001",
                "date": "2099-06-10",
                "time": "14:00",
                "duration_minutes": 30,
                "status": "available",
            },
        ],
        "busy_events": [
            {
                "event_id": "EVENT001",
                "agency_id": "AGENCY001",
                "start": "2099-06-10T13:00:00Z",
                "end": "2099-06-10T13:30:00Z",
            }
        ],
    }

    file_path = tmp_path / "calendar.json"

    file_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    return MockCalendarProvider(file_path)


# ---------------------------------------------
# 2. FIXED TIME FOR TESTING
# ---------------------------------------------

@pytest.fixture
def test_now():
    return datetime(
        2099, 6, 1, 12, 0,
        tzinfo=timezone.utc,
    )


# ---------------------------------------------
# TEST 1: AVAILABLE VIEWING
# ---------------------------------------------

def test_available_slot(calendar_provider, test_now):

    result = get_available_calendar_slots(
        calendar_provider,
        "AGENCY001",
        "AG001",
        now=test_now,
    )

    assert result["status"] == "slots_found"

    ids = [
        slot["slot_id"]
        for slot in result["slots"]
    ]

    assert ids == ["CAL002"]


# ---------------------------------------------
# TEST 2: BUSY TIME EXCLUDED
# ---------------------------------------------

def test_busy_time_excluded(
    calendar_provider,
    test_now,
):

    result = get_available_calendar_slots(
        calendar_provider,
        "AGENCY001",
        "AG001",
        now=test_now,
    )

    ids = [
        slot["slot_id"]
        for slot in result["slots"]
    ]

    assert "CAL001" not in ids


# ---------------------------------------------
# TEST 3: BOOKED SLOT EXCLUDED
# ---------------------------------------------

def test_booked_slot_excluded(
    calendar_provider,
    test_now,
):

    result = get_available_calendar_slots(
        calendar_provider,
        "AGENCY001",
        "AG001",
        now=test_now,
    )

    ids = [
        slot["slot_id"]
        for slot in result["slots"]
    ]

    assert "CAL003" not in ids


# ---------------------------------------------
# TEST 4: AGENCY SEPARATION
# ---------------------------------------------

def test_agency_separation(
    calendar_provider,
    test_now,
):

    result = get_available_calendar_slots(
        calendar_provider,
        "AGENCY002",
        "AG001",
        now=test_now,
    )

    ids = [
        slot["slot_id"]
        for slot in result["slots"]
    ]

    # Agency A's busy event must not
    # block Agency B's fictional slot.
    assert ids == ["CAL004"]


# ---------------------------------------------
# TEST 5: BACK-TO-BACK APPOINTMENTS
# ---------------------------------------------

def test_back_to_back_is_not_overlap():

    start_a = datetime.fromisoformat(
        "2099-06-10T14:00:00+00:00"
    )

    end_a = datetime.fromisoformat(
        "2099-06-10T14:30:00+00:00"
    )

    start_b = datetime.fromisoformat(
        "2099-06-10T14:30:00+00:00"
    )

    end_b = datetime.fromisoformat(
        "2099-06-10T15:00:00+00:00"
    )

    assert not intervals_overlap(
        start_a,
        end_a,
        start_b,
        end_b,
    )


# ---------------------------------------------
# TEST 6: MISSING AGENCY
# ---------------------------------------------

def test_missing_agency(
    calendar_provider,
    test_now,
):

    result = get_available_calendar_slots(
        calendar_provider,
        "",
        "AG001",
        now=test_now,
    )

    assert result["status"] == "invalid_request"


# ---------------------------------------------
# TEST 7: REJECT TIME WITHOUT TIMEZONE
# ---------------------------------------------

def test_timezone_required():

    with pytest.raises(ValueError):
        parse_event_time(
            "2099-06-10T14:00:00"
        )


# ---------------------------------------------
# TEST 8: NO MATCHING PROPERTY
# ---------------------------------------------

def test_no_property_slots(
    calendar_provider,
    test_now,
):

    result = get_available_calendar_slots(
        calendar_provider,
        "AGENCY001",
        "NOT_FOUND",
        now=test_now,
    )

    assert result["status"] == "no_slots"
    assert result["slots"] == []
