
import argparse
import json
import os
import sqlite3

from datetime import datetime, timezone

from app import database
from app.agency_operations import (
    verified_agency,
    AgencyPermissionError,
)


# ==========================================
# STEP 29 - AGENCY MANAGEMENT DASHBOARD
# ==========================================

LEAD_STAGES = (
    "new",
    "contacted",
    "qualified",
    "viewing_scheduled",
    "converted",
    "lost",
)

FOLLOWUP_STAGES = (
    "scheduled",
    "draft_ready",
    "approved",
    "cancelled",
)

MESSAGE_STAGES = (
    "queued",
    "simulated",
    "cancelled",
)

REQUIRED_TABLES = (
    "agencies",
    "agency_credentials",
    "agency_properties",
    "agency_leads",
    "agency_bookings",
    "agency_followups",
    "agency_message_outbox",
)


# ------------------------------------------
# 1. CHECK DATABASE TABLES
# ------------------------------------------

def check_tables(conn):
    """
    Ensure previous steps were initialised.
    Do not silently report zero for missing
    database tables.
    """

    rows = conn.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()

    existing = {row[0] for row in rows}

    missing = [
        name
        for name in REQUIRED_TABLES
        if name not in existing
    ]

    if missing:
        raise RuntimeError(
            "Missing database tables: "
            + ", ".join(missing)
            + ". Complete the earlier steps first."
        )


# ------------------------------------------
# 2. COUNT RECORDS BY STATUS
# ------------------------------------------

def group_counts(
    conn,
    table,
    agency_id,
    stages,
):
    """
    Table is selected from a fixed internal
    allowlist, never from user input.
    """

    allowed = {
        "agency_leads",
        "agency_followups",
        "agency_message_outbox",
    }

    if table not in allowed:
        raise ValueError("Invalid dashboard table.")

    counts = {stage: 0 for stage in stages}

    rows = conn.execute(
        f"""
        SELECT status, COUNT(*) AS total
        FROM {table}
        WHERE agency_id = ?
        GROUP BY status
        """,
        (agency_id,),
    ).fetchall()

    for row in rows:
        counts[row["status"]] = row["total"]

    return counts


# ------------------------------------------
# 3. AUTHENTICATED DASHBOARD SERVICE
# ------------------------------------------

class AgencyDashboard:

    def __init__(self, api_key):

        self._api_key = api_key

        conn = database.get_connection()

        try:
            check_tables(conn)

            self._agency_id = verified_agency(
                conn,
                api_key,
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

    # --------------------------------------
    # 4. BUILD DASHBOARD
    # --------------------------------------

    def get_report(self):
        """
        Read aggregate statistics from SQLite.

        No customer names, email addresses,
        access keys or message text are returned.

        All queries are scoped to the verified
        agency and run in one read transaction.
        """

        conn = database.get_connection()

        try:
            conn.execute("BEGIN")

            check_tables(conn)

            agency_id = self._verify(conn)

            agency = conn.execute(
                """
                SELECT agency_name
                FROM agencies
                WHERE agency_id = ?
                """,
                (agency_id,),
            ).fetchone()

            if agency is None:
                raise RuntimeError(
                    "Authenticated agency not found."
                )

            # PROPERTY INVENTORY

            property_rows = conn.execute(
                """
                SELECT listing_type, COUNT(*) AS total
                FROM agency_properties
                WHERE agency_id = ?
                GROUP BY listing_type
                """,
                (agency_id,),
            ).fetchall()

            property_counts = {
                "rent": 0,
                "sale": 0,
            }

            for row in property_rows:
                property_counts[
                    row["listing_type"]
                ] = row["total"]

            total_properties = sum(
                property_counts.values()
            )

            # CRM PIPELINE

            lead_counts = group_counts(
                conn,
                "agency_leads",
                agency_id,
                LEAD_STAGES,
            )

            total_leads = sum(
                lead_counts.values()
            )

            # VIEWING BOOKINGS

            booking_count = conn.execute(
                """
                SELECT COUNT(*)
                FROM agency_bookings
                WHERE agency_id = ?
                """,
                (agency_id,),
            ).fetchone()[0]

            # FOLLOW-UPS

            followup_counts = group_counts(
                conn,
                "agency_followups",
                agency_id,
                FOLLOWUP_STAGES,
            )

            # EMAIL / WHATSAPP MOCK MESSAGES

            message_counts = group_counts(
                conn,
                "agency_message_outbox",
                agency_id,
                MESSAGE_STAGES,
            )

            channel_rows = conn.execute(
                """
                SELECT channel, status,
                       COUNT(*) AS total
                FROM agency_message_outbox
                WHERE agency_id = ?
                GROUP BY channel, status
                """,
                (agency_id,),
            ).fetchall()

            channel_counts = {
                "email": {
                    stage: 0
                    for stage in MESSAGE_STAGES
                },
                "whatsapp": {
                    stage: 0
                    for stage in MESSAGE_STAGES
                },
            }

            for row in channel_rows:
                channel = row["channel"]
                status = row["status"]

                if channel not in channel_counts:
                    channel_counts[channel] = {}

                channel_counts[channel][status] = (
                    row["total"]
                )

            report = {
                "agency_id": agency_id,
                "agency_name": agency["agency_name"],
                "generated_at": (
                    datetime.now(
                        timezone.utc
                    ).isoformat()
                ),
                "properties": {
                    "total": total_properties,
                    "by_listing_type": property_counts,
                },
                "leads": {
                    "total": total_leads,
                    "pipeline": lead_counts,
                },
                "bookings": {
                    "total": booking_count,
                },
                "followups": {
                    "total": sum(
                        followup_counts.values()
                    ),
                    "by_status": followup_counts,
                },
                "messages": {
                    "total": sum(
                        message_counts.values()
                    ),
                    "by_status": message_counts,
                    "by_channel": channel_counts,
                },
            }

            conn.commit()
            return report

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()


# ------------------------------------------
# 5. PRINT HUMAN-READABLE DASHBOARD
# ------------------------------------------

def print_dashboard(report):

    print("\n" + "=" * 54)
    print("       AI ESTATE AGENT - AGENCY DASHBOARD")
    print("=" * 54)

    print("\nAgency:", report["agency_name"])
    print("Agency ID:", report["agency_id"])
    print("Generated (UTC):", report["generated_at"])

    print("\n--- PROPERTY INVENTORY ---")
    print("Total properties:", report["properties"]["total"])

    for kind, count in (
        report["properties"]["by_listing_type"].items()
    ):
        print(f"  {kind}: {count}")

    print("\n--- CUSTOMER LEADS ---")
    print("Total leads:", report["leads"]["total"])

    for stage, count in (
        report["leads"]["pipeline"].items()
    ):
        print(f"  {stage}: {count}")

    print("\n--- VIEWING BOOKINGS ---")
    print("Total bookings:", report["bookings"]["total"])

    print("\n--- FOLLOW-UP ACTIVITY ---")
    print(
        "Total follow-ups:",
        report["followups"]["total"],
    )

    for stage, count in (
        report["followups"]["by_status"].items()
    ):
        print(f"  {stage}: {count}")

    print("\n--- COMMUNICATION OUTBOX ---")
    print(
        "Total messages:",
        report["messages"]["total"],
    )

    for stage, count in (
        report["messages"]["by_status"].items()
    ):
        print(f"  {stage}: {count}")

    print("\nMessages by channel:")

    for channel, statuses in (
        report["messages"]["by_channel"].items()
    ):
        print(f"  {channel}: {sum(statuses.values())}")

    print("\n" + "=" * 54)
    print("Read-only report. No records were modified.")
    print("Message counts represent mock activity.")
    print("=" * 54)


# ------------------------------------------
# 6. TERMINAL COMMAND
# ------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Read-only agency business dashboard."
        )
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Print aggregate statistics as JSON.",
    )

    args = parser.parse_args()

    api_key = os.getenv(
        "AGENCY_ACCESS_KEY",
        "",
    ).strip()

    if not api_key:
        parser.error(
            "AGENCY_ACCESS_KEY is missing."
        )

    try:
        dashboard = AgencyDashboard(api_key)

        report = dashboard.get_report()

        if args.json:
            print(
                json.dumps(
                    report,
                    indent=2,
                )
            )
        else:
            print_dashboard(report)

    except (
        AgencyPermissionError,
        RuntimeError,
        ValueError,
        sqlite3.Error,
    ) as error:

        parser.exit(
            status=1,
            message=f"Dashboard error: {error}\n",
        )


if __name__ == "__main__":
    main()
