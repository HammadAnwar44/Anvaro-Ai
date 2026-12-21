
import json

from app.database import (
    BASE_DIR,
    get_connection,
    initialize_database,
    show_database_summary,
)


# -----------------------------------------
# READ JSON FILES
# -----------------------------------------

def read_json(filename, optional=False):
    """
    Read a JSON list from the data folder.

    Missing optional files and empty optional
    files are treated as empty lists.
    """

    path = BASE_DIR / "data" / filename

    if not path.exists():
        if optional:
            return []

        raise FileNotFoundError(
            f"Required file not found: {path}"
        )

    content = path.read_text(
        encoding="utf-8"
    ).strip()

    if not content and optional:
        return []

    data = json.loads(content)

    if not isinstance(data, list):
        raise ValueError(
            f"{filename} must contain a JSON list."
        )

    return data


# -----------------------------------------
# MIGRATE PROPERTIES
# -----------------------------------------

def migrate_properties(connection, properties):

    for item in properties:
        connection.execute(
            """
            INSERT OR IGNORE INTO properties (
                id, listing_type, area, postcode,
                price, bedrooms, bathrooms,
                property_type, furnished,
                available_from, description, features
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["id"],
                item["listing_type"],
                item["area"],
                item["postcode"],
                item["price"],
                item["bedrooms"],
                item["bathrooms"],
                item["property_type"],
                int(item["furnished"]),
                item["available_from"],
                item["description"],
                json.dumps(item["features"]),
            )
        )


# -----------------------------------------
# MIGRATE VIEWING SLOTS
# -----------------------------------------

def migrate_slots(connection, slots):

    for slot in slots:
        connection.execute(
            """
            INSERT OR IGNORE INTO viewing_slots (
                slot_id, property_id,
                date, time, status
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                slot["slot_id"],
                slot["property_id"],
                slot["date"],
                slot["time"],
                slot["status"],
            )
        )


# -----------------------------------------
# MIGRATE EXISTING BOOKINGS
# -----------------------------------------

def migrate_bookings(connection, slots):

    for slot in slots:

        booking = slot.get("booking")

        if not booking:
            continue

        connection.execute(
            """
            INSERT OR IGNORE INTO bookings (
                booking_id, slot_id, property_id,
                customer_name, date, time, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                booking["booking_id"],
                slot["slot_id"],
                slot["property_id"],
                booking["customer_name"],
                slot["date"],
                slot["time"],
                booking["created_at"],
            )
        )


# -----------------------------------------
# MIGRATE LEADS
# -----------------------------------------

def migrate_leads(connection, leads):

    for lead in leads:
        connection.execute(
            """
            INSERT OR IGNORE INTO leads (
                lead_id, name, email,
                listing_type, area, max_price,
                min_bedrooms, property_id,
                status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lead["lead_id"],
                lead["name"],
                lead["email"],
                lead["listing_type"],
                lead.get("area"),
                lead.get("max_price"),
                lead.get("min_bedrooms"),
                lead.get("property_id"),
                lead.get("status", "new"),
                lead["created_at"],
            )
        )


# -----------------------------------------
# RUN MIGRATION
# -----------------------------------------

def main():

    print("=" * 50)
    print("AI ESTATE AGENT - JSON TO SQLITE MIGRATION")
    print("=" * 50)

    print("\nReading JSON files...")

    properties = read_json("properties.json")
    slots = read_json("viewing_slots.json")
    leads = read_json(
        "leads.json",
        optional=True
    )

    print(f"Properties loaded: {len(properties)}")
    print(f"Viewing slots loaded: {len(slots)}")
    print(f"Leads loaded: {len(leads)}")

    initialize_database()

    connection = get_connection()

    try:
        # All imports run in one database transaction.
        # A failed import rolls back this batch.
        with connection:
            migrate_properties(connection, properties)
            migrate_slots(connection, slots)
            migrate_bookings(connection, slots)
            migrate_leads(connection, leads)

    finally:
        connection.close()

    print("\nMigration completed successfully!")

    show_database_summary()


if __name__ == "__main__":
    main()
