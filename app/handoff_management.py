
"""
AI ESTATE AGENT - HUMAN HANDOFF STORAGE

Step 5: Human Agent Handoff

Features:
- Store customer handoff requests
- Agency-separated SQLite records
- Handoff statuses
- Staff notes
- Optional conversation context
- Agency-specific enquiry listing

Local fictional-data prototype.
"""

import json
import secrets
import time

from app.database import get_connection


VALID_STATUSES = {
    "open",
    "in_progress",
    "resolved",
}


# ==========================================
# 1. INITIALISE DATABASE
# ==========================================

def initialize_handoffs():

    conn = get_connection()

    try:
        with conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                human_handoffs (
                    handoff_id TEXT PRIMARY KEY,
                    agency_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    property_id TEXT,
                    reason TEXT NOT NULL,
                    customer_message TEXT NOT NULL,
                    context_json TEXT NOT NULL,
                    status TEXT NOT NULL
                        DEFAULT 'open'
                        CHECK(status IN (
                            'open',
                            'in_progress',
                            'resolved'
                        )),
                    staff_note TEXT NOT NULL
                        DEFAULT '',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_handoffs_agency
                ON human_handoffs(
                    agency_id,
                    status,
                    created_at
                )
            """)

    finally:
        conn.close()


# ==========================================
# 2. SERIALISE SQLITE RECORD
# ==========================================

def _serialize(row):

    if row is None:
        return None

    data = dict(row)

    data["context"] = json.loads(
        data.pop("context_json")
    )

    return data


# ==========================================
# 3. CREATE HANDOFF
# ==========================================

def create_handoff(
    agency_id,
    customer_id,
    reason,
    customer_message,
    property_id=None,
    context=None,
):

    initialize_handoffs()

    handoff_id = (
        "HO-" + secrets.token_hex(12)
    )

    now = int(time.time())

    conn = get_connection()

    try:
        with conn:

            conn.execute("""
                INSERT INTO human_handoffs (
                    handoff_id,
                    agency_id,
                    customer_id,
                    property_id,
                    reason,
                    customer_message,
                    context_json,
                    status,
                    created_at,
                    updated_at
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    'open', ?, ?
                )
            """, (
                handoff_id,
                agency_id,
                customer_id,
                property_id,
                reason,
                customer_message,
                json.dumps(context or []),
                now,
                now,
            ))

    finally:
        conn.close()

    return get_handoff(
        agency_id,
        handoff_id,
        customer_id=customer_id,
    )


# ==========================================
# 4. GET ONE HANDOFF
# ==========================================

def get_handoff(
    agency_id,
    handoff_id,
    customer_id=None,
):

    initialize_handoffs()

    conn = get_connection()

    try:
        query = """
            SELECT *
            FROM human_handoffs
            WHERE agency_id = ?
              AND handoff_id = ?
        """

        params = [
            agency_id,
            handoff_id,
        ]

        if customer_id is not None:

            query += """
                AND customer_id = ?
            """

            params.append(customer_id)

        row = conn.execute(
            query,
            params,
        ).fetchone()

        return _serialize(row)

    finally:
        conn.close()


# ==========================================
# 5. LIST AGENCY HANDOFFS
# ==========================================

def list_handoffs(
    agency_id,
    status=None,
    limit=50,
):

    initialize_handoffs()

    if (
        status is not None
        and status not in VALID_STATUSES
    ):
        raise ValueError(
            "Invalid handoff status."
        )

    conn = get_connection()

    try:
        query = """
            SELECT *
            FROM human_handoffs
            WHERE agency_id = ?
        """

        params = [agency_id]

        if status is not None:

            query += """
                AND status = ?
            """

            params.append(status)

        query += """
            ORDER BY
                created_at DESC,
                handoff_id DESC
            LIMIT ?
        """

        params.append(
            min(
                max(int(limit), 1),
                100,
            )
        )

        rows = conn.execute(
            query,
            params,
        ).fetchall()

        return [
            _serialize(row)
            for row in rows
        ]

    finally:
        conn.close()


# ==========================================
# 6. UPDATE HANDOFF STATUS
# ==========================================

def update_handoff(
    agency_id,
    handoff_id,
    status,
    staff_note="",
):

    initialize_handoffs()

    if status not in VALID_STATUSES:
        raise ValueError(
            "Invalid handoff status."
        )

    conn = get_connection()

    try:
        with conn:

            result = conn.execute("""
                UPDATE human_handoffs
                SET status = ?,
                    staff_note = ?,
                    updated_at = ?
                WHERE agency_id = ?
                  AND handoff_id = ?
            """, (
                status,
                staff_note,
                int(time.time()),
                agency_id,
                handoff_id,
            ))

        return result.rowcount == 1

    finally:
        conn.close()


# ==========================================
# 7. DIRECT INITIALISATION
# ==========================================

if __name__ == "__main__":

    initialize_handoffs()

    print(
        "Human handoff tables initialised."
    )
