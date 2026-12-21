
import json
from datetime import date, datetime
from pathlib import Path


DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "viewing_slots.json"
)


def load_viewing_slots():
    """Load fictional viewing slots from JSON."""

    with open(DATA_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def get_viewing_slots(properties, property_id, requested_date=None):
    """
    Return available future viewing slots for a property.

    This is fictional local data, not a live calendar.
    No bookings are created or modified.
    """

    property_id = property_id.strip().upper()

    # Check property exists
    property_exists = any(
        property_obj.id.upper() == property_id
        for property_obj in properties
    )

    if not property_exists:
        return {
            "status": "property_not_found",
            "property_id": property_id,
            "slots": [],
            "message": "Property does not exist.",
        }

    # Validate optional date
    if requested_date is not None:
        try:
            date.fromisoformat(requested_date)
        except (ValueError, TypeError):
            return {
                "status": "invalid_date",
                "property_id": property_id,
                "slots": [],
                "message": "Use YYYY-MM-DD date format.",
            }

    all_slots = load_viewing_slots()
    today = date.today()

    available_slots = []

    for slot in all_slots:

        if slot["property_id"].upper() != property_id:
            continue

        if slot["status"] != "available":
            continue

        slot_date = date.fromisoformat(slot["date"])

        # Never offer a past date
        if slot_date < today:
            continue

        if requested_date is not None:
            if slot["date"] != requested_date:
                continue

        available_slots.append({
            "slot_id": slot["slot_id"],
            "date": slot["date"],
            "time": slot["time"],
        })

    # Sort by date and time
    available_slots.sort(
        key=lambda slot: (
            slot["date"],
            slot["time"],
        )
    )

    if not available_slots:
        return {
            "status": "no_slots",
            "property_id": property_id,
            "slots": [],
            "message": (
                "No available fictional viewing slots "
                "match this request."
            ),
        }

    return {
        "status": "slots_found",
        "property_id": property_id,
        "timezone": "Europe/London",
        "slots": available_slots,
        "message": (
            "These are fictional viewing slots. "
            "They have not been reserved or booked."
        ),
    }
