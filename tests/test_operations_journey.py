
"""
STEP 6 - END-TO-END OPERATIONS INTEGRATION

Tests the fictional agency workflow:

1. Property -> lead -> booking -> CRM
2. Follow-up -> approval -> mock email
3. Duplicate booking protection
4. Messaging permissions
5. Agency data isolation
6. Mock calendar conflict handling

All tests use temporary data.
No real messages are sent.
No OpenAI credits are consumed.
"""

import json

from datetime import (
    datetime,
    timedelta,
    timezone,
)

import pytest

from app import database

from app.agency_import import (
    initialise_agency_tables,
)

from app.agency_auth import (
    initialize_auth_tables,
    create_agency_key,
)

from app.agency_operations import (
    initialize_operations,
    AgencyOperations,
)

from app.crm_management import (
    initialize_crm,
    CRMService,
)

from app.followup_management import (
    initialize_followups,
    FollowUpService,
)

from app.messaging_integration import (
    initialize_messaging,
    MessagingService,
)

from app.calendar_integration import (
    MockCalendarProvider,
    get_available_calendar_slots,
)


# ==========================================
# 1. TEMPORARY TEST ENVIRONMENT
# ==========================================

@pytest.fixture
def services(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "journey.db",
    )

    conn = database.get_connection()

    try:
        with conn:

            initialise_agency_tables(conn)

            conn.executemany(
                """
                INSERT INTO agencies (
                    agency_id,
                    agency_name
                )
                VALUES (?, ?)
                """,
                [
                    (
                        "AGENCY001",
                        "Fictional One",
                    ),
                    (
                        "AGENCY002",
                        "Fictional Two",
                    ),
                ],
            )

            for agency_id, area in [
                ("AGENCY001", "Canary Wharf"),
                ("AGENCY002", "Stratford"),
            ]:

                conn.execute(
                    """
                    INSERT INTO agency_properties (
                        agency_id,
                        property_id,
                        listing_type,
                        area,
                        postcode,
                        price,
                        bedrooms,
                        bathrooms,
                        property_type,
                        furnished,
                        available_from,
                        description,
                        features,
                        imported_at
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?
                    )
                    """,
                    (
                        agency_id,
                        "AG001",
                        "rent",
                        area,
                        "E14 5AB",
                        2450,
                        2,
                        1,
                        "Flat",
                        1,
                        "2099-01-01",
                        "Fictional property",
                        json.dumps(["Balcony"]),
                        "2099-01-01T00:00:00+00:00",
                    ),
                )

    finally:
        conn.close()

    initialize_auth_tables()
    initialize_operations()
    initialize_crm()
    initialize_followups()
    initialize_messaging()

    first = create_agency_key(
        "AGENCY001"
    )["api_key"]

    second = create_agency_key(
        "AGENCY002"
    )["api_key"]

    return {
        "ops": AgencyOperations(first),
        "crm": CRMService(first),
        "followup": FollowUpService(first),
        "messages": MessagingService(first),

        "other_ops": AgencyOperations(second),
        "other_crm": CRMService(second),
        "other_followup": FollowUpService(second),
        "other_messages": MessagingService(second),
    }


# ==========================================
# 2. CREATE FICTIONAL TEST LEAD
# ==========================================

def make_lead(ops):

    return ops.create_lead(
        {
            "name": "Example Tenant",
            "email": "tenant@example.com",
            "listing_type": "rent",
            "area": "Canary Wharf",
            "max_price": 2500,
            "min_bedrooms": 2,
            "property_id": "AG001",
        },
        confirm=lambda _: "CONFIRM",
    )


# ==========================================
# TEST 1 - COMPLETE CUSTOMER JOURNEY
# ==========================================

def test_end_to_end_fictional_journey(services):

    ops = services["ops"]

    # Create fictional viewing slots.

    slots_result = ops.seed_demo_slots(
        "AG001"
    )

    assert slots_result["status"] == "ready"

    availability = ops.get_viewing_slots(
        "AG001"
    )

    assert availability["status"] == "slots_found"

    slot_id = availability["slots"][0]["slot_id"]

    # Create the customer lead.

    lead = make_lead(ops)

    assert lead["status"] == "saved"

    lead_id = lead["lead_id"]

    # Qualify customer in CRM.

    qualified = services[
        "crm"
    ].update_lead_status(
        lead_id,
        "qualified",
    )

    assert qualified["status"] == "updated"

    # Book the property viewing.

    booking = ops.book_viewing(
        "AG001",
        slot_id,
        "Example Tenant",
        confirm=lambda _: "CONFIRM",
    )

    assert booking["status"] == "confirmed"

    # Update CRM stage.

    crm_result = services[
        "crm"
    ].update_lead_status(
        lead_id,
        "viewing_scheduled",
    )

    assert crm_result["status"] == "updated"

    assert services[
        "crm"
    ].summary()["bookings"] == 1

    # Grant fictional test permission.

    permission = services[
        "followup"
    ].grant_test_permission(
        lead_id
    )

    assert (
        permission["status"]
        == "permission_recorded"
    )

    # Schedule a follow-up.

    due = (
        datetime.now(timezone.utc)
        + timedelta(hours=2)
    )

    followup = services[
        "followup"
    ].schedule(
        lead_id,
        due,
    )

    assert followup["status"] == "scheduled"

    followup_id = followup["followup_id"]

    # Simulate the due date being reached.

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
                        - timedelta(minutes=1)
                    ).isoformat(),
                    followup_id,
                ),
            )
    finally:
        conn.close()

    # Generate a follow-up draft.

    draft = services[
        "followup"
    ].prepare_draft(
        followup_id
    )

    assert draft["status"] == "draft_ready"

    # Approve the draft.

    approved = services[
        "followup"
    ].approve(
        followup_id
    )

    assert approved["status"] == "approved"

    # Permit mock email in the test.

    email_permission = services[
        "messages"
    ].allow_test_channel(
        lead_id,
        "email",
    )

    assert (
        email_permission["status"]
        == "test_permission_recorded"
    )

    # Queue approved follow-up.

    queued = services[
        "messages"
    ].queue_message(
        followup_id,
        "email",
    )

    assert queued["status"] == "queued"

    # Simulate email delivery.

    delivered = services[
        "messages"
    ].simulate_delivery(
        queued["message_id"]
    )

    assert delivered["status"] == "simulated"


# ==========================================
# TEST 2 - PREVENT DUPLICATE BOOKINGS
# ==========================================

def test_booking_cannot_be_duplicated(services):

    ops = services["ops"]

    ops.seed_demo_slots("AG001")

    first = ops.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "Example A",
        confirm=lambda _: "CONFIRM",
    )

    second = ops.book_viewing(
        "AG001",
        "DEMO-AG001-1",
        "Example B",
        confirm=lambda _: "CONFIRM",
    )

    assert first["status"] == "confirmed"

    assert second["status"] == "unavailable"

    assert ops.summary()["bookings"] == 1


# ==========================================
# TEST 3 - PERMISSION AND APPROVAL
# ==========================================

def test_message_requires_permission_and_approval(
    services,
):

    lead = make_lead(
        services["ops"]
    )

    lead_id = lead["lead_id"]

    # No permission yet.

    denied = services[
        "followup"
    ].schedule(
        lead_id,
        (
            datetime.now(timezone.utc)
            + timedelta(hours=2)
        ),
    )

    assert denied["status"] == "permission_required"

    # Grant fictional testing permission.

    services[
        "followup"
    ].grant_test_permission(
        lead_id
    )

    scheduled = services[
        "followup"
    ].schedule(
        lead_id,
        (
            datetime.now(timezone.utc)
            + timedelta(hours=2)
        ),
    )

    assert scheduled["status"] == "scheduled"

    services[
        "messages"
    ].allow_test_channel(
        lead_id,
        "email",
    )

    # A draft must be approved first.

    result = services[
        "messages"
    ].queue_message(
        scheduled["followup_id"],
        "email",
    )

    assert result["status"] == "not_approved"


# ==========================================
# TEST 4 - AGENCY ISOLATION
# ==========================================

def test_second_agency_cannot_read_or_modify_first_agency(
    services,
):

    lead = make_lead(
        services["ops"]
    )

    lead_id = lead["lead_id"]

    # Agency 2 cannot update Agency 1's lead.

    result = services[
        "other_crm"
    ].update_lead_status(
        lead_id,
        "qualified",
    )

    assert result["status"] == "not_found"

    # Agency 2 cannot grant follow-up permission.

    permission = services[
        "other_followup"
    ].grant_test_permission(
        lead_id
    )

    assert permission["status"] == "not_found"

    # Agency 2 cannot authorise messaging.

    message_permission = services[
        "other_messages"
    ].allow_test_channel(
        lead_id,
        "email",
    )

    assert (
        message_permission["status"]
        == "not_found"
    )

    assert services[
        "other_ops"
    ].summary()["leads"] == 0


# ==========================================
# TEST 5 - MOCK CALENDAR CONFLICTS
# ==========================================

def test_mock_calendar_filters_busy_and_other_agency(
    tmp_path,
):

    calendar = tmp_path / "calendar.json"

    calendar.write_text(
        json.dumps(
            {
                "slots": [
                    {
                        "slot_id": "FREE",
                        "agency_id": "AGENCY001",
                        "property_id": "AG001",
                        "date": "2099-06-10",
                        "time": "15:00",
                        "duration_minutes": 30,
                        "status": "available",
                    },
                    {
                        "slot_id": "BUSY",
                        "agency_id": "AGENCY001",
                        "property_id": "AG001",
                        "date": "2099-06-10",
                        "time": "14:00",
                        "duration_minutes": 30,
                        "status": "available",
                    },
                    {
                        "slot_id": "OTHER",
                        "agency_id": "AGENCY002",
                        "property_id": "AG001",
                        "date": "2099-06-10",
                        "time": "16:00",
                        "duration_minutes": 30,
                        "status": "available",
                    },
                ],
                "busy_events": [
                    {
                        "agency_id": "AGENCY001",
                        "start": "2099-06-10T13:00:00Z",
                        "end": "2099-06-10T13:30:00Z",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    result = get_available_calendar_slots(
        MockCalendarProvider(calendar),
        "AGENCY001",
        "AG001",
        now=datetime(
            2099,
            6,
            1,
            tzinfo=timezone.utc,
        ),
    )

    assert result["status"] == "slots_found"

    assert [
        slot["slot_id"]
        for slot in result["slots"]
    ] == ["FREE"]
