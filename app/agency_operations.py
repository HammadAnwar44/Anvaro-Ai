
import hmac
import json
import re
import sqlite3
import uuid

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import database
from app.agency_auth import hash_secret


UK = ZoneInfo("Europe/London")


class AgencyPermissionError(Exception):
    pass


# ---------------------------------------------
# 1. CREATE AGENCY-SPECIFIC TABLES
# ---------------------------------------------

def initialize_operations():

    conn = database.get_connection()

    try:
        with conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS agency_slots (
                    agency_id TEXT NOT NULL,
                    slot_id TEXT NOT NULL,
                    property_id TEXT NOT NULL,
                    date TEXT NOT NULL,
                    time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'available'
                        CHECK(status IN (
                            'available',
                            'booked',
                            'unavailable'
                        )),

                    PRIMARY KEY(agency_id, slot_id),

                    FOREIGN KEY(agency_id, property_id)
                        REFERENCES agency_properties(
                            agency_id, property_id
                        )
                );

                CREATE TABLE IF NOT EXISTS agency_bookings (
                    booking_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    slot_id TEXT NOT NULL,
                    property_id TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    date TEXT NOT NULL,
                    time TEXT NOT NULL,
                    created_at TEXT NOT NULL,

                    UNIQUE(agency_id, slot_id),

                    FOREIGN KEY(agency_id, slot_id)
                        REFERENCES agency_slots(
                            agency_id, slot_id
                        ),

                    FOREIGN KEY(agency_id, property_id)
                        REFERENCES agency_properties(
                            agency_id, property_id
                        )
                );

                CREATE TABLE IF NOT EXISTS agency_leads (
                    lead_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    listing_type TEXT NOT NULL
                        CHECK(listing_type IN ('rent', 'sale')),
                    area TEXT,
                    max_price INTEGER
                        CHECK(max_price IS NULL OR max_price >= 0),
                    min_bedrooms INTEGER
                        CHECK(min_bedrooms IS NULL OR min_bedrooms >= 0),
                    property_id TEXT,
                    status TEXT NOT NULL DEFAULT 'new',
                    created_at TEXT NOT NULL,

                    FOREIGN KEY(agency_id)
                        REFERENCES agencies(agency_id),

                    FOREIGN KEY(agency_id, property_id)
                        REFERENCES agency_properties(
                            agency_id, property_id
                        )
                );

                CREATE INDEX IF NOT EXISTS idx_agency_slots
                ON agency_slots(agency_id, property_id, date);

                CREATE INDEX IF NOT EXISTS idx_agency_leads
                ON agency_leads(agency_id, created_at);
            """)

    finally:
        conn.close()


# ---------------------------------------------
# 2. VERIFY AGENCY INSIDE DATABASE CONNECTION
# ---------------------------------------------

def verified_agency(conn, api_key):
    """
    Verify the access key using the same database
    connection as the protected operation.
    """

    if not isinstance(api_key, str):
        raise AgencyPermissionError("Authentication required.")

    match = re.fullmatch(
        r"agk_([0-9a-f]{24})_([A-Za-z0-9_-]{20,})",
        api_key,
    )

    if not match:
        raise AgencyPermissionError("Invalid access key.")

    key_id, secret = match.groups()

    row = conn.execute(
        """
        SELECT agency_id, salt, key_hash, revoked
        FROM agency_credentials
        WHERE key_id = ?
        """,
        (key_id,),
    ).fetchone()

    if row is None or row["revoked"]:
        raise AgencyPermissionError("Access denied.")

    candidate = hash_secret(secret, row["salt"])

    if not hmac.compare_digest(
        candidate,
        row["key_hash"],
    ):
        raise AgencyPermissionError("Access denied.")

    return row["agency_id"]


# ---------------------------------------------
# 3. AGENCY OPERATIONS SERVICE
# ---------------------------------------------

class AgencyOperations:

    def __init__(self, api_key):
        self._api_key = api_key

        conn = database.get_connection()

        try:
            self._agency_id = verified_agency(
                conn, api_key
            )
        finally:
            conn.close()

    @property
    def agency_id(self):
        return self._agency_id

    def _verify(self, conn):
        agency_id = verified_agency(
            conn,
            self._api_key,
        )

        if agency_id != self._agency_id:
            raise AgencyPermissionError(
                "Agency identity mismatch."
            )

        return agency_id

    # -----------------------------------------
    # 4. ADD FICTIONAL TEST VIEWING SLOTS
    # -----------------------------------------

    def seed_demo_slots(self, property_id):
        """
        Add two future viewing slots for
        a property belonging to this agency.

        Development setup only.
        Never exposed as an AI tool.
        """

        property_id = property_id.strip().upper()

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            exists = conn.execute(
                """
                SELECT 1
                FROM agency_properties
                WHERE agency_id = ?
                  AND property_id = ?
                """,
                (agency_id, property_id),
            ).fetchone()

            if exists is None:
                raise ValueError(
                    "Property not found in this agency."
                )

            viewing_date = (
                datetime.now(UK).date()
                + timedelta(days=2)
            ).isoformat()

            created = 0

            for number, time_value in enumerate(
                ("14:00", "15:00"), start=1
            ):
                slot_id = f"DEMO-{property_id}-{number}"

                result = conn.execute(
                    """
                    INSERT OR IGNORE INTO agency_slots (
                        agency_id, slot_id, property_id,
                        date, time, status
                    )
                    VALUES (?, ?, ?, ?, ?, 'available')
                    """,
                    (
                        agency_id,
                        slot_id,
                        property_id,
                        viewing_date,
                        time_value,
                    ),
                )

                created += result.rowcount

            conn.commit()

            return {
                "status": "ready",
                "agency_id": agency_id,
                "created": created,
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 5. GET AVAILABLE SLOTS
    # -----------------------------------------

    def get_viewing_slots(self, property_id):

        property_id = property_id.strip().upper()

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            exists = conn.execute(
                """
                SELECT 1 FROM agency_properties
                WHERE agency_id = ? AND property_id = ?
                """,
                (agency_id, property_id),
            ).fetchone()

            if exists is None:
                return {
                    "status": "property_not_found",
                    "slots": [],
                }

            rows = conn.execute(
                """
                SELECT slot_id, date, time
                FROM agency_slots
                WHERE agency_id = ?
                  AND property_id = ?
                  AND status = 'available'
                ORDER BY date, time
                """,
                (agency_id, property_id),
            ).fetchall()

            now = datetime.now(UK)
            available = []

            for row in rows:
                start = datetime.strptime(
                    f"{row['date']} {row['time']}",
                    "%Y-%m-%d %H:%M",
                ).replace(tzinfo=UK)

                if start > now:
                    available.append(dict(row))

            return {
                "status": (
                    "slots_found" if available
                    else "no_slots"
                ),
                "property_id": property_id,
                "timezone": "Europe/London",
                "slots": available,
            }

        finally:
            conn.close()

    # -----------------------------------------
    # 6. BOOK A VIEWING
    # -----------------------------------------

    def book_viewing(
        self,
        property_id,
        slot_id,
        customer_name,
        confirm=input,
    ):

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
            agency_id = self._verify(conn)

            row = conn.execute(
                """
                SELECT date, time, status
                FROM agency_slots
                WHERE agency_id = ?
                  AND property_id = ?
                  AND slot_id = ?
                """,
                (agency_id, property_id, slot_id),
            ).fetchone()

            if row is None:
                return {
                    "status": "not_found",
                    "message": "Viewing slot not found.",
                }

            if row["status"] != "available":
                return {
                    "status": "unavailable",
                    "message": "Slot is not available.",
                }

            start = datetime.strptime(
                f"{row['date']} {row['time']}",
                "%Y-%m-%d %H:%M",
            ).replace(tzinfo=UK)

            if start <= datetime.now(UK):
                return {
                    "status": "unavailable",
                    "message": "Viewing is in the past.",
                }

            print("\n--- CONFIRM AGENCY VIEWING ---")
            print("Property:", property_id)
            print("Slot:", slot_id)
            print("Date:", row["date"])
            print("Time:", row["time"])
            print("Customer:", customer_name)

            answer = confirm(
                "\nType CONFIRM to book: "
            ).strip()

            if answer != "CONFIRM":
                return {
                    "status": "cancelled",
                    "message": "No booking was created.",
                }

            # One transaction for verification,
            # slot update and booking insertion.
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            updated = conn.execute(
                """
                UPDATE agency_slots
                SET status = 'booked'
                WHERE agency_id = ?
                  AND property_id = ?
                  AND slot_id = ?
                  AND status = 'available'
                  AND (date || ' ' || time) > ?
                """,
                (
                    agency_id,
                    property_id,
                    slot_id,
                    datetime.now(UK).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                ),
            )

            if updated.rowcount != 1:
                conn.rollback()
                return {
                    "status": "unavailable",
                    "message": "Slot no longer available.",
                }

            booking_id = (
                "BOOK-" + uuid.uuid4().hex[:12].upper()
            )

            conn.execute(
                """
                INSERT INTO agency_bookings (
                    booking_id, agency_id, slot_id,
                    property_id, customer_name,
                    date, time, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    booking_id,
                    agency_id,
                    slot_id,
                    property_id,
                    customer_name,
                    row["date"],
                    row["time"],
                    datetime.now(
                        timezone.utc
                    ).isoformat(),
                ),
            )

            conn.commit()

            return {
                "status": "confirmed",
                "booking_id": booking_id,
                "property_id": property_id,
                "slot_id": slot_id,
                "date": row["date"],
                "time": row["time"],
                "message": "Fictional viewing booked.",
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 7. SAVE AN AGENCY LEAD
    # -----------------------------------------

    def create_lead(self, details, confirm=input):

        name = (details.get("name") or "").strip()
        email = (details.get("email") or "").strip()
        listing_type = details.get("listing_type")
        property_id = (
            details.get("property_id") or ""
        ).strip().upper() or None

        area = (details.get("area") or "").strip()
        budget = details.get("max_price")
        bedrooms = details.get("min_bedrooms")

        if not name or not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            email,
        ):
            return {
                "status": "error",
                "message": "Valid name and email required.",
            }

        if listing_type not in ("rent", "sale"):
            return {
                "status": "error",
                "message": "Specify rent or sale.",
            }

        for value in (budget, bedrooms):
            if value is not None and (
                type(value) is not int or value < 0
            ):
                return {
                    "status": "error",
                    "message": "Invalid budget or bedrooms.",
                }

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            if property_id:
                property_row = conn.execute(
                    """
                    SELECT listing_type
                    FROM agency_properties
                    WHERE agency_id = ?
                      AND property_id = ?
                    """,
                    (agency_id, property_id),
                ).fetchone()

                if property_row is None:
                    return {
                        "status": "not_found",
                        "message": "Property not in this agency.",
                    }

                if property_row["listing_type"] != listing_type:
                    return {
                        "status": "error",
                        "message": "Listing type mismatch.",
                    }

            print("\n--- CONFIRM AGENCY LEAD ---")
            print("Name:", name)
            print("Email:", email)
            print("Looking to:", listing_type)
            print("Area:", area or "Not specified")
            print("Budget:", budget)
            print("Bedrooms:", bedrooms)
            print("Property:", property_id)

            answer = confirm(
                "\nType CONFIRM to save lead: "
            ).strip()

            if answer != "CONFIRM":
                return {
                    "status": "cancelled",
                    "message": "Lead not saved.",
                }

            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            if property_id:
                current = conn.execute(
                    """
                    SELECT listing_type
                    FROM agency_properties
                    WHERE agency_id = ?
                      AND property_id = ?
                    """,
                    (agency_id, property_id),
                ).fetchone()

                if current is None:
                    conn.rollback()
                    return {
                        "status": "not_found",
                        "message": "Property is no longer available.",
                    }

                if current["listing_type"] != listing_type:
                    conn.rollback()
                    return {
                        "status": "error",
                        "message": "Listing type has changed.",
                    }

            lead_id = (
                "LEAD-" + uuid.uuid4().hex[:12].upper()
            )

            conn.execute(
                """
                INSERT INTO agency_leads (
                    lead_id, agency_id, name, email,
                    listing_type, area, max_price,
                    min_bedrooms, property_id,
                    status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead_id,
                    agency_id,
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

            conn.commit()

            return {
                "status": "saved",
                "lead_id": lead_id,
                "message": "Fictional agency lead saved.",
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 8. READ AGENCY BOOKING AND LEAD COUNTS
    # -----------------------------------------

    def summary(self):

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            bookings = conn.execute(
                """
                SELECT COUNT(*) FROM agency_bookings
                WHERE agency_id = ?
                """,
                (agency_id,),
            ).fetchone()[0]

            leads = conn.execute(
                """
                SELECT COUNT(*) FROM agency_leads
                WHERE agency_id = ?
                """,
                (agency_id,),
            ).fetchone()[0]

            return {
                "agency_id": agency_id,
                "bookings": bookings,
                "leads": leads,
            }

        finally:
            conn.close()


# ---------------------------------------------
# 9. LOCAL SETUP COMMAND
# ---------------------------------------------

def main():

    import argparse
    import os

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["init", "seed", "summary"],
    )

    parser.add_argument(
        "property_id",
        nargs="?",
    )

    args = parser.parse_args()

    initialize_operations()

    if args.command == "init":
        print("Agency operations tables created.")
        return

    key = os.getenv(
        "AGENCY_ACCESS_KEY", ""
    ).strip()

    if not key:
        parser.error(
            "Set AGENCY_ACCESS_KEY first."
        )

    service = AgencyOperations(key)

    if args.command == "seed":
        if not args.property_id:
            parser.error("Property ID required.")

        print(
            service.seed_demo_slots(
                args.property_id
            )
        )

    elif args.command == "summary":
        print(service.summary())


if __name__ == "__main__":
    main()
