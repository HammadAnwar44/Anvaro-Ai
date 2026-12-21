
import argparse
import os
import sqlite3

from app import database
from app.agency_operations import (
    verified_agency,
    AgencyPermissionError,
)


# ---------------------------------------------
# STEP 25 - CRM CONFIGURATION
# ---------------------------------------------

CRM_STAGES = (
    "new",
    "contacted",
    "qualified",
    "viewing_scheduled",
    "converted",
    "lost",
)

# Valid next stages in our demonstration pipeline.
ALLOWED_TRANSITIONS = {
    "new": {"contacted", "qualified", "lost"},
    "contacted": {"qualified", "lost"},
    "qualified": {"viewing_scheduled", "lost"},
    "viewing_scheduled": {"converted", "lost"},
    "lost": {"contacted"},
    "converted": set(),
}


# ---------------------------------------------
# 1. INITIALISE CRM DATABASE
# ---------------------------------------------

def initialize_crm():
    """
    Create an activity history table.

    Existing agency leads and bookings remain
    in the Step 24 database tables.
    """

    conn = database.get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_crm_activity (
                    activity_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    activity_type TEXT NOT NULL,
                    old_status TEXT,
                    new_status TEXT,
                    created_at TEXT NOT NULL
                        DEFAULT CURRENT_TIMESTAMP,

                    FOREIGN KEY (agency_id)
                        REFERENCES agencies(agency_id)
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_crm_activity_lead
                ON agency_crm_activity(
                    agency_id, lead_id, activity_id
                )
            """)

    finally:
        conn.close()


# ---------------------------------------------
# 2. AUTHENTICATED CRM SERVICE
# ---------------------------------------------

class CRMService:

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
        """
        Revalidate the access key every time.

        The agency ID cannot be supplied by
        the customer or the AI.
        """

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
    # 3. CRM SUMMARY
    # -----------------------------------------

    def summary(self):
        """
        Count leads by stage and count bookings
        for the authenticated agency.
        """

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            counts = {
                stage: 0
                for stage in CRM_STAGES
            }

            rows = conn.execute(
                """
                SELECT status, COUNT(*) AS total
                FROM agency_leads
                WHERE agency_id = ?
                GROUP BY status
                """,
                (agency_id,),
            ).fetchall()

            for row in rows:
                counts[row["status"]] = row["total"]

            booking_count = conn.execute(
                """
                SELECT COUNT(*)
                FROM agency_bookings
                WHERE agency_id = ?
                """,
                (agency_id,),
            ).fetchone()[0]

            total_leads = sum(counts.values())

            return {
                "agency_id": agency_id,
                "total_leads": total_leads,
                "bookings": booking_count,
                "pipeline": counts,
            }

        finally:
            conn.close()

    # -----------------------------------------
    # 4. LIST AGENCY LEADS
    # -----------------------------------------

    def list_leads(self):
        """
        Return lead references and pipeline stages.

        No customer emails or names are exposed
        in this initial CRM listing.
        """

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            rows = conn.execute(
                """
                SELECT
                    lead_id,
                    property_id,
                    status,
                    created_at
                FROM agency_leads
                WHERE agency_id = ?
                ORDER BY created_at DESC, lead_id
                """,
                (agency_id,),
            ).fetchall()

            return [
                dict(row)
                for row in rows
            ]

        finally:
            conn.close()

    # -----------------------------------------
    # 5. UPDATE LEAD STATUS
    # -----------------------------------------

    def update_lead_status(
        self,
        lead_id,
        new_status,
    ):
        """
        Update a lead and write its activity event
        inside the same SQLite transaction.
        """

        if not isinstance(lead_id, str):
            raise ValueError("Invalid lead ID.")

        lead_id = lead_id.strip().upper()

        if new_status not in CRM_STAGES:
            return {
                "status": "invalid_status",
                "message": "Unknown CRM stage.",
            }

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")

            agency_id = self._verify(conn)

            lead = conn.execute(
                """
                SELECT lead_id, status
                FROM agency_leads
                WHERE agency_id = ?
                  AND lead_id = ?
                """,
                (agency_id, lead_id),
            ).fetchone()

            if lead is None:
                conn.rollback()

                return {
                    "status": "not_found",
                    "message": "Lead not found.",
                }

            old_status = lead["status"]

            if old_status == new_status:
                conn.rollback()

                return {
                    "status": "unchanged",
                    "lead_id": lead_id,
                    "stage": old_status,
                }

            allowed = ALLOWED_TRANSITIONS.get(
                old_status, set()
            )

            if new_status not in allowed:
                conn.rollback()

                return {
                    "status": "invalid_transition",
                    "message": (
                        f"Cannot move from {old_status} "
                        f"to {new_status}."
                    ),
                }

            conn.execute(
                """
                UPDATE agency_leads
                SET status = ?
                WHERE agency_id = ?
                  AND lead_id = ?
                """,
                (
                    new_status,
                    agency_id,
                    lead_id,
                ),
            )

            conn.execute(
                """
                INSERT INTO agency_crm_activity (
                    agency_id,
                    lead_id,
                    activity_type,
                    old_status,
                    new_status
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    agency_id,
                    lead_id,
                    "status_changed",
                    old_status,
                    new_status,
                ),
            )

            conn.commit()

            return {
                "status": "updated",
                "lead_id": lead_id,
                "previous_stage": old_status,
                "current_stage": new_status,
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 6. VIEW LEAD ACTIVITY HISTORY
    # -----------------------------------------

    def lead_history(self, lead_id):
        """
        Retrieve the activity history only when
        the lead belongs to this agency.
        """

        if not isinstance(lead_id, str):
            raise ValueError("Invalid lead ID.")

        lead_id = lead_id.strip().upper()

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            lead = conn.execute(
                """
                SELECT 1
                FROM agency_leads
                WHERE agency_id = ?
                  AND lead_id = ?
                """,
                (agency_id, lead_id),
            ).fetchone()

            if lead is None:
                return {
                    "status": "not_found",
                    "activities": [],
                }

            rows = conn.execute(
                """
                SELECT
                    activity_type,
                    old_status,
                    new_status,
                    created_at
                FROM agency_crm_activity
                WHERE agency_id = ?
                  AND lead_id = ?
                ORDER BY activity_id
                """,
                (agency_id, lead_id),
            ).fetchall()

            return {
                "status": "success",
                "lead_id": lead_id,
                "activities": [
                    dict(row)
                    for row in rows
                ],
            }

        finally:
            conn.close()


# ---------------------------------------------
# 7. COMMAND LINE APPLICATION
# ---------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="AI Estate Agent CRM"
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    commands.add_parser("init")
    commands.add_parser("summary")
    commands.add_parser("leads")

    status_parser = commands.add_parser(
        "set-status"
    )

    status_parser.add_argument("lead_id")
    status_parser.add_argument(
        "new_status",
        choices=CRM_STAGES,
    )

    history_parser = commands.add_parser(
        "history"
    )

    history_parser.add_argument("lead_id")

    args = parser.parse_args()

    try:
        initialize_crm()

        if args.command == "init":
            print("CRM tables initialised.")
            return

        key = os.getenv(
            "AGENCY_ACCESS_KEY", ""
        ).strip()

        if not key:
            parser.error(
                "AGENCY_ACCESS_KEY is missing."
            )

        crm = CRMService(key)

        if args.command == "summary":

            result = crm.summary()

            print("\n--- AGENCY CRM SUMMARY ---")
            print("Agency:", result["agency_id"])
            print("Total leads:", result["total_leads"])
            print("Bookings:", result["bookings"])

            print("\nPipeline:")

            for stage, count in result["pipeline"].items():
                print(f"  {stage}: {count}")

        elif args.command == "leads":

            leads = crm.list_leads()

            print("\n--- CRM LEADS ---")

            for lead in leads:
                print(
                    f"{lead['lead_id']} | "
                    f"{lead['status']} | "
                    f"{lead['property_id'] or 'No property'}"
                )

            if not leads:
                print("No leads saved yet.")

        elif args.command == "set-status":

            result = crm.update_lead_status(
                args.lead_id,
                args.new_status,
            )

            print(result)

        elif args.command == "history":

            result = crm.lead_history(
                args.lead_id
            )

            print("\n--- LEAD HISTORY ---")
            print("Status:", result["status"])

            for activity in result["activities"]:
                print(
                    f"{activity['created_at']} | "
                    f"{activity['old_status']} -> "
                    f"{activity['new_status']}"
                )

    except (
        AgencyPermissionError,
        ValueError,
        sqlite3.Error,
    ) as error:

        parser.exit(
            status=1,
            message=f"CRM error: {error}\n"
        )


if __name__ == "__main__":
    main()
