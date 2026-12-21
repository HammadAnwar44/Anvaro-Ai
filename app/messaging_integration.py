
import argparse
import os
import sqlite3
import uuid

from datetime import datetime, timezone
from typing import Protocol

from app import database
from app.agency_operations import verified_agency


# ---------------------------------------------
# STEP 27 - MESSAGE INTEGRATION
# ---------------------------------------------

CHANNELS = ("email", "whatsapp")


def now_utc():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------
# 1. PROVIDER INTERFACE
# ---------------------------------------------

class MessageProvider(Protocol):
    def simulate(self, message):
        ...


# ---------------------------------------------
# 2. MOCK EMAIL PROVIDER
# ---------------------------------------------

class MockEmailProvider:

    def simulate(self, message):
        return {
            "status": "simulated",
            "channel": "email",
            "reference": "MOCK-" + uuid.uuid4().hex[:12],
            "note": "No email was sent.",
        }


# ---------------------------------------------
# 3. MOCK WHATSAPP PROVIDER
# ---------------------------------------------

class MockWhatsAppProvider:

    def simulate(self, message):
        return {
            "status": "simulated",
            "channel": "whatsapp",
            "reference": "MOCK-" + uuid.uuid4().hex[:12],
            "note": "No WhatsApp message was sent.",
        }


PROVIDERS = {
    "email": MockEmailProvider(),
    "whatsapp": MockWhatsAppProvider(),
}


# ---------------------------------------------
# 4. DATABASE TABLES
# ---------------------------------------------

def initialize_messaging():

    conn = database.get_connection()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_message_permissions (
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    channel TEXT NOT NULL
                        CHECK(channel IN ('email', 'whatsapp')),
                    permitted INTEGER NOT NULL DEFAULT 0,
                    opted_out INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,

                    PRIMARY KEY (
                        agency_id, lead_id, channel
                    )
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                agency_message_outbox (
                    message_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    followup_id TEXT NOT NULL,
                    channel TEXT NOT NULL
                        CHECK(channel IN ('email', 'whatsapp')),
                    message_text TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK(status IN (
                            'queued',
                            'simulated',
                            'cancelled'
                        )),
                    provider_reference TEXT,
                    created_at TEXT NOT NULL,
                    processed_at TEXT,

                    UNIQUE (
                        agency_id,
                        followup_id,
                        channel
                    )
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_message_outbox_agency
                ON agency_message_outbox(
                    agency_id, status
                )
            """)

    finally:
        conn.close()


# ---------------------------------------------
# 5. AUTHENTICATED MESSAGING SERVICE
# ---------------------------------------------

class MessagingService:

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
            raise PermissionError(
                "Agency identity changed."
            )

        return agency_id

    # -----------------------------------------
    # 6. CHECK FOLLOW-UP PERMISSIONS
    # -----------------------------------------

    def _permitted(self, conn, agency_id, lead_id, channel):

        row = conn.execute(
            """
            SELECT
                l.status AS lead_status,
                p.permitted AS general_permission,
                p.opted_out AS general_optout,
                c.permitted AS channel_permission,
                c.opted_out AS channel_optout
            FROM agency_leads l

            LEFT JOIN agency_followup_permissions p
              ON p.agency_id = l.agency_id
             AND p.lead_id = l.lead_id

            LEFT JOIN agency_message_permissions c
              ON c.agency_id = l.agency_id
             AND c.lead_id = l.lead_id
             AND c.channel = ?

            WHERE l.agency_id = ?
              AND l.lead_id = ?
            """,
            (channel, agency_id, lead_id),
        ).fetchone()

        return bool(
            row
            and row["lead_status"] not in ("lost", "converted")
            and row["general_permission"] == 1
            and row["general_optout"] == 0
            and row["channel_permission"] == 1
            and row["channel_optout"] == 0
        )

    # -----------------------------------------
    # 7. GRANT DEMONSTRATION PERMISSION
    # -----------------------------------------

    def allow_test_channel(self, lead_id, channel):
        """
        Local fictional-data setup only.

        This is NOT real customer consent.
        Never expose it as an AI tool.
        """

        if channel not in CHANNELS:
            return {"status": "invalid_channel"}

        conn = database.get_connection()

        try:
            with conn:
                agency_id = self._verify(conn)

                lead = conn.execute(
                    """
                    SELECT 1 FROM agency_leads
                    WHERE agency_id = ?
                      AND lead_id = ?
                    """,
                    (agency_id, lead_id),
                ).fetchone()

                if not lead:
                    return {"status": "not_found"}

                conn.execute(
                    """
                    INSERT INTO agency_message_permissions (
                        agency_id, lead_id, channel,
                        permitted, opted_out, updated_at
                    )
                    VALUES (?, ?, ?, 1, 0, ?)

                    ON CONFLICT (
                        agency_id, lead_id, channel
                    )
                    DO UPDATE SET
                        permitted = 1,
                        opted_out = 0,
                        updated_at = excluded.updated_at
                    """,
                    (
                        agency_id,
                        lead_id,
                        channel,
                        now_utc(),
                    ),
                )

            return {"status": "test_permission_recorded"}

        finally:
            conn.close()

    # -----------------------------------------
    # 8. QUEUE AN APPROVED FOLLOW-UP
    # -----------------------------------------

    def queue_message(self, followup_id, channel):

        if channel not in CHANNELS:
            return {"status": "invalid_channel"}

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")

            agency_id = self._verify(conn)

            followup = conn.execute(
                """
                SELECT
                    f.lead_id,
                    f.status,
                    f.draft_text,
                    l.email
                FROM agency_followups f

                JOIN agency_leads l
                  ON l.agency_id = f.agency_id
                 AND l.lead_id = f.lead_id

                WHERE f.agency_id = ?
                  AND f.followup_id = ?
                """,
                (agency_id, followup_id),
            ).fetchone()

            if not followup:
                conn.rollback()
                return {"status": "not_found"}

            if followup["status"] != "approved":
                conn.rollback()
                return {"status": "not_approved"}

            lead_id = followup["lead_id"]

            if not self._permitted(
                conn, agency_id, lead_id, channel
            ):
                conn.rollback()
                return {"status": "permission_required"}

            if not followup["draft_text"]:
                conn.rollback()
                return {"status": "empty_draft"}

            if channel == "email" and not followup["email"]:
                conn.rollback()
                return {"status": "missing_email"}

            existing = conn.execute(
                """
                SELECT message_id, status
                FROM agency_message_outbox
                WHERE agency_id = ?
                  AND followup_id = ?
                  AND channel = ?
                """,
                (agency_id, followup_id, channel),
            ).fetchone()

            if existing:
                conn.rollback()
                return {
                    "status": "already_queued",
                    "message_id": existing["message_id"],
                }

            message_id = (
                "MSG-" + uuid.uuid4().hex[:12].upper()
            )

            conn.execute(
                """
                INSERT INTO agency_message_outbox (
                    message_id, agency_id, lead_id,
                    followup_id, channel, message_text,
                    status, created_at
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, 'queued', ?
                )
                """,
                (
                    message_id,
                    agency_id,
                    lead_id,
                    followup_id,
                    channel,
                    followup["draft_text"],
                    now_utc(),
                ),
            )

            conn.commit()

            return {
                "status": "queued",
                "message_id": message_id,
                "channel": channel,
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 9. SIMULATE DELIVERY
    # -----------------------------------------

    def simulate_delivery(self, message_id):

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            row = conn.execute(
                """
                SELECT *
                FROM agency_message_outbox
                WHERE agency_id = ?
                  AND message_id = ?
                """,
                (agency_id, message_id),
            ).fetchone()

            if not row:
                conn.rollback()
                return {"status": "not_found"}

            if row["status"] != "queued":
                conn.rollback()
                return {
                    "status": "not_queued",
                    "current_status": row["status"],
                }

            if not self._permitted(
                conn, agency_id,
                row["lead_id"], row["channel"]
            ):
                conn.rollback()
                return {"status": "permission_required"}

            followup = conn.execute(
                """
                SELECT status
                FROM agency_followups
                WHERE agency_id = ?
                  AND followup_id = ?
                """,
                (agency_id, row["followup_id"]),
            ).fetchone()

            if not followup or followup["status"] != "approved":
                conn.rollback()
                return {"status": "not_approved"}

            # Explicitly uses mock providers only.
            result = PROVIDERS[row["channel"]].simulate(
                dict(row)
            )

            conn.execute(
                """
                UPDATE agency_message_outbox
                SET status = 'simulated',
                    provider_reference = ?,
                    processed_at = ?
                WHERE agency_id = ?
                  AND message_id = ?
                """,
                (
                    result["reference"],
                    now_utc(),
                    agency_id,
                    message_id,
                ),
            )

            conn.commit()

            return {
                "status": "simulated",
                "channel": row["channel"],
                "message_id": message_id,
                "note": result["note"],
            }

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 10. CHANNEL OPT-OUT
    # -----------------------------------------

    def opt_out_channel(self, lead_id, channel):

        if channel not in CHANNELS:
            return {"status": "invalid_channel"}

        conn = database.get_connection()

        try:
            conn.execute("BEGIN IMMEDIATE")
            agency_id = self._verify(conn)

            lead = conn.execute(
                """
                SELECT 1 FROM agency_leads
                WHERE agency_id = ? AND lead_id = ?
                """,
                (agency_id, lead_id),
            ).fetchone()

            if not lead:
                conn.rollback()
                return {"status": "not_found"}

            conn.execute(
                """
                INSERT INTO agency_message_permissions (
                    agency_id, lead_id, channel,
                    permitted, opted_out, updated_at
                )
                VALUES (?, ?, ?, 0, 1, ?)

                ON CONFLICT (
                    agency_id, lead_id, channel
                )
                DO UPDATE SET
                    permitted = 0,
                    opted_out = 1,
                    updated_at = excluded.updated_at
                """,
                (
                    agency_id,
                    lead_id,
                    channel,
                    now_utc(),
                ),
            )

            conn.execute(
                """
                UPDATE agency_message_outbox
                SET status = 'cancelled'
                WHERE agency_id = ?
                  AND lead_id = ?
                  AND channel = ?
                  AND status = 'queued'
                """,
                (agency_id, lead_id, channel),
            )

            conn.commit()

            return {"status": "opted_out"}

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    # -----------------------------------------
    # 11. OUTBOX SUMMARY
    # -----------------------------------------

    def outbox(self):

        conn = database.get_connection()

        try:
            agency_id = self._verify(conn)

            rows = conn.execute(
                """
                SELECT
                    message_id, followup_id,
                    channel, status, created_at
                FROM agency_message_outbox
                WHERE agency_id = ?
                ORDER BY created_at, message_id
                """,
                (agency_id,),
            ).fetchall()

            return [dict(row) for row in rows]

        finally:
            conn.close()


# ---------------------------------------------
# 12. TERMINAL COMMANDS
# ---------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Mock email and WhatsApp integration"
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    commands.add_parser("init")
    commands.add_parser("outbox")

    permit = commands.add_parser("allow-test")
    permit.add_argument("lead_id")
    permit.add_argument("channel", choices=CHANNELS)

    queue = commands.add_parser("queue")
    queue.add_argument("followup_id")
    queue.add_argument("channel", choices=CHANNELS)

    simulate = commands.add_parser("simulate")
    simulate.add_argument("message_id")

    optout = commands.add_parser("opt-out")
    optout.add_argument("lead_id")
    optout.add_argument("channel", choices=CHANNELS)

    args = parser.parse_args()

    initialize_messaging()

    if args.command == "init":
        print("Messaging tables initialised.")
        return

    key = os.getenv(
        "AGENCY_ACCESS_KEY", ""
    ).strip()

    if not key:
        parser.error("Set AGENCY_ACCESS_KEY first.")

    service = MessagingService(key)

    if args.command == "allow-test":
        result = service.allow_test_channel(
            args.lead_id, args.channel
        )

    elif args.command == "queue":
        result = service.queue_message(
            args.followup_id, args.channel
        )

    elif args.command == "simulate":
        result = service.simulate_delivery(
            args.message_id
        )

    elif args.command == "opt-out":
        result = service.opt_out_channel(
            args.lead_id, args.channel
        )

    elif args.command == "outbox":
        result = service.outbox()

    print(result)


if __name__ == "__main__":
    main()
