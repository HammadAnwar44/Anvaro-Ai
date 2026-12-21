
import json
import os
import tempfile
import uuid

from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app.viewing_availability import load_viewing_slots


# ---------------------------------------------
# 1. CONFIGURATION
# ---------------------------------------------

DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "viewing_slots.json"
)

UK_TIMEZONE = ZoneInfo("Europe/London")


# ---------------------------------------------
# 2. SAVE VIEWING SLOTS
# ---------------------------------------------

def save_viewing_slots(slots):
    """
    Save updated slots to a temporary file first,
    then replace the original JSON file.

    This reduces the risk of a partially written file.
    """

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=DATA_FILE.parent,
            suffix=".tmp",
            delete=False,
        ) as file:

            temporary_path = Path(file.name)

            json.dump(slots, file, indent=2)

        os.replace(temporary_path, DATA_FILE)

    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


# ---------------------------------------------
# 3. BOOK A VIEWING
# ---------------------------------------------

def book_viewing(
    properties,
    property_id,
    slot_id,
    customer_name,
):
    """
    Book a fictional viewing after explicit
    confirmation in the VS Code terminal.

    Returns booking details or an error.
    """

    property_id = property_id.strip().upper()
    slot_id = slot_id.strip().upper()
    customer_name = customer_name.strip()

    # Validate customer name
    if not customer_name:
        return {
            "status": "error",
            "message": "Customer name is required.",
        }

    # Validate property
    property_exists = any(
        item.id.upper() == property_id
        for item in properties
    )

    if not property_exists:
        return {
            "status": "error",
            "message": "Property not found.",
        }

    slots = load_viewing_slots()

    # Find the requested slot
    selected_slot = next(
        (
            slot for slot in slots
            if slot["slot_id"].upper() == slot_id
        ),
        None,
    )

    if selected_slot is None:
        return {
            "status": "error",
            "message": "Viewing slot not found.",
        }

    # Ensure the slot belongs to this property
    if selected_slot["property_id"].upper() != property_id:
        return {
            "status": "error",
            "message": (
                "This viewing slot belongs "
                "to a different property."
            ),
        }

    # Check that the slot is available
    if selected_slot["status"] != "available":
        return {
            "status": "unavailable",
            "message": (
                "This viewing slot has already been "
                "booked or is unavailable."
            ),
        }

    # Do not allow a booking in the past
    viewing_datetime = datetime.strptime(
        selected_slot["date"] + " " + selected_slot["time"],
        "%Y-%m-%d %H:%M",
    ).replace(tzinfo=UK_TIMEZONE)

    if viewing_datetime <= datetime.now(UK_TIMEZONE):
        return {
            "status": "unavailable",
            "message": "Cannot book a past viewing time.",
        }

    # -----------------------------------------
    # Require confirmation from the customer
    # -----------------------------------------

    print("\n--- CONFIRM VIEWING ---")
    print(f"Property: {property_id}")
    print(f"Slot: {slot_id}")
    print(f"Date: {selected_slot['date']}")
    print(f"Time: {selected_slot['time']}")
    print(f"Customer: {customer_name}")

    confirmation = input(
        "\nType CONFIRM to book this viewing: "
    ).strip()

    if confirmation != "CONFIRM":
        return {
            "status": "cancelled",
            "message": (
                "Booking was not confirmed. "
                "No changes were made."
            ),
        }

    # Re-read the data after confirmation
    slots = load_viewing_slots()

    selected_slot = next(
        (
            slot for slot in slots
            if slot["slot_id"].upper() == slot_id
            and slot["property_id"].upper() == property_id
        ),
        None,
    )

    if (
        selected_slot is None
        or selected_slot["status"] != "available"
    ):
        return {
            "status": "unavailable",
            "message": (
                "The viewing slot is no longer available."
            ),
        }

    # Generate a unique booking reference
    booking_id = "BOOK-" + uuid.uuid4().hex[:10].upper()

    # Store the fictional booking
    booking = {
        "booking_id": booking_id,
        "customer_name": customer_name,
        "property_id": property_id,
        "slot_id": slot_id,
        "date": selected_slot["date"],
        "time": selected_slot["time"],
        "created_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    # Change slot status
    selected_slot["status"] = "booked"
    selected_slot["booking"] = booking

    # Save the updated data
    save_viewing_slots(slots)

    return {
        "status": "confirmed",
        "message": (
            "Fictional viewing booking created successfully."
        ),
        "booking": booking,
    }
