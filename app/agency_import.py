
import argparse
import csv
import json
import sqlite3

from datetime import date, datetime, timezone
from pathlib import Path

from app import database


# ---------------------------------------------
# 1. CONFIGURATION
# ---------------------------------------------

REQUIRED_COLUMNS = [
    "property_id",
    "listing_type",
    "area",
    "postcode",
    "price",
    "bedrooms",
    "bathrooms",
    "property_type",
    "furnished",
    "available_from",
    "description",
    "features",
]


# ---------------------------------------------
# 2. CREATE MULTI-AGENCY TABLES
# ---------------------------------------------

def initialise_agency_tables(conn):
    """
    Create tables for agencies and their listings.

    The composite primary key prevents records
    with the same property ID from different
    agencies overwriting one another.
    """

    conn.execute("""
        CREATE TABLE IF NOT EXISTS agencies (
            agency_id TEXT PRIMARY KEY,
            agency_name TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS agency_properties (
            agency_id TEXT NOT NULL,
            property_id TEXT NOT NULL,
            listing_type TEXT NOT NULL
                CHECK (listing_type IN ('rent', 'sale')),
            area TEXT NOT NULL,
            postcode TEXT NOT NULL,
            price INTEGER NOT NULL CHECK (price >= 0),
            bedrooms INTEGER NOT NULL CHECK (bedrooms >= 0),
            bathrooms INTEGER NOT NULL CHECK (bathrooms >= 0),
            property_type TEXT NOT NULL,
            furnished INTEGER NOT NULL
                CHECK (furnished IN (0, 1)),
            available_from TEXT NOT NULL,
            description TEXT NOT NULL,
            features TEXT NOT NULL,
            imported_at TEXT NOT NULL,

            PRIMARY KEY (agency_id, property_id),

            FOREIGN KEY (agency_id)
                REFERENCES agencies(agency_id)
        )
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_agency_property_search
        ON agency_properties(
            agency_id, listing_type, area, price
        )
    """)


# ---------------------------------------------
# 3. VALIDATE ONE PROPERTY
# ---------------------------------------------

def validate_property(row, row_number):

    def required_text(field):
        value = row.get(field)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Row {row_number}: {field} is required."
            )

        return value.strip()

    def nonnegative_integer(field):
        raw = required_text(field)

        try:
            number = int(raw)
        except ValueError:
            raise ValueError(
                f"Row {row_number}: {field} must be an integer."
            )

        if number < 0:
            raise ValueError(
                f"Row {row_number}: {field} cannot be negative."
            )

        return number

    property_id = required_text("property_id")
    listing_type = required_text("listing_type").lower()

    if listing_type not in ("rent", "sale"):
        raise ValueError(
            f"Row {row_number}: listing_type must be rent or sale."
        )

    furnished_text = required_text("furnished").lower()

    if furnished_text not in ("true", "false"):
        raise ValueError(
            f"Row {row_number}: furnished must be true or false."
        )

    available_from = required_text("available_from")

    try:
        date.fromisoformat(available_from)
    except ValueError:
        raise ValueError(
            f"Row {row_number}: invalid available_from date."
        )

    features = [
        feature.strip()
        for feature in (row.get("features") or "").split("|")
        if feature.strip()
    ]

    return {
        "property_id": property_id,
        "listing_type": listing_type,
        "area": required_text("area"),
        "postcode": required_text("postcode"),
        "price": nonnegative_integer("price"),
        "bedrooms": nonnegative_integer("bedrooms"),
        "bathrooms": nonnegative_integer("bathrooms"),
        "property_type": required_text("property_type"),
        "furnished": furnished_text == "true",
        "available_from": available_from,
        "description": required_text("description"),
        "features": features,
    }


# ---------------------------------------------
# 4. READ AND VALIDATE ENTIRE CSV
# ---------------------------------------------

def read_agency_csv(csv_path):

    path = Path(csv_path)

    if not path.is_file():
        raise FileNotFoundError(
            f"CSV file not found: {path}"
        )

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.DictReader(file)

        headers = reader.fieldnames or []

        if len(headers) != len(set(headers)):
            raise ValueError(
                "CSV contains duplicate column names."
            )

        if set(headers) != set(REQUIRED_COLUMNS):
            raise ValueError(
                "CSV headers must match the required "
                "property columns exactly."
            )

        properties = []
        seen_ids = set()

        for row_number, row in enumerate(reader, start=2):

            if None in row:
                raise ValueError(
                    f"Row {row_number}: too many columns."
                )

            item = validate_property(row, row_number)

            property_id = item["property_id"]

            if property_id in seen_ids:
                raise ValueError(
                    f"Duplicate property ID: {property_id}"
                )

            seen_ids.add(property_id)
            properties.append(item)

    if not properties:
        raise ValueError("CSV contains no property records.")

    return properties


# ---------------------------------------------
# 5. IMPORT ONE AGENCY'S PROPERTIES
# ---------------------------------------------

def import_agency_csv(
    csv_path,
    agency_id,
    agency_name,
):
    """
    Validate all rows first.

    Then import the whole batch using SQLite.
    Existing records belonging to the same
    agency and property ID are updated.

    Other agencies' records remain unchanged.
    """

    agency_id = agency_id.strip()
    agency_name = agency_name.strip()

    if not agency_id or not agency_name:
        raise ValueError(
            "Agency ID and name are required."
        )

    properties = read_agency_csv(csv_path)

    conn = database.get_connection()

    try:
        with conn:

            initialise_agency_tables(conn)

            existing = conn.execute(
                """
                SELECT agency_name
                FROM agencies
                WHERE agency_id = ?
                """,
                (agency_id,),
            ).fetchone()

            if existing is not None:
                if existing["agency_name"] != agency_name:
                    raise ValueError(
                        "Agency ID belongs to a different "
                        "registered agency name."
                    )

            else:
                conn.execute(
                    """
                    INSERT INTO agencies (
                        agency_id, agency_name
                    ) VALUES (?, ?)
                    """,
                    (agency_id, agency_name),
                )

            imported_at = datetime.now(
                timezone.utc
            ).isoformat()

            for item in properties:

                conn.execute(
                    """
                    INSERT INTO agency_properties (
                        agency_id, property_id,
                        listing_type, area, postcode,
                        price, bedrooms, bathrooms,
                        property_type, furnished,
                        available_from, description,
                        features, imported_at
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?
                    )
                    ON CONFLICT(agency_id, property_id)
                    DO UPDATE SET
                        listing_type = excluded.listing_type,
                        area = excluded.area,
                        postcode = excluded.postcode,
                        price = excluded.price,
                        bedrooms = excluded.bedrooms,
                        bathrooms = excluded.bathrooms,
                        property_type = excluded.property_type,
                        furnished = excluded.furnished,
                        available_from = excluded.available_from,
                        description = excluded.description,
                        features = excluded.features,
                        imported_at = excluded.imported_at
                    """,
                    (
                        agency_id,
                        item["property_id"],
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
                        imported_at,
                    ),
                )

        return {
            "status": "imported",
            "agency_id": agency_id,
            "imported_count": len(properties),
        }

    finally:
        conn.close()


# ---------------------------------------------
# 6. READ LISTINGS FOR ONE AGENCY
# ---------------------------------------------

def list_agency_properties(agency_id):
    """
    Return only the specified agency's listings.

    This is a development helper, not an
    authenticated public API.
    """

    conn = database.get_connection()

    try:
        rows = conn.execute(
            """
            SELECT *
            FROM agency_properties
            WHERE agency_id = ?
            ORDER BY property_id
            """,
            (agency_id,),
        ).fetchall()

        results = []

        for row in rows:
            item = dict(row)
            item["furnished"] = bool(item["furnished"])
            item["features"] = json.loads(item["features"])
            results.append(item)

        return results

    finally:
        conn.close()


# ---------------------------------------------
# 7. COMMAND LINE APPLICATION
# ---------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Import fictional agency property listings."
    )

    parser.add_argument("csv_path")
    parser.add_argument("agency_id")
    parser.add_argument("agency_name")

    args = parser.parse_args()

    try:
        result = import_agency_csv(
            args.csv_path,
            args.agency_id,
            args.agency_name,
        )

        print("\n--- AGENCY IMPORT COMPLETE ---")
        print("Agency:", result["agency_id"])
        print("Properties imported:", result["imported_count"])
        print("Status:", result["status"])

    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(
            status=1,
            message=f"Import failed: {error}\n"
        )


if __name__ == "__main__":
    main()
