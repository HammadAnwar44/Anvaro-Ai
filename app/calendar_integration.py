
import json

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo


# ---------------------------------------------
# 1. CONFIGURATION
# ---------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

CALENDAR_FILE = (
    BASE_DIR / "data" / "demo_calendar.json"
)

UK_TIMEZONE = ZoneInfo("Europe/London")


# ---------------------------------------------
# 2. CALENDAR PROVIDER INTERFACE
# ---------------------------------------------

class CalendarProvider(Protocol):
    """
    Interface for future calendar providers.

    Later, Google Calendar or Microsoft Outlook
    can implement these same methods.
    """

    def get_slots(self, agency_id, property_id):
        ...

    def get_busy_events(self, agency_id):
        ...


# ---------------------------------------------
# 3. FICTIONAL CALENDAR PROVIDER
# ---------------------------------------------

class MockCalendarProvider:
    """
    Read fictional calendar information from JSON.

    Does not access real customer calendars.
    Does not create or change appointments.
    """

    def __init__(self, file_path=CALENDAR_FILE):
        self.file_path = Path(file_path)

    def load_data(self):

        with self.file_path.open(
            "r",
            encoding="utf-8",
        ) as file:
            data = json.load(file)

        if not isinstance(data, dict):
            raise ValueError(
                "Calendar data must be a JSON object."
            )

        slots = data.get("slots")
        events = data.get("busy_events")

        if not isinstance(slots, list):
            raise ValueError(
                "Calendar slots must be a list."
            )

        if not isinstance(events, list):
            raise ValueError(
                "Busy events must be a list."
            )

        return data

    def get_slots(self, agency_id, property_id):

        data = self.load_data()

        return [
            slot
            for slot in data["slots"]
            if slot["agency_id"] == agency_id
            and slot["property_id"] == property_id
        ]

    def get_busy_events(self, agency_id):

        data = self.load_data()

        return [
            event
            for event in data["busy_events"]
            if event["agency_id"] == agency_id
        ]


# ---------------------------------------------
# 4. TIME CONVERSION
# ---------------------------------------------

def parse_event_time(value):
    """
    Parse an offset-aware ISO datetime.

    Calendar event timestamps must include
    a timezone offset or Z.
    """

    value = value.replace("Z", "+00:00")

    result = datetime.fromisoformat(value)

    if result.tzinfo is None:
        raise ValueError(
            "Calendar event timestamp requires a timezone."
        )

    return result.astimezone(timezone.utc)


def get_slot_interval(slot):
    """
    Convert a fictional local UK slot to
    start and end UTC datetimes.
    """

    local_start = datetime.strptime(
        slot["date"] + " " + slot["time"],
        "%Y-%m-%d %H:%M",
    ).replace(tzinfo=UK_TIMEZONE)

    duration = slot["duration_minutes"]

    if (
        type(duration) is not int
        or duration <= 0
        or duration > 240
    ):
        raise ValueError(
            "Slot duration must be 1-240 minutes."
        )

    start = local_start.astimezone(timezone.utc)

    end = start + timedelta(minutes=duration)

    return start, end


# ---------------------------------------------
# 5. CHECK TIME CONFLICTS
# ---------------------------------------------

def intervals_overlap(start_a, end_a, start_b, end_b):
    """
    Two intervals overlap when each starts
    before the other one ends.

    Back-to-back appointments do not overlap.
    """

    return start_a < end_b and start_b < end_a


# ---------------------------------------------
# 6. CHECK CALENDAR AVAILABILITY
# ---------------------------------------------

def get_available_calendar_slots(
    provider,
    agency_id,
    property_id,
    now=None,
):
    """
    Find fictional viewing slots which:

    - Belong to the specified agency/property.
    - Have available status.
    - Start in the future.
    - Do not conflict with busy calendar events.

    This does not book or reserve any slot.
    """

    if not agency_id or not property_id:
        return {
            "status": "invalid_request",
            "slots": [],
            "message": (
                "Agency ID and property ID are required."
            ),
        }

    if now is None:
        now = datetime.now(timezone.utc)

    if now.tzinfo is None:
        raise ValueError(
            "The current time must include a timezone."
        )

    now_utc = now.astimezone(timezone.utc)

    candidate_slots = provider.get_slots(
        agency_id,
        property_id,
    )

    busy_events = provider.get_busy_events(
        agency_id
    )

    busy_intervals = []

    for event in busy_events:

        busy_start = parse_event_time(
            event["start"]
        )

        busy_end = parse_event_time(
            event["end"]
        )

        if busy_end <= busy_start:
            raise ValueError(
                "Busy event ends before or at its start."
            )

        busy_intervals.append(
            (busy_start, busy_end)
        )

    available = []

    for slot in candidate_slots:

        if slot["status"] != "available":
            continue

        start, end = get_slot_interval(slot)

        if start <= now_utc:
            continue

        is_busy = any(
            intervals_overlap(
                start,
                end,
                busy_start,
                busy_end,
            )
            for busy_start, busy_end in busy_intervals
        )

        if is_busy:
            continue

        available.append({
            "slot_id": slot["slot_id"],
            "agency_id": agency_id,
            "property_id": property_id,
            "date": slot["date"],
            "time": slot["time"],
            "duration_minutes": slot[
                "duration_minutes"
            ],
        })

    available.sort(
        key=lambda item: (
            item["date"],
            item["time"],
            item["slot_id"],
        )
    )

    return {
        "status": (
            "slots_found" if available else "no_slots"
        ),
        "agency_id": agency_id,
        "property_id": property_id,
        "timezone": "Europe/London",
        "slots": available,
        "message": (
            "These are simulated conflict-free slots. "
            "Availability is not reserved or confirmed."
        ),
    }


# ---------------------------------------------
# 7. LOCAL TERMINAL DEMONSTRATION
# ---------------------------------------------

def main():

    provider = MockCalendarProvider()

    print("=" * 50)
    print("AI ESTATE AGENT - CALENDAR INTEGRATION")
    print("=" * 50)

    agency_id = "AGENCY001"
    property_id = "AG001"

    result = get_available_calendar_slots(
        provider,
        agency_id,
        property_id,
    )

    print("\nAgency:", agency_id)
    print("Property:", property_id)
    print("Status:", result["status"])

    print("\nAvailable fictional viewing slots:")

    for slot in result["slots"]:
        print(
            f"{slot['slot_id']} | "
            f"{slot['date']} | "
            f"{slot['time']} | "
            f"{slot['duration_minutes']} minutes"
        )

    if not result["slots"]:
        print("No available slots.")

    print("\nNo appointments were booked.")


if __name__ == "__main__":
    main()
