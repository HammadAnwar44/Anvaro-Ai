
"""
ANVARO AI - BOOKING INTEGRITY AUDIT

Step 3.21

Checks:
1. Cancelled requests with active bookings
2. Orphaned or mismatched appointments
3. Duplicate confirmed appointment slots
4. Missing booking notifications
5. Incorrect notification ownership
6. Notifications without valid source events

READ ONLY.
No data is inserted, updated or deleted.

Run:
    python -m app.booking_integrity_audit
"""

import sqlite3
import sys

from app import conversation_store as store


REQUIRED_TABLES = [
    "browser_viewing_requests",
    "agency_staff_viewing_bookings",
    "agency_staff_booking_events",
    "customer_booking_notifications",
]


def check(conn, name, query):
    rows = conn.execute(query).fetchall()

    if not rows:
        print(f"[PASS] {name}")
        return 0

    print(f"[FAIL] {name}: {len(rows)} issue(s)")

    for row in rows[:10]:
        print("       ", dict(row))

    if len(rows) > 10:
        print("        Additional issues omitted.")

    return len(rows)


def main():
    print()
    print("=" * 65)
    print("ANVARO AI - BOOKING INTEGRITY AUDIT")
    print("=" * 65)

    # Read-only SQLite connection. This prevents
    # accidental database modifications during audit.
    conn = store.get_connection()

    failures = 0

    try:
        # Explicitly prohibit writes on this connection.
        conn.execute("PRAGMA query_only = ON")

        existing_tables = {
            row["name"]
            for row in conn.execute("""
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
            """).fetchall()
        }

        missing_tables = [
            table
            for table in REQUIRED_TABLES
            if table not in existing_tables
        ]

        if missing_tables:
            print("[FAIL] Required tables are missing:")

            for table in missing_tables:
                print("      ", table)

            print()
            print(
                "The audit cannot complete until "
                "these tables exist."
            )

            return 1

        print()
        print("All required tables found.")
        print()

        # ======================================
        # 1. CANCELLED REQUEST / ACTIVE BOOKING
        # ======================================

        failures += check(
            conn,
            "Cancelled requests have no active bookings",
            """
            SELECT
                v.request_id,
                v.agency_id,
                v.status AS request_status,
                b.status AS booking_status
            FROM browser_viewing_requests v
            JOIN agency_staff_viewing_bookings b
              ON b.request_id = v.request_id
             AND b.agency_id = v.agency_id
            WHERE v.status = 'cancelled'
              AND b.status = 'confirmed'
            """
        )

        # ======================================
        # 2. BOOKINGS WITH NO VALID REQUEST
        # ======================================

        failures += check(
            conn,
            "All bookings have a valid viewing request",
            """
            SELECT
                b.request_id,
                b.agency_id
            FROM agency_staff_viewing_bookings b
            LEFT JOIN browser_viewing_requests v
              ON v.request_id = b.request_id
             AND v.agency_id = b.agency_id
            WHERE v.request_id IS NULL
            """
        )

        # ======================================
        # 3. PROPERTY ID CONSISTENCY
        # ======================================

        failures += check(
            conn,
            "Booking property matches viewing property",
            """
            SELECT
                b.request_id,
                b.property_id AS booking_property,
                v.property_id AS viewing_property
            FROM agency_staff_viewing_bookings b
            JOIN browser_viewing_requests v
              ON v.request_id = b.request_id
             AND v.agency_id = b.agency_id
            WHERE b.property_id <> v.property_id
            """
        )

        # ======================================
        # 4. DUPLICATE CONFIRMED SLOTS
        # ======================================

        failures += check(
            conn,
            "No duplicate confirmed property start times",
            """
            SELECT
                agency_id,
                property_id,
                viewing_date,
                viewing_time,
                COUNT(*) AS booking_count
            FROM agency_staff_viewing_bookings
            WHERE status = 'confirmed'
            GROUP BY
                agency_id,
                property_id,
                viewing_date,
                viewing_time
            HAVING COUNT(*) > 1
            """
        )

        # ======================================
        # 5. MISSING NOTIFICATIONS
        # ======================================

        failures += check(
            conn,
            "Booking events have customer notifications",
            """
            SELECT
                e.event_id,
                e.request_id,
                e.action
            FROM agency_staff_booking_events e
            JOIN browser_viewing_requests v
              ON v.request_id = e.request_id
             AND v.agency_id = e.agency_id
            LEFT JOIN customer_booking_notifications n
              ON n.source_event_id = e.event_id
            WHERE e.action IN (
                'confirmed',
                'rescheduled',
                'cancelled'
            )
              AND n.notification_id IS NULL
            """
        )

        # ======================================
        # 6. NOTIFICATION CUSTOMER OWNERSHIP
        # ======================================

        failures += check(
            conn,
            "Notifications belong to viewing customers",
            """
            SELECT
                n.notification_id,
                n.request_id,
                n.customer_id
            FROM customer_booking_notifications n
            LEFT JOIN browser_viewing_requests v
              ON v.request_id = n.request_id
             AND v.agency_id = n.agency_id
            WHERE v.request_id IS NULL
               OR n.customer_id <> v.customer_id
               OR n.property_id <> v.property_id
            """
        )

        # ======================================
        # 7. NOTIFICATION EVENT INTEGRITY
        # ======================================

        failures += check(
            conn,
            "Notifications match their source events",
            """
            SELECT
                n.notification_id,
                n.source_event_id,
                n.event_type
            FROM customer_booking_notifications n
            LEFT JOIN agency_staff_booking_events e
              ON e.event_id = n.source_event_id
            WHERE e.event_id IS NULL
               OR n.agency_id <> e.agency_id
               OR n.request_id <> e.request_id
               OR n.event_type <> e.action
            """
        )

        # ======================================
        # DATABASE SUMMARY
        # ======================================

        print()
        print("-" * 65)
        print("DATABASE SUMMARY")
        print("-" * 65)

        for table in REQUIRED_TABLES:
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

            print(f"{table}: {count}")

        print()
        print("=" * 65)

        if failures == 0:
            print("RESULT: PASS")
            print("No inconsistencies detected by these checks.")
            return 0

        print("RESULT: FAIL")
        print(f"Total integrity issues found: {failures}")
        print(
            "No records were modified. "
            "Review the reported issues before proceeding."
        )

        return 1

    except sqlite3.Error as error:
        print("[ERROR] Database audit could not complete.")
        print(type(error).__name__, str(error))
        return 2

    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
