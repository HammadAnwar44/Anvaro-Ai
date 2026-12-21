
import argparse
import os
import sqlite3
import uuid

from datetime import datetime, timedelta, timezone

from app import database
from app.agency_operations import (
    verified_agency,
    AgencyPermissionError,
)


# ---------------------------------------------
# STEP 26 - FOLLOW-UP MANAGEMENT
# ---------------------------------------------

def utc_now():
    return datetime.now(timezone.utc)


def to_utc_string(value):
    if value.tzinfo is None:
        raise ValueError("Timezone is required.")

    return value.astimezone(timezone.utc).isoformat()


# ---------------------------------------------
# 1. INITIALISE DATABASE TABLES
# ---------------------------------------------

def initialize_followups():

    conn = database.get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_followup_permissions (
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    permitted INTEGER NOT NULL DEFAULT 0
                        CHECK(permitted IN (0, 1)),
                    opted_out INTEGER NOT NULL DEFAULT 0
                        CHECK(opted_out IN (0, 1)),
                    updated_at TEXT NOT NULL,

                    PRIMARY KEY(agency_id, lead_id),

                    FOREIGN KEY(lead_id)
                        REFERENCES agency_leads(lead_id)
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_followups (
                    followup_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK(status IN (
                            'scheduled',
                            'draft_ready',
                            'approved',
                            'cancelled'
                        )),
                    draft_text TEXT,
                    created_at TEXT NOT NULL,
                    approved_at TEXT,

                    FOREIGN KEY(lead_id)
                        REFERENCES agency_leads(lead_id)
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_agency_followup_due
                ON agency_followups(
                    agency_id, status, due_at
                )
            """)

    finally:
        conn.close()


# ---------------------------------------------
# 2. AUTHENTICATED SERVICE
# ---------------------------------------------

class FollowUpService:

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
            conn, self._api_key
        )

        if agency_id != self._agency_id:
            raise AgencyPermissionError(
                "Agency identity mismatch."
            )

        return agency_id

    def _lead(self, conn, agency_id, lead_id):

        return conn.execute(
            """
            SELECT lead_id, name, status, property_id
            FROM agency_leads
            WHERE agency_id = ? AND lead_id = ?
            """,
            (agency_id, lead_id),
        ).fetchone()

    def _permission(self, conn, agency_id, lead_id):

        row = conn.execute(
            """
            SELECT permitted, opted_out
            FROM agency_followup_permissions
            WHERE agency_id = ? AND lead_id = ?
            """,
            (agency_id, lead_id),
        ).fetchone()

        return bool(
            row and row["permitted"] and not row["opted_out"]
        )

    # -----------------------------------------
    # 3. RECORD TEST PERMISSION
    # -----------------------------------------

    def grant_test_permission(self, lead_id):
        """
        Development-only action.

        Does not establish legally valid consent.
        Must not be exposed as an AI tool.
        """

        conn = database.get_connection()

        try:
            with conn:
                agency_id = self._verify(conn)

                if not self._lead(conn, agency_id, lead_id):
                    return {"status": "not_found"}

                conn.execute(
                    """
                    INSERT INTO agency_followup_permissions (
                        agency_id, lead_id, permitted,
                        opted_out, updated_at
                    )
                    VALUES (?, ?, 1, 0, ?)
                    ON CONFLICT(agency_id, lead_id)
                    DO UPDATE SET
                        permitted = 1,
                        opted_out = 0,
                        updated_at = excluded.updated_at
                    """,
                    (
                        agency_id,
                        lead_id,
                        to_utc_string(utc_now()),
                    ),
                )

            return {"status": "permission_recorded"}

        finally:
            conn.close()

    # -----------------------------------------
    # 4. SCHEDULE FOLLOW-UP
    # -----------------------------------------

    def schedule(self, lead_id, due_at):

        due_utc = due_at.astimezone(timezone.utc) \
            if due_at.tzinfo else None

        if due_utc is None:
            raise ValueError("Due date requires a timezone.")

        if due_utc <= utc_now():
            return {
                "status": "invalid_date",
                "message": "Follow-up must be in the future.",
            }

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            lead = self._lead(
                conn, agency_id, lead_id
            )

            if lead is None:
                conn.rollback()
                return {"status": "not_found"}

            if not self._permission(
                conn, agency_id, lead_id
            ):
                conn.rollback()
                return {"status": "permission_required"}

            if lead["status"] in ("converted", "lost"):
                conn.rollback()
                return {"status": "inactive_lead"}

            followup_id = (
                "FU-" + uuid.uuid4().hex[:12].upper()
            )

            conn.execute(
                """
                INSERT INTO agency_followups (
                    followup_id, agency_id, lead_id,
                    due_at, status, created_at
                )
                VALUES (?, ?, ?, ?, 'scheduled', ?)
                """,
                (
                    followup_id,
                    agency_id,
                    lead_id,
                    to_utc_string(due_utc),
                    to_utc_string(utc_now()),
                ),
            )

            conn.commit()

            return {
                "status": "scheduled",
                "followup_id": followup_id,
                "due_at": to_utc_string(due_utc),
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 5. LIST DUE FOLLOW-UPS
    # -----------------------------------------

    def due_followups(self, now=None):

        now = now or utc_now()

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            rows = conn.execute(
                """
                SELECT
                    f.followup_id,
                    f.lead_id,
                    f.due_at,
                    f.status
                FROM agency_followups f
                JOIN agency_followup_permissions p
                  ON p.agency_id = f.agency_id
                 AND p.lead_id = f.lead_id
                JOIN agency_leads l
                  ON l.agency_id = f.agency_id
                 AND l.lead_id = f.lead_id
                WHERE f.agency_id = ?
                  AND f.status = 'scheduled'
                  AND f.due_at <= ?
                  AND p.permitted = 1
                  AND p.opted_out = 0
                  AND l.status NOT IN ('converted', 'lost')
                ORDER BY f.due_at, f.followup_id
                """,
                (
                    agency_id,
                    to_utc_string(now),
                ),
            ).fetchall()

            return [dict(row) for row in rows]

        finally:
            conn.close()

    # -----------------------------------------
    # 6. PREPARE A FOLLOW-UP DRAFT
    # -----------------------------------------

    def prepare_draft(self, followup_id):

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            row = conn.execute(
                """
                SELECT f.lead_id, f.status, f.due_at,
                       l.name, l.property_id,
                       l.status AS lead_status
                FROM agency_followups f
                JOIN agency_leads l
                  ON l.agency_id = f.agency_id
                 AND l.lead_id = f.lead_id
                WHERE f.agency_id = ?
                  AND f.followup_id = ?
                """,
                (agency_id, followup_id),
            ).fetchone()

            if row is None:
                conn.rollback()
                return {"status": "not_found"}

            if row["status"] != "scheduled":
                conn.rollback()
                return {"status": "not_scheduled"}

            if row["lead_status"] in ("converted", "lost"):
                conn.rollback()
                return {"status": "inactive_lead"}

            if not self._permission(
                conn, agency_id, row["lead_id"]
            ):
                conn.rollback()
                return {"status": "permission_required"}

            if row["due_at"] > to_utc_string(utc_now()):
                conn.rollback()
                return {"status": "not_due"}

            first_name = row["name"].split()[0]
            property_ref = row["property_id"]

            subject = (
                f"your enquiry about {property_ref}"
                if property_ref else "your property enquiry"
            )

            draft = (
                f"Hello {first_name},\n\n"
                f"I'm following up on {subject}. "
                "Please let us know if you would like "
                "to discuss your requirements or "
                "explore suitable properties.\n\n"
                "Kind regards,\n"
                "The Estate Agency Team"
            )

            conn.execute(
                """
                UPDATE agency_followups
                SET status = 'draft_ready',
                    draft_text = ?
                WHERE agency_id = ?
                  AND followup_id = ?
                """,
                (draft, agency_id, followup_id),
            )

            conn.commit()

            return {
                "status": "draft_ready",
                "followup_id": followup_id,
                "draft": draft,
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 7. APPROVE DRAFT
    # -----------------------------------------

    def approve(self, followup_id):

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            row = conn.execute(
                """
                SELECT f.lead_id, f.status,
                       l.status AS lead_status
                FROM agency_followups f
                JOIN agency_leads l
                  ON l.agency_id = f.agency_id
                 AND l.lead_id = f.lead_id
                WHERE f.agency_id = ?
                  AND f.followup_id = ?
                """,
                (agency_id, followup_id),
            ).fetchone()

            if row is None:
                conn.rollback()
                return {"status": "not_found"}

            if row["status"] != "draft_ready":
                conn.rollback()
                return {"status": "not_ready"}

            if row["lead_status"] in ("converted", "lost"):
                conn.rollback()
                return {"status": "inactive_lead"}

            if not self._permission(
                conn, agency_id, row["lead_id"]
            ):
                conn.rollback()
                return {"status": "permission_required"}

            conn.execute(
                """
                UPDATE agency_followups
                SET status = 'approved',
                    approved_at = ?
                WHERE agency_id = ?
                  AND followup_id = ?
                """,
                (
                    to_utc_string(utc_now()),
                    agency_id,
                    followup_id,
                ),
            )

            conn.commit()

            return {
                "status": "approved",
                "message": (
                    "Draft approved locally. "
                    "No message has been sent."
                ),
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 8. OPT OUT AND CANCEL FOLLOW-UPS
    # -----------------------------------------

    def opt_out(self, lead_id):

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            if not self._lead(conn, agency_id, lead_id):
                conn.rollback()
                return {"status": "not_found"}

            conn.execute(
                """
                INSERT INTO agency_followup_permissions (
                    agency_id, lead_id, permitted,
                    opted_out, updated_at
                )
                VALUES (?, ?, 0, 1, ?)
                ON CONFLICT(agency_id, lead_id)
                DO UPDATE SET
                    permitted = 0,
                    opted_out = 1,
                    updated_at = excluded.updated_at
                """,
                (
                    agency_id,
                    lead_id,
                    to_utc_string(utc_now()),
                ),
            )

            conn.execute(
                """
                UPDATE agency_followups
                SET status = 'cancelled'
                WHERE agency_id = ?
                  AND lead_id = ?
                  AND status IN (
                      'scheduled',
                      'draft_ready',
                      'approved'
                  )
                """,
                (agency_id, lead_id),
            )

            conn.commit()
            return {"status": "opted_out"}

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()


# ---------------------------------------------
# 9. COMMAND LINE INTERFACE
# ---------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Simulated agency follow-up manager"
    )

    commands = parser.add_subparsers(
        dest="command", required=True
    )

    commands.add_parser("init")
    commands.add_parser("due")

    permission = commands.add_parser("test-permission")
    permission.add_argument("lead_id")

    schedule = commands.add_parser("schedule")
    schedule.add_argument("lead_id")
    schedule.add_argument("hours", type=int)

    prepare = commands.add_parser("prepare")
    prepare.add_argument("followup_id")

    approve = commands.add_parser("approve")
    approve.add_argument("followup_id")

    optout = commands.add_parser("opt-out")
    optout.add_argument("lead_id")

    args = parser.parse_args()

    initialize_followups()

    if args.command == "init":
        print("Follow-up tables initialised.")
        return

    key = os.getenv("AGENCY_ACCESS_KEY", "").strip()

    if not key:
        parser.error("AGENCY_ACCESS_KEY is required.")

    service = FollowUpService(key)

    if args.command == "test-permission":
        result = service.grant_test_permission(
            args.lead_id
        )

    elif args.command == "schedule":
        result = service.schedule(
            args.lead_id,
            utc_now() + timedelta(hours=args.hours),
        )

    elif args.command == "due":
        result = service.due_followups()

    elif args.command == "prepare":
        result = service.prepare_draft(
            args.followup_id
        )

    elif args.command == "approve":
        result = service.approve(
            args.followup_id
        )

    elif args.command == "opt-out":
        result = service.opt_out(
            args.lead_id
        )

    print(result)


if __name__ == "__main__":
    main()
