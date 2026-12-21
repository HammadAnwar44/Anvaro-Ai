
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app import database
from app.models import Property
from app.recommendation import recommend_properties
from app.property_details import get_property_details


UK_TIMEZONE = ZoneInfo("Europe/London")


# ---------------------------------------------
# 1. LOAD PROPERTIES FROM SQLITE
# ---------------------------------------------

def load_properties_db():
    """Read properties as our existing Property objects."""

    conn = database.get_connection()

    try:
        rows = conn.execute(
            "SELECT * FROM properties ORDER BY id"
        ).fetchall()

        import json

        return [
            Property(
                id=row["id"],
                listing_type=row["listing_type"],
                area=row["area"],
                postcode=row["postcode"],
                price=row["price"],
                bedrooms=row["bedrooms"],
                bathrooms=row["bathrooms"],
                property_type=row["property_type"],
                furnished=bool(row["furnished"]),
                available_from=row["available_from"],
                description=row["description"],
                features=json.loads(row["features"]),
            )
            for row in rows
        ]

    finally:
        conn.close()


# ---------------------------------------------
# 2. PROPERTY RECOMMENDATIONS
# ---------------------------------------------

def recommend_properties_db(arguments):
    """Use SQLite listings with our existing ranking engine."""

    properties = load_properties_db()

    return recommend_properties(
        properties,
        arguments,
    )


# ---------------------------------------------
# 3. PROPERTY DETAILS
# ---------------------------------------------

def get_property_details_db(property_id):
    """Retrieve a property from the SQLite database."""

    properties = load_properties_db()

    return get_property_details(
        properties,
        property_id,
    )


# ---------------------------------------------
# 4. VIEWING AVAILABILITY
# ---------------------------------------------

def get_viewing_slots_db(property_id, requested_date=None):

    property_id = property_id.strip().upper()

    if requested_date is not None:
        try:
            datetime.strptime(
                requested_date, "%Y-%m-%d"
            )
        except (ValueError, TypeError):
            return {
                "status": "invalid_date",
                "slots": [],
                "message": "Use YYYY-MM-DD.",
            }

    conn = database.get_connection()

    try:
        property_exists = conn.execute(
            "SELECT 1 FROM properties WHERE id = ?",
            (property_id,),
        ).fetchone()

        if not property_exists:
            return {
                "status": "property_not_found",
                "slots": [],
                "message": "Property not found.",
            }

        query = """
            SELECT slot_id, property_id, date, time
            FROM viewing_slots
            WHERE property_id = ?
              AND status = 'available'
        """

        parameters = [property_id]

        if requested_date:
            query += " AND date = ?"
            parameters.append(requested_date)

        query += " ORDER BY date, time"

        rows = conn.execute(
            query, parameters
        ).fetchall()

        now = datetime.now(UK_TIMEZONE)
        slots = []

        for row in rows:
            slot_datetime = datetime.strptime(
                f"{row['date']} {row['time']}",
                "%Y-%m-%d %H:%M",
            ).replace(tzinfo=UK_TIMEZONE)

            if slot_datetime <= now:
                continue

            slots.append({
                "slot_id": row["slot_id"],
                "date": row["date"],
                "time": row["time"],
            })

        return {
            "status": (
                "slots_found" if slots else "no_slots"
            ),
            "property_id": property_id,
            "timezone": "Europe/London",
            "slots": slots,
            "message": (
                "Fictional available viewing slots. "
                "No booking has been made."
            ),
        }

    finally:
        conn.close()


# ---------------------------------------------
# 5. BOOK A VIEWING — TRANSACTIONAL
# ---------------------------------------------

def book_viewing_db(property_id, slot_id, customer_name):

    property_id = property_id.strip().upper()
    slot_id = slot_id.strip().upper()
    customer_name = customer_name.strip()

    if not customer_name:
        return {
            "status": "error",
            "message": "Customer name is required.",
        }

    conn = database.get_connection()

    try:
        row = conn.execute(
            """
            SELECT slot_id, property_id, date, time, status
            FROM viewing_slots
            WHERE slot_id = ? AND property_id = ?
            """,
            (slot_id, property_id),
        ).fetchone()

        if row is None:
            return {
                "status": "error",
                "message": "Property and slot combination not found.",
            }

        if row["status"] != "available":
            return {
                "status": "unavailable",
                "message": "This slot is already booked or unavailable.",
            }

        slot_datetime = datetime.strptime(
            f"{row['date']} {row['time']}",
            "%Y-%m-%d %H:%M",
        ).replace(tzinfo=UK_TIMEZONE)

        if slot_datetime <= datetime.now(UK_TIMEZONE):
            return {
                "status": "unavailable",
                "message": "Cannot book a past viewing time.",
            }

        # Display booking details before changing anything
        print("\n--- CONFIRM SQLITE BOOKING ---")
        print(f"Property: {property_id}")
        print(f"Slot: {slot_id}")
        print(f"Date: {row['date']}")
        print(f"Time: {row['time']}")
        print(f"Customer: {customer_name}")

        confirmation = input(
            "\nType CONFIRM to book: "
        ).strip()

        if confirmation != "CONFIRM":
            return {
                "status": "cancelled",
                "message": "Booking cancelled. No changes made.",
            }

        # BEGIN IMMEDIATE reserves the SQLite write lock.
        # Check and update the slot within one transaction.
        conn.execute("BEGIN IMMEDIATE")

        updated = conn.execute(
            """
            UPDATE viewing_slots
            SET status = 'booked'
            WHERE slot_id = ?
              AND property_id = ?
              AND status = 'available'
              AND (date || ' ' || time) > ?
            """,
            (
                slot_id,
                property_id,
                datetime.now(UK_TIMEZONE).strftime(
                    "%Y-%m-%d %H:%M"
                ),
            ),
        )

        if updated.rowcount != 1:
            conn.rollback()
            return {
                "status": "unavailable",
                "message": "The slot is no longer available.",
            }

        booking_id = (
            "BOOK-" + uuid.uuid4().hex[:10].upper()
        )

        booking = {
            "booking_id": booking_id,
            "slot_id": slot_id,
            "property_id": property_id,
            "customer_name": customer_name,
            "date": row["date"],
            "time": row["time"],
            "created_at": datetime.now(
                timezone.utc
            ).isoformat(),
        }

        conn.execute(
            """
            INSERT INTO bookings (
                booking_id, slot_id, property_id,
                customer_name, date, time, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                booking["booking_id"],
                booking["slot_id"],
                booking["property_id"],
                booking["customer_name"],
                booking["date"],
                booking["time"],
                booking["created_at"],
            ),
        )

        conn.commit()

        return {
            "status": "confirmed",
            "message": "Fictional viewing booked in SQLite.",
            "booking": booking,
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# ---------------------------------------------
# 6. SAVE CUSTOMER LEAD
# ---------------------------------------------

def create_lead_db(details):

    name = (details.get("name") or "").strip()
    email = (details.get("email") or "").strip()
    listing_type = details.get("listing_type")
    area = (details.get("area") or "").strip()
    budget = details.get("max_price")
    bedrooms = details.get("min_bedrooms")
    property_id = (
        details.get("property_id") or ""
    ).strip().upper() or None

    if not name:
        return {
            "status": "error",
            "message": "Customer name is required.",
        }

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return {
            "status": "error",
            "message": "Invalid email address.",
        }

    if listing_type not in ("rent", "sale"):
        return {
            "status": "error",
            "message": "Specify rent or sale.",
        }

    if budget is not None and (
        type(budget) is not int or budget < 0
    ):
        return {
            "status": "error",
            "message": "Invalid budget.",
        }

    if bedrooms is not None and (
        type(bedrooms) is not int or bedrooms < 0
    ):
        return {
            "status": "error",
            "message": "Invalid bedroom count.",
        }

    conn = database.get_connection()

    try:
        if property_id:
            property_row = conn.execute(
                """
                SELECT listing_type
                FROM properties
                WHERE id = ?
                """,
                (property_id,),
            ).fetchone()

            if property_row is None:
                return {
                    "status": "error",
                    "message": "Property not found.",
                }

            if property_row["listing_type"] != listing_type:
                return {
                    "status": "error",
                    "message": "Property listing type mismatch.",
                }

        print("\n--- CONFIRM SQLITE LEAD ---")
        print(f"Name: {name}")
        print(f"Email: {email}")
        print(f"Looking to: {listing_type}")
        print(f"Area: {area or 'Not specified'}")
        print(f"Budget: {budget}")
        print(f"Bedrooms: {bedrooms}")
        print(f"Property: {property_id or 'Not specified'}")

        confirmation = input(
            "\nType CONFIRM to save lead: "
        ).strip()

        if confirmation != "CONFIRM":
            return {
                "status": "cancelled",
                "message": "Lead not saved.",
            }

        lead_id = (
            "LEAD-" + uuid.uuid4().hex[:10].upper()
        )

        with conn:
            conn.execute(
                """
                INSERT INTO leads (
                    lead_id, name, email, listing_type,
                    area, max_price, min_bedrooms,
                    property_id, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    name,
                    email,
                    listing_type,
                    area or None,
                    budget,
                    bedrooms,
                    property_id,
                    "new",
                    datetime.now(
                        timezone.utc
                    ).isoformat(),
                ),
            )

        return {
            "status": "saved",
            "lead_id": lead_id,
            "message": "Fictional lead saved in SQLite.",
        }

    finally:
        conn.close()
