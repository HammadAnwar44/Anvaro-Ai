"""SQLite operations for agency staff. No HTTP routes or database setup.

The caller must authorise the staff action and supply agency_id from the
authenticated staff session. The caller owns the transaction and connection.
"""

import sqlite3

_MAX_INTEGER = (1 << 63) - 1


def _check_id(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A non-empty ID is required.")


def list_listings(
    db: sqlite3.Connection, *, agency_id: str, limit: int = 50, offset: int = 0
) -> list[dict]:
    """Return a page of property summaries in stable property ID order."""
    _check_id(agency_id)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    if type(offset) is not int or not 0 <= offset <= _MAX_INTEGER:
        raise ValueError("offset must be a non-negative integer.")

    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    cursor.execute(
        """
        SELECT property_id, listing_type, area, postcode, price,
               bedrooms, bathrooms, property_type, available_from
          FROM agency_properties
         WHERE agency_id = ?
         ORDER BY property_id
         LIMIT ? OFFSET ?
        """,
        (agency_id, limit, offset),
    )
    return [dict(row) for row in cursor]


def change_price(
    db: sqlite3.Connection,
    *,
    agency_id: str,
    property_id: str,
    expected_price: int,
    new_price: int,
) -> bool:
    """Update only if the stored price still matches the one the staff member saw.

    Return False for a missing listing, a different agency or a stale price.
    Do not disclose whether a listing exists in another agency. A matching
    request for the same price is successful. No commit is performed here.
    """
    _check_id(agency_id)
    _check_id(property_id)
    if type(expected_price) is not int or not 0 <= expected_price <= _MAX_INTEGER:
        raise ValueError("The previous price must be a non-negative integer.")
    if type(new_price) is not int or not 1 <= new_price <= _MAX_INTEGER:
        raise ValueError("The new price must be a positive integer.")

    result = db.execute(
        """
        UPDATE agency_properties
           SET price = ?
         WHERE agency_id = ? AND property_id = ? AND price = ?
        """,
        (new_price, agency_id, property_id, expected_price),
    )
    return result.rowcount == 1
