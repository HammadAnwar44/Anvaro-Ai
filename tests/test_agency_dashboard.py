
import json

import pytest

from app import database
from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
    revoke_agency_key,
)
from app.agency_operations import AgencyPermissionError
from app.agency_dashboard import (
    AgencyDashboard,
    check_tables,
    group_counts,
    print_dashboard,
)


# ---------------------------------------------
# 1. FICTIONAL TWO-AGENCY DATABASE
# ---------------------------------------------

@pytest.fixture
def setup_dashboard(tmp_path, monkeypatch):

    db_file = tmp_path / "dashboard_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        db_file,
    )

    conn = database.get_connection()

    try:
        with conn:

            conn.executescript("""
                CREATE TABLE agencies (
                    agency_id TEXT PRIMARY KEY,
                    agency_name TEXT NOT NULL
                );

                CREATE TABLE agency_properties (
                    agency_id TEXT NOT NULL,
                    property_id TEXT NOT NULL,
                    listing_type TEXT NOT NULL
                );

                CREATE TABLE agency_leads (
                    agency_id TEXT NOT NULL,
                    lead_id TEXT NOT NULL,
                    status TEXT NOT NULL
                );

                CREATE TABLE agency_bookings (
                    agency_id TEXT NOT NULL,
                    booking_id TEXT NOT NULL
                );

                CREATE TABLE agency_followups (
                    agency_id TEXT NOT NULL,
                    followup_id TEXT NOT NULL,
                    status TEXT NOT NULL
                );

                CREATE TABLE agency_message_outbox (
                    agency_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    status TEXT NOT NULL
                );
            """)

            conn.executemany(
                """
                INSERT INTO agencies
                    (agency_id, agency_name)
                VALUES (?, ?)
                """,
                [
                    ("AGENCY001", "Demo Agency One"),
                    ("AGENCY002", "Demo Agency Two"),
                ],
            )

            conn.executemany(
                """
                INSERT INTO agency_properties
                    (agency_id, property_id, listing_type)
                VALUES (?, ?, ?)
                """,
                [
                    ("AGENCY001", "AG001", "rent"),
                    ("AGENCY001", "AG002", "rent"),
                    ("AGENCY001", "AG003", "sale"),
                    ("AGENCY002", "AG001", "rent"),
                ],
            )

            conn.executemany(
                """
                INSERT INTO agency_leads
                    (agency_id, lead_id, status)
                VALUES (?, ?, ?)
                """,
                [
                    ("AGENCY001", "LEAD001", "new"),
                    ("AGENCY001", "LEAD002", "qualified"),
                    ("AGENCY002", "LEAD003", "converted"),
                ],
            )

            conn.execute(
                """
                INSERT INTO agency_bookings
                    (agency_id, booking_id)
                VALUES (?, ?)
                """,
                ("AGENCY001", "BOOK001"),
            )

            conn.executemany(
                """
                INSERT INTO agency_followups
                    (agency_id, followup_id, status)
                VALUES (?, ?, ?)
                """,
                [
                    ("AGENCY001", "FU001", "draft_ready"),
                    ("AGENCY001", "FU002", "approved"),
                    ("AGENCY002", "FU003", "scheduled"),
                ],
            )

            conn.executemany(
                """
                INSERT INTO agency_message_outbox
                    (agency_id, message_id, channel, status)
                VALUES (?, ?, ?, ?)
                """,
                [
                    ("AGENCY001", "MSG001",
                     "email", "simulated"),

                    ("AGENCY001", "MSG002",
                     "whatsapp", "queued"),

                    ("AGENCY002", "MSG003",
                     "email", "simulated"),
                ],
            )

    finally:
        conn.close()

    initialize_auth_tables()

    key_a = create_agency_key("AGENCY001")
    key_b = create_agency_key("AGENCY002")

    return (
        AgencyDashboard(key_a["api_key"]),
        AgencyDashboard(key_b["api_key"]),
        key_a,
    )


# ---------------------------------------------
# TEST 1: AGENCY INFORMATION
# ---------------------------------------------

def test_agency_info(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    report = agency_a.get_report()

    assert report["agency_id"] == "AGENCY001"
    assert report["agency_name"] == "Demo Agency One"


# ---------------------------------------------
# TEST 2: PROPERTY COUNTS
# ---------------------------------------------

def test_property_counts(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    report = agency_a.get_report()

    assert report["properties"]["total"] == 3

    assert (
        report["properties"]["by_listing_type"]["rent"]
        == 2
    )

    assert (
        report["properties"]["by_listing_type"]["sale"]
        == 1
    )


# ---------------------------------------------
# TEST 3: CRM PIPELINE
# ---------------------------------------------

def test_lead_pipeline(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    report = agency_a.get_report()

    assert report["leads"]["total"] == 2

    assert report["leads"]["pipeline"]["new"] == 1

    assert report["leads"]["pipeline"]["qualified"] == 1


# ---------------------------------------------
# TEST 4: BOOKINGS
# ---------------------------------------------

def test_booking_count(setup_dashboard):

    agency_a, agency_b, _ = setup_dashboard

    assert agency_a.get_report()["bookings"]["total"] == 1

    assert agency_b.get_report()["bookings"]["total"] == 0


# ---------------------------------------------
# TEST 5: FOLLOW-UP COUNTS
# ---------------------------------------------

def test_followup_counts(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    result = agency_a.get_report()["followups"]

    assert result["total"] == 2
    assert result["by_status"]["draft_ready"] == 1
    assert result["by_status"]["approved"] == 1


# ---------------------------------------------
# TEST 6: MESSAGE COUNTS
# ---------------------------------------------

def test_message_counts(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    result = agency_a.get_report()["messages"]

    assert result["total"] == 2

    assert result["by_channel"]["email"]["simulated"] == 1

    assert result["by_channel"]["whatsapp"]["queued"] == 1


# ---------------------------------------------
# TEST 7: AGENCY ISOLATION
# ---------------------------------------------

def test_agency_isolation(setup_dashboard):

    agency_a, agency_b, _ = setup_dashboard

    first = agency_a.get_report()
    second = agency_b.get_report()

    assert first["properties"]["total"] == 3
    assert second["properties"]["total"] == 1

    assert first["leads"]["total"] == 2
    assert second["leads"]["total"] == 1

    assert first["messages"]["total"] == 2
    assert second["messages"]["total"] == 1


# ---------------------------------------------
# TEST 8: REVOKED KEY
# ---------------------------------------------

def test_revoked_access_key(setup_dashboard):

    agency_a, _, key_a = setup_dashboard

    assert agency_a.get_report()["agency_id"] == (
        "AGENCY001"
    )

    assert revoke_agency_key(
        key_a["key_id"]
    ) is True

    with pytest.raises(AgencyPermissionError):
        agency_a.get_report()


# ---------------------------------------------
# TEST 9: NO PERSONAL DATA IN REPORT
# ---------------------------------------------

def test_report_excludes_personal_data(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    report = agency_a.get_report()
    encoded = json.dumps(report)

    assert "customer_name" not in encoded
    assert "email_address" not in encoded
    assert "api_key" not in encoded
    assert "draft_text" not in encoded


# ---------------------------------------------
# TEST 10: PRINT TERMINAL DASHBOARD
# ---------------------------------------------

def test_dashboard_printing(setup_dashboard, capsys):

    agency_a, _, _ = setup_dashboard

    print_dashboard(agency_a.get_report())

    output = capsys.readouterr().out

    assert "AGENCY DASHBOARD" in output
    assert "Demo Agency One" in output
    assert "Total properties: 3" in output
    assert "Total leads: 2" in output


# ---------------------------------------------
# TEST 11: REPORT DOES NOT MODIFY DATA
# ---------------------------------------------

def test_read_only_report(setup_dashboard):

    agency_a, _, _ = setup_dashboard

    first = agency_a.get_report()
    second = agency_a.get_report()

    assert first["properties"] == second["properties"]
    assert first["leads"] == second["leads"]
    assert first["messages"] == second["messages"]


# ---------------------------------------------
# TEST 12: INVALID INTERNAL TABLE
# ---------------------------------------------

def test_invalid_group_table(setup_dashboard):

    conn = database.get_connection()

    try:
        with pytest.raises(ValueError):
            group_counts(
                conn,
                "agency_credentials",
                "AGENCY001",
                ("new",),
            )
    finally:
        conn.close()


# ---------------------------------------------
# TEST 13: MISSING TABLE DETECTION
# ---------------------------------------------

def test_missing_table_detected(tmp_path):

    conn = __import__("sqlite3").connect(":memory:")

    try:
        with pytest.raises(RuntimeError):
            check_tables(conn)
    finally:
        conn.close()
