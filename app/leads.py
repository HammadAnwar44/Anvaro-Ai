
import json
import os
import re
import tempfile
import uuid

from datetime import datetime, timezone
from pathlib import Path


# ---------------------------------------------
# 1. FILE CONFIGURATION
# ---------------------------------------------

DATA_FILE = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "leads.json"
)


# ---------------------------------------------
# 2. LOAD EXISTING LEADS
# ---------------------------------------------

def load_leads():
    """
    Load existing leads from JSON.

    If the file does not exist or is empty,
    return an empty list.
    """

    if not DATA_FILE.exists():
        return []

    with open(DATA_FILE, "r", encoding="utf-8") as file:
        content = file.read().strip()

    if not content:
        return []

    try:
        data = json.loads(content)

    except json.JSONDecodeError as error:
        raise ValueError(
            "leads.json contains invalid JSON. "
            "Please check the file."
        ) from error

    if not isinstance(data, list):
        raise ValueError(
            "leads.json must contain a JSON list."
        )

    return data


# ---------------------------------------------
# 3. SAVE LEADS
# ---------------------------------------------

def save_leads(leads):
    """
    Save leads safely using a temporary file.

    The original file is replaced only after
    the new JSON file has been written.
    """

    DATA_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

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

            json.dump(
                leads,
                file,
                indent=2,
                ensure_ascii=False,
            )

            file.flush()
            os.fsync(file.fileno())

        os.replace(
            temporary_path,
            DATA_FILE,
        )

    finally:
        if (
            temporary_path is not None
            and temporary_path.exists()
        ):
            temporary_path.unlink()


# ---------------------------------------------
# 4. VALIDATE CUSTOMER DETAILS
# ---------------------------------------------

def validate_lead_details(properties, details):
    """
    Validate fictional customer details.

    Returns an error message or None if valid.
    """

    name = (details.get("name") or "").strip()
    email = (details.get("email") or "").strip()
    listing_type = details.get("listing_type")

    budget = details.get("max_price")
    bedrooms = details.get("min_bedrooms")

    property_id = (
        details.get("property_id") or ""
    ).strip().upper()

    if not name:
        return "Customer name is required."

    if not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        email,
    ):
        return "A valid email address is required."

    if listing_type not in ("rent", "sale"):
        return "Listing type must be rent or sale."

    if budget is not None:
        if (
            type(budget) is not int
            or budget < 0
        ):
            return "Budget must be a non-negative integer."

    if bedrooms is not None:
        if (
            type(bedrooms) is not int
            or bedrooms < 0
        ):
            return "Bedrooms must be a non-negative integer."

    if property_id:

        selected_property = next(
            (
                item
                for item in properties
                if item.id.upper() == property_id
            ),
            None,
        )

        if selected_property is None:
            return "Property ID was not found."

        if selected_property.listing_type != listing_type:
            return (
                "Property listing type does not match "
                "the customer's requirements."
            )

    return None


# ---------------------------------------------
# 5. CREATE A NEW CUSTOMER LEAD
# ---------------------------------------------

def create_lead(properties, details):
    """
    Save a fictional customer lead.

    Customer must type CONFIRM before saving.
    """

    error = validate_lead_details(
        properties,
        details,
    )

    if error:
        return {
            "status": "error",
            "message": error,
        }

    name = details["name"].strip()
    email = details["email"].strip()

    listing_type = details["listing_type"]

    area = (
        details.get("area") or ""
    ).strip()

    budget = details.get("max_price")
    bedrooms = details.get("min_bedrooms")

    property_id = (
        details.get("property_id") or ""
    ).strip().upper()

    # Display details before saving
    print("\n--- CONFIRM LEAD DETAILS ---")
    print(f"Name: {name}")
    print(f"Email: {email}")
    print(f"Looking to: {listing_type}")
    print(f"Area: {area or 'Not specified'}")
    print(
        f"Budget: "
        f"{budget if budget is not None else 'Not specified'}"
    )
    print(
        f"Bedrooms: "
        f"{bedrooms if bedrooms is not None else 'Not specified'}"
    )
    print(
        f"Interested property: "
        f"{property_id or 'Not specified'}"
    )

    # Explicit confirmation
    confirmation = input(
        "\nType CONFIRM to save this fictional lead: "
    ).strip()

    if confirmation != "CONFIRM":
        return {
            "status": "cancelled",
            "message": (
                "Lead was not saved. "
                "No changes were made."
            ),
        }

    # Create fictional lead record
    lead = {
        "lead_id": (
            "LEAD-"
            + uuid.uuid4().hex[:10].upper()
        ),
        "name": name,
        "email": email,
        "listing_type": listing_type,
        "area": area or None,
        "max_price": budget,
        "min_bedrooms": bedrooms,
        "property_id": property_id or None,
        "status": "new",
        "created_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    # Load existing leads and append new one
    leads = load_leads()

    leads.append(lead)

    # Save to JSON
    save_leads(leads)

    return {
        "status": "saved",
        "lead_id": lead["lead_id"],
        "message": (
            "Fictional customer lead "
            "saved successfully."
        ),
    }
