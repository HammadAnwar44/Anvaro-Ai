
import sqlite3
from pathlib import Path


# -----------------------------------------
# DATABASE LOCATION
# -----------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

DATABASE_PATH = BASE_DIR / "data" / "estate_agent.db"


# -----------------------------------------
# DATABASE CONNECTION
# -----------------------------------------

def get_connection():
    """
    Open a connection to our SQLite database.
    """

    DATABASE_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=10
    )

    # Allows rows to be accessed by column name
    connection.row_factory = sqlite3.Row

    # Enable relationship checks
    connection.execute("PRAGMA foreign_keys = ON")

    return connection


# -----------------------------------------
# CREATE DATABASE TABLES
# -----------------------------------------

def initialize_database():
    """
    Create all database tables if they
    do not already exist.
    """

    connection = get_connection()

    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS properties (
                id TEXT PRIMARY KEY,
                listing_type TEXT NOT NULL
                    CHECK(listing_type IN ('rent', 'sale')),
                area TEXT NOT NULL,
                postcode TEXT NOT NULL,
                price INTEGER NOT NULL
                    CHECK(price >= 0),
                bedrooms INTEGER NOT NULL
                    CHECK(bedrooms >= 0),
                bathrooms INTEGER NOT NULL
                    CHECK(bathrooms >= 0),
                property_type TEXT NOT NULL,
                furnished INTEGER NOT NULL
                    CHECK(furnished IN (0, 1)),
                available_from TEXT NOT NULL,
                description TEXT NOT NULL,
                features TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS viewing_slots (
                slot_id TEXT PRIMARY KEY,
                property_id TEXT NOT NULL,
                date TEXT NOT NULL,
                time TEXT NOT NULL,
                status TEXT NOT NULL
                    CHECK(status IN (
                        'available',
                        'booked',
                        'unavailable'
                    )),
                FOREIGN KEY(property_id)
                    REFERENCES properties(id)
            );

            CREATE TABLE IF NOT EXISTS bookings (
                booking_id TEXT PRIMARY KEY,
                slot_id TEXT NOT NULL UNIQUE,
                property_id TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                date TEXT NOT NULL,
                time TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(slot_id)
                    REFERENCES viewing_slots(slot_id),
                FOREIGN KEY(property_id)
                    REFERENCES properties(id)
            );

            CREATE TABLE IF NOT EXISTS leads (
                lead_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                listing_type TEXT NOT NULL
                    CHECK(listing_type IN ('rent', 'sale')),
                area TEXT,
                max_price INTEGER,
                min_bedrooms INTEGER,
                property_id TEXT,
                status TEXT NOT NULL DEFAULT 'new',
                created_at TEXT NOT NULL,
                FOREIGN KEY(property_id)
                    REFERENCES properties(id)
            );

            CREATE INDEX IF NOT EXISTS idx_properties_search
            ON properties(listing_type, area, price);

            CREATE INDEX IF NOT EXISTS idx_slots_property
            ON viewing_slots(property_id, date, status);

            CREATE INDEX IF NOT EXISTS idx_leads_email
            ON leads(email);
        """)

        connection.commit()

    finally:
        connection.close()


# -----------------------------------------
# DATABASE SUMMARY
# -----------------------------------------

def show_database_summary():
    """
    Show how many records exist in each table.
    """

    connection = get_connection()

    try:
        tables = [
            "properties",
            "viewing_slots",
            "bookings",
            "leads",
        ]

        print("\n--- DATABASE SUMMARY ---")

        for table in tables:
            cursor = connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            )

            count = cursor.fetchone()[0]

            print(f"{table}: {count} records")

    finally:
        connection.close()


# -----------------------------------------
# RUN DIRECTLY
# -----------------------------------------

def main():
    initialize_database()

    print("SQLite database initialised successfully.")
    print(f"Location: {DATABASE_PATH}")

    show_database_summary()


if __name__ == "__main__":
    main()
