
import pytest

from app import database
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    revoke_agency_key,
)
from app.agency_import import initialise_agency_tables
from app.agency_operations import initialize_operations
from app.followup_management import initialize_followups
from app.messaging_integration import (
    initialize_messaging,
    MessagingService,
)


# ---------------------------------------------
# TEST DATABASE WITH TWO AGENCIES
# ---------------------------------------------

@pytest.fixture
def setup_messaging(tmp_path, monkeypatch):

    db_file = tmp_path / "messaging_test.db"

    monkeypatch.setattr(
        database, "DATABASE_PATH", db_file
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
    initialize_messaging()

    conn = database.get_connection()

    try:
        with conn:

            for agency_id, lead_id, followup_id in [
                ("AGENCY001", "LEAD001", "FU001"),
                ("AGENCY002", "LEAD002", "FU002"),
            ]:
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
                        lead_id, agency_id,
                        "John Smith",
                        "john@example.com",
                        "rent", "Canary Wharf",
                        2500, 2, None, "new",
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

                conn.execute(
                    """
                    INSERT INTO agency_followup_permissions (
                        agency_id, lead_id, permitted,
                        opted_out, updated_at
                    )
                    VALUES (?, ?, 1, 0, ?)
                    """,
                    (
                        agency_id, lead_id,
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

                conn.execute(
                    """
                    INSERT INTO agency_followups (
                        followup_id, agency_id, lead_id,
                        due_at, status, draft_text,
                        created_at, approved_at
                    )
                    VALUES (?, ?, ?, ?, 'approved', ?, ?, ?)
                    """,
                    (
                        followup_id, agency_id, lead_id,
                        "2099-01-01T00:00:00+00:00",
                        "Hello John, this is a fictional follow-up.",
                        "2099-01-01T00:00:00+00:00",
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

    finally:
        conn.close()

    key_a = create_agency_key("AGENCY001")
    key_b = create_agency_key("AGENCY002")

    return (
        MessagingService(key_a["api_key"]),
        MessagingService(key_b["api_key"]),
        key_a,
    )


# ---------------------------------------------
# TEST 1: CHANNEL PERMISSION REQUIRED
# ---------------------------------------------

def test_channel_permission_required(setup_messaging):

    agency, _, _ = setup_messaging

    result = agency.queue_message("FU001", "email")

    assert result["status"] == "permission_required"


# ---------------------------------------------
# TEST 2: QUEUE EMAIL
# ---------------------------------------------

def test_queue_email(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "email")

    result = agency.queue_message("FU001", "email")

    assert result["status"] == "queued"
    assert result["channel"] == "email"
    assert result["message_id"].startswith("MSG-")


# ---------------------------------------------
# TEST 3: SIMULATE EMAIL DELIVERY
# ---------------------------------------------

def test_simulate_email(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "email")

    queued = agency.queue_message("FU001", "email")

    result = agency.simulate_delivery(
        queued["message_id"]
    )

    assert result["status"] == "simulated"
    assert result["note"] == "No email was sent."


# ---------------------------------------------
# TEST 4: SIMULATE WHATSAPP
# ---------------------------------------------

def test_simulate_whatsapp(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "whatsapp")

    queued = agency.queue_message(
        "FU001", "whatsapp"
    )

    result = agency.simulate_delivery(
        queued["message_id"]
    )

    assert result["status"] == "simulated"
    assert result["channel"] == "whatsapp"
    assert "No WhatsApp message" in result["note"]


# ---------------------------------------------
# TEST 5: PREVENT DUPLICATE QUEUEING
# ---------------------------------------------

def test_duplicate_message(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "email")

    first = agency.queue_message("FU001", "email")
    second = agency.queue_message("FU001", "email")

    assert first["status"] == "queued"
    assert second["status"] == "already_queued"
    assert len(agency.outbox()) == 1


# ---------------------------------------------
# TEST 6: CROSS-AGENCY ISOLATION
# ---------------------------------------------

def test_agency_isolation(setup_messaging):

    agency_a, agency_b, _ = setup_messaging

    agency_a.allow_test_channel("LEAD001", "email")

    queued = agency_a.queue_message(
        "FU001", "email"
    )

    assert len(agency_a.outbox()) == 1
    assert agency_b.outbox() == []

    result = agency_b.simulate_delivery(
        queued["message_id"]
    )

    assert result["status"] == "not_found"

    other = agency_b.queue_message(
        "FU001", "email"
    )

    assert other["status"] == "not_found"


# ---------------------------------------------
# TEST 7: OPT-OUT CANCELS QUEUED MESSAGE
# ---------------------------------------------

def test_opt_out(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "email")

    queued = agency.queue_message("FU001", "email")

    result = agency.opt_out_channel(
        "LEAD001", "email"
    )

    assert result["status"] == "opted_out"

    delivery = agency.simulate_delivery(
        queued["message_id"]
    )

    assert delivery["status"] == "not_queued"

    assert agency.outbox()[0]["status"] == "cancelled"


# ---------------------------------------------
# TEST 8: REVOKED KEY
# ---------------------------------------------

def test_revoked_key(setup_messaging):

    agency, _, key = setup_messaging

    revoke_agency_key(key["key_id"])

    with pytest.raises(Exception):
        agency.outbox()


# ---------------------------------------------
# TEST 9: UNAPPROVED FOLLOW-UP IS BLOCKED
# ---------------------------------------------

def test_followup_approval_required(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "email")

    conn = database.get_connection()

    try:
        with conn:
            conn.execute(
                """
                UPDATE agency_followups
                SET status = 'scheduled'
                WHERE followup_id = 'FU001'
                """
            )
    finally:
        conn.close()

    result = agency.queue_message("FU001", "email")

    assert result["status"] == "not_approved"


# ---------------------------------------------
# TEST 10: SIMULATION CANNOT RUN TWICE
# ---------------------------------------------

def test_simulation_not_repeated(setup_messaging):

    agency, _, _ = setup_messaging

    agency.allow_test_channel("LEAD001", "email")

    queued = agency.queue_message("FU001", "email")

    first = agency.simulate_delivery(
        queued["message_id"]
    )

    second = agency.simulate_delivery(
        queued["message_id"]
    )

    assert first["status"] == "simulated"
    assert second["status"] == "not_queued"
    assert second["current_status"] == "simulated"
