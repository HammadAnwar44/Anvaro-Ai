
from datetime import datetime, timedelta, timezone

import pytest

from app import database
from app.agency_import import initialise_agency_tables
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    revoke_agency_key,
)
from app.agency_operations import (
    initialize_operations,
    AgencyPermissionError,
)
from app.followup_management import (
    initialize_followups,
    FollowUpService,
)


# ---------------------------------------------
# 1. TEST DATABASE
# ---------------------------------------------

@pytest.fixture
def setup_followups(tmp_path, monkeypatch):

    test_db = tmp_path / "followups_test.db"

    monkeypatch.setattr(
        database, "DATABASE_PATH", test_db
    )

    conn = database.get_connection()

    try:
        with conn:
            initialise_agency_tables(conn)

            conn.executemany(
                """
                INSERT INTO agencies (
                    agency_id, agency_name
                ) VALUES (?, ?)
                """,
                [
                    ("AGENCY001", "Agency One"),
                    ("AGENCY002", "Agency Two"),
                ],
            )

    finally:
        conn.close()

    initialize_auth_tables()
    initialize_operations()
    initialize_followups()

    conn = database.get_connection()

    try:
        with conn:
            conn.executemany(
                """
                INSERT INTO agency_leads (
                    lead_id, agency_id, name, email,
                    listing_type, area, max_price,
                    min_bedrooms, property_id,
                    status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "LEAD001", "AGENCY001",
                        "John Smith", "john@example.com",
                        "rent", "Canary Wharf", 2500,
                        2, None, "new",
                        "2099-01-01T00:00:00+00:00",
                    ),
                    (
                        "LEAD002", "AGENCY002",
                        "Sarah Jones", "sarah@example.com",
                        "rent", "Stratford", 2000,
                        2, None, "new",
                        "2099-01-01T00:00:00+00:00",
                    ),
                ],
            )
    finally:
        conn.close()

    key_a = create_agency_key("AGENCY001")
    key_b = create_agency_key("AGENCY002")

    return (
        FollowUpService(key_a["api_key"]),
        FollowUpService(key_b["api_key"]),
        key_a,
    )


def future_time():
    return datetime.now(
        timezone.utc
    ) + timedelta(hours=2)


def make_due(followup_id):
    """
    Move the test record into the past,
    simulating a scheduled time becoming due.
    """

    conn = database.get_connection()

    try:
        with conn:
            conn.execute(
                """
                UPDATE agency_followups
                SET due_at = ?
                WHERE followup_id = ?
                """,
                (
                    (
                        datetime.now(timezone.utc)
                        - timedelta(hours=1)
                    ).isoformat(),
                    followup_id,
                ),
            )
    finally:
        conn.close()


# ---------------------------------------------
# TEST 1: PERMISSION REQUIRED
# ---------------------------------------------

def test_permission_required(setup_followups):

    agency, _, _ = setup_followups

    result = agency.schedule(
        "LEAD001", future_time()
    )

    assert result["status"] == "permission_required"


# ---------------------------------------------
# TEST 2: SCHEDULE FOLLOW-UP
# ---------------------------------------------

def test_schedule_followup(setup_followups):

    agency, _, _ = setup_followups

    agency.grant_test_permission("LEAD001")

    result = agency.schedule(
        "LEAD001", future_time()
    )

    assert result["status"] == "scheduled"
    assert result["followup_id"].startswith("FU-")


# ---------------------------------------------
# TEST 3: FUTURE FOLLOW-UP IS NOT DUE
# ---------------------------------------------

def test_future_followup_not_due(setup_followups):

    agency, _, _ = setup_followups

    agency.grant_test_permission("LEAD001")
    agency.schedule("LEAD001", future_time())

    assert agency.due_followups() == []


# ---------------------------------------------
# TEST 4: IDENTIFY DUE FOLLOW-UP
# ---------------------------------------------

def test_due_followup(setup_followups):

    agency, _, _ = setup_followups

    agency.grant_test_permission("LEAD001")

    result = agency.schedule(
        "LEAD001", future_time()
    )

    make_due(result["followup_id"])

    due = agency.due_followups()

    assert len(due) == 1
    assert due[0]["followup_id"] == result["followup_id"]


# ---------------------------------------------
# TEST 5: PREPARE DRAFT
# ---------------------------------------------

def test_prepare_draft(setup_followups):

    agency, _, _ = setup_followups

    agency.grant_test_permission("LEAD001")

    result = agency.schedule(
        "LEAD001", future_time()
    )

    make_due(result["followup_id"])

    draft = agency.prepare_draft(
        result["followup_id"]
    )

    assert draft["status"] == "draft_ready"
    assert "Hello John" in draft["draft"]


# ---------------------------------------------
# TEST 6: APPROVE DRAFT
# ---------------------------------------------

def test_approve_draft(setup_followups):

    agency, _, _ = setup_followups

    agency.grant_test_permission("LEAD001")

    result = agency.schedule(
        "LEAD001", future_time()
    )

    make_due(result["followup_id"])

    agency.prepare_draft(result["followup_id"])

    approval = agency.approve(result["followup_id"])

    assert approval["status"] == "approved"
    assert "No message has been sent" in approval["message"]


# ---------------------------------------------
# TEST 7: OPT OUT CANCELS FOLLOW-UP
# ---------------------------------------------

def test_opt_out(setup_followups):

    agency, _, _ = setup_followups

    agency.grant_test_permission("LEAD001")

    result = agency.schedule(
        "LEAD001", future_time()
    )

    optout = agency.opt_out("LEAD001")

    assert optout["status"] == "opted_out"

    new_schedule = agency.schedule(
        "LEAD001", future_time()
    )

    assert new_schedule["status"] == "permission_required"

    conn = database.get_connection()

    try:
        status = conn.execute(
            """
            SELECT status FROM agency_followups
            WHERE followup_id = ?
            """,
            (result["followup_id"],),
        ).fetchone()[0]

        assert status == "cancelled"

    finally:
        conn.close()


# ---------------------------------------------
# TEST 8: AGENCY ISOLATION
# ---------------------------------------------

def test_agency_isolation(setup_followups):

    agency_a, agency_b, _ = setup_followups

    agency_a.grant_test_permission("LEAD001")

    result = agency_a.schedule(
        "LEAD001", future_time()
    )

    make_due(result["followup_id"])

    assert len(agency_a.due_followups()) == 1
    assert agency_b.due_followups() == []

    other = agency_b.prepare_draft(
        result["followup_id"]
    )

    assert other["status"] == "not_found"


# ---------------------------------------------
# TEST 9: REVOKED KEY BLOCKS ACCESS
# ---------------------------------------------

def test_revoked_key(setup_followups):

    agency, _, key_a = setup_followups

    revoke_agency_key(key_a["key_id"])

    with pytest.raises(AgencyPermissionError):
        agency.due_followups()


# ---------------------------------------------
# TEST 10: UNKNOWN LEAD
# ---------------------------------------------

def test_unknown_lead(setup_followups):

    agency, _, _ = setup_followups

    result = agency.grant_test_permission(
        "NOT_A_REAL_LEAD"
    )

    assert result["status"] == "not_found"
