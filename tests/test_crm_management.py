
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
from app.crm_management import (
    initialize_crm,
    CRMService,
)


# ---------------------------------------------
# 1. SET UP A FICTIONAL CRM DATABASE
# ---------------------------------------------

@pytest.fixture
def setup_crm(tmp_path, monkeypatch):

    db_file = tmp_path / "crm_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        db_file,
    )

    conn = database.get_connection()

    try:
        with conn:
            initialise_agency_tables(conn)

            conn.executemany(
                """
                INSERT INTO agencies (
                    agency_id, agency_name
                )
                VALUES (?, ?)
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
    initialize_crm()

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
        CRMService(key_a["api_key"]),
        CRMService(key_b["api_key"]),
        key_a,
    )


# ---------------------------------------------
# TEST 1: CRM SUMMARY
# ---------------------------------------------

def test_crm_summary(setup_crm):

    agency_a, _, _ = setup_crm

    result = agency_a.summary()

    assert result["agency_id"] == "AGENCY001"
    assert result["total_leads"] == 1
    assert result["pipeline"]["new"] == 1


# ---------------------------------------------
# TEST 2: LIST ONLY OWN LEADS
# ---------------------------------------------

def test_list_leads_isolated(setup_crm):

    agency_a, agency_b, _ = setup_crm

    first = agency_a.list_leads()
    second = agency_b.list_leads()

    assert len(first) == 1
    assert len(second) == 1

    assert first[0]["lead_id"] == "LEAD001"
    assert second[0]["lead_id"] == "LEAD002"

    assert "email" not in first[0]


# ---------------------------------------------
# TEST 3: UPDATE LEAD STATUS
# ---------------------------------------------

def test_update_lead_status(setup_crm):

    agency_a, _, _ = setup_crm

    result = agency_a.update_lead_status(
        "LEAD001",
        "contacted",
    )

    assert result["status"] == "updated"
    assert result["current_stage"] == "contacted"

    summary = agency_a.summary()

    assert summary["pipeline"]["contacted"] == 1
    assert summary["pipeline"]["new"] == 0


# ---------------------------------------------
# TEST 4: SAVE ACTIVITY HISTORY
# ---------------------------------------------

def test_activity_history(setup_crm):

    agency_a, _, _ = setup_crm

    agency_a.update_lead_status(
        "LEAD001",
        "contacted",
    )

    agency_a.update_lead_status(
        "LEAD001",
        "qualified",
    )

    result = agency_a.lead_history("LEAD001")

    assert result["status"] == "success"
    assert len(result["activities"]) == 2

    assert result["activities"][0]["old_status"] == "new"
    assert result["activities"][1]["new_status"] == "qualified"


# ---------------------------------------------
# TEST 5: REJECT INVALID TRANSITION
# ---------------------------------------------

def test_invalid_transition(setup_crm):

    agency_a, _, _ = setup_crm

    result = agency_a.update_lead_status(
        "LEAD001",
        "converted",
    )

    assert result["status"] == "invalid_transition"
    assert agency_a.summary()["pipeline"]["new"] == 1


# ---------------------------------------------
# TEST 6: BLOCK OTHER AGENCY
# ---------------------------------------------

def test_cross_agency_update_blocked(setup_crm):

    agency_a, agency_b, _ = setup_crm

    result = agency_a.update_lead_status(
        "LEAD002",
        "contacted",
    )

    assert result["status"] == "not_found"
    assert agency_b.summary()["pipeline"]["new"] == 1

    history = agency_a.lead_history("LEAD002")

    assert history["status"] == "not_found"
    assert history["activities"] == []


# ---------------------------------------------
# TEST 7: REVOKED ACCESS KEY
# ---------------------------------------------

def test_revoked_key(setup_crm):

    agency_a, _, key_a = setup_crm

    revoke_agency_key(key_a["key_id"])

    with pytest.raises(AgencyPermissionError):
        agency_a.summary()


# ---------------------------------------------
# TEST 8: UNKNOWN STATUS REJECTED
# ---------------------------------------------

def test_unknown_status(setup_crm):

    agency_a, _, _ = setup_crm

    result = agency_a.update_lead_status(
        "LEAD001",
        "approved_by_magic",
    )

    assert result["status"] == "invalid_status"


# ---------------------------------------------
# TEST 9: DUPLICATE STATUS DOES NOT CREATE EVENT
# ---------------------------------------------

def test_duplicate_status_no_event(setup_crm):

    agency_a, _, _ = setup_crm

    result = agency_a.update_lead_status(
        "LEAD001",
        "new",
    )

    assert result["status"] == "unchanged"

    history = agency_a.lead_history("LEAD001")

    assert history["activities"] == []
