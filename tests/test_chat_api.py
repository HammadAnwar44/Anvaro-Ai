
"""
AI ESTATE AGENT - CHAT API TESTS

Single-customer test version.

Compatible with Step 33 customer authentication
and Step 34/35 account infrastructure.

- One fictional customer per test
- Temporary SQLite database
- Mock agency authentication
- Mock OpenAI responses
- No real API keys
- No OpenAI charges
- No changes to actual agency data
"""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import database
from app.api import app
from app import chat_api
from app import conversation_store as store
from app import customer_sessions as customers


# ==========================================
# TEST CONFIGURATION
# ==========================================

TEST_AGENCY_ID = "AGENCY001"
TEST_AGENCY_KEY = "fictional-agency-test-key"


# ==========================================
# CREATE ONE FICTIONAL CUSTOMER
# ==========================================

@pytest.fixture
def setup_chat(tmp_path, monkeypatch):

    # Use an isolated temporary database.
    # Never use the actual estate_agent.db.

    test_database = tmp_path / "chat_test.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        test_database,
    )

    # Anvaro test setup: published examples
    if __package__:
        from .anvaro_example_inventory import published_examples
    else:
        from anvaro_example_inventory import published_examples
    published_examples(tmp_path, 'AGENCY001',
        [{'property_id': 'AG001',
          'area': 'Canary Wharf',
          'postcode': 'E14 5AB',
          'price': 2450,
          'bedrooms': 2,
          'bathrooms': 2,
          'property_type': 'Apartment',
          'listing_type': 'rent',
          'description': 'Modern furnished apartment',
          'furnished': True,
          'features': ['Balcony', 'Gym', 'Concierge']},
         {'property_id': 'AG002',
          'area': 'Stratford',
          'postcode': 'E15 2XY',
          'price': 1950,
          'bedrooms': 2,
          'bathrooms': 1,
          'property_type': 'Flat',
          'listing_type': 'rent',
          'description': 'Bright apartment near station',
          'furnished': True,
          'features': ['Near station', 'Secure entry']}]
    )

    # Initialise temporary customer tables.

    customers.initialize_customer_sessions()

    # Create exactly ONE fictional customer.

    customer = customers.create_demo_customer(
        TEST_AGENCY_ID
    )

    # --------------------------------------
    # MOCK AGENCY AUTHENTICATION
    # --------------------------------------

    def fake_authenticate(api_key):

        if api_key == TEST_AGENCY_KEY:
            return TEST_AGENCY_ID

        return None

    # --------------------------------------
    # MOCK PROPERTY INVENTORY
    # --------------------------------------

    def fake_properties(api_key):

        if api_key != TEST_AGENCY_KEY:
            return {
                "status": "unauthorized"
            }

        return {
            "status": "success",
            "agency_id": TEST_AGENCY_ID,
            "count": 2,
            "properties": [
                {
                    "property_id": "AG001",
                    "listing_type": "rent",
                    "area": "Canary Wharf",
                    "postcode": "E14 5AB",
                    "price": 2450,
                    "bedrooms": 2,
                    "bathrooms": 2,
                    "property_type": "Apartment",
                    "furnished": True,
                    "available_from": "2026-12-15",
                    "description": (
                        "Modern furnished apartment"
                    ),
                    "features": [
                        "Balcony",
                        "Gym",
                        "Concierge",
                    ],
                },
                {
                    "property_id": "AG002",
                    "listing_type": "rent",
                    "area": "Stratford",
                    "postcode": "E15 2XY",
                    "price": 1950,
                    "bedrooms": 2,
                    "bathrooms": 1,
                    "property_type": "Flat",
                    "furnished": True,
                    "available_from": "2026-12-20",
                    "description": (
                        "Bright apartment near station"
                    ),
                    "features": [
                        "Near station",
                        "Secure entry",
                    ],
                },
            ],
        }

    # --------------------------------------
    # MOCK OPENAI
    # --------------------------------------

    class FakeResponses:

        def __init__(self):
            self.calls = []

        def create(self, **kwargs):

            # Capture the exact request snapshot.
            # Prevent mutable-history test errors.

            self.calls.append(
                deepcopy(kwargs)
            )

            return SimpleNamespace(
                output_text=(
                    "I found a fictional property "
                    "matching your requirements."
                )
            )

    fake_ai = FakeResponses()

    fake_client = SimpleNamespace(
        responses=fake_ai
    )

    # --------------------------------------
    # APPLY MOCKS
    # --------------------------------------

    monkeypatch.setattr(
        chat_api,
        "authenticate_agency",
        fake_authenticate,
    )

    monkeypatch.setattr(
        chat_api,
        "list_authenticated_properties",
        fake_properties,
    )

    monkeypatch.setattr(
        chat_api,
        "get_openai_client",
        lambda: fake_client,
    )

    # --------------------------------------
    # HEADERS FOR ONE CUSTOMER
    # --------------------------------------

    def headers():

        return {
            "Authorization": (
                f"Bearer {TEST_AGENCY_KEY}"
            ),
            "X-Customer-Token": (
                customer["customer_token"]
            ),
        }

    with TestClient(app) as client:

        yield {
            "client": client,
            "headers": headers,
            "customer": customer,
            "fake_ai": fake_ai,
        }


# ==========================================
# HELPER FUNCTION
# ==========================================

def send_message(
    environment,
    message,
    session_id=None,
):

    return environment["client"].post(
        "/v1/chat",
        headers=environment["headers"](),
        json={
            "message": message,
            "session_id": session_id,
        },
    )


# ==========================================
# TEST 1 - AGENCY AUTHENTICATION REQUIRED
# ==========================================

def test_agency_authentication_required(setup_chat):

    response = setup_chat["client"].post(
        "/v1/chat",
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 401


# ==========================================
# TEST 2 - CUSTOMER TOKEN REQUIRED
# ==========================================

def test_customer_token_required(setup_chat):

    response = setup_chat["client"].post(
        "/v1/chat",
        headers={
            "Authorization": (
                f"Bearer {TEST_AGENCY_KEY}"
            )
        },
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 401


# ==========================================
# TEST 3 - INVALID CUSTOMER TOKEN
# ==========================================

def test_invalid_customer_token(setup_chat):

    response = setup_chat["client"].post(
        "/v1/chat",
        headers={
            "Authorization": (
                f"Bearer {TEST_AGENCY_KEY}"
            ),
            "X-Customer-Token": "invalid-test-token",
        },
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 401


# ==========================================
# TEST 4 - INVALID AGENCY KEY
# ==========================================

def test_invalid_agency_key(setup_chat):

    response = setup_chat["client"].post(
        "/v1/chat",
        headers={
            "Authorization": "Bearer wrong-key",
            "X-Customer-Token": (
                setup_chat["customer"]["customer_token"]
            ),
        },
        json={
            "message": "Hello"
        },
    )

    assert response.status_code == 401


# ==========================================
# TEST 5 - SUCCESSFUL CHAT
# ==========================================

def test_successful_chat(setup_chat):

    response = send_message(
        setup_chat,
        "Show me apartments in Canary Wharf.",
    )

    assert response.status_code == 200

    result = response.json()

    assert result["agency_id"] == TEST_AGENCY_ID

    assert len(result["session_id"]) == 32

    assert result["reply"]


# ==========================================
# TEST 6 - CONVERSATION MEMORY
# ==========================================

def test_conversation_memory(setup_chat):

    first = send_message(
        setup_chat,
        "Hello",
    )

    assert first.status_code == 200

    session_id = first.json()["session_id"]

    second = send_message(
        setup_chat,
        "What about Stratford?",
        session_id,
    )

    assert second.status_code == 200

    assert second.json()["session_id"] == session_id

    # The second call to OpenAI receives
    # three messages in its input.

    input_history = setup_chat["fake_ai"].calls[-1][
        "input"
    ]

    assert len(input_history) == 3

    assert input_history[0]["role"] == "user"

    assert input_history[0]["content"] == "Hello"

    assert input_history[1]["role"] == "assistant"

    assert input_history[2]["role"] == "user"

    assert input_history[2]["content"] == (
        "What about Stratford?"
    )

    # Four messages should now be saved
    # in SQLite after the AI replies.

    customer_id = setup_chat["customer"]["customer_id"]

    saved = customers.read_owned_session(
        TEST_AGENCY_ID,
        customer_id,
        session_id,
    )

    assert len(saved["history"]) == 4


# ==========================================
# TEST 7 - UNKNOWN SESSION
# ==========================================

def test_unknown_session(setup_chat):

    response = send_message(
        setup_chat,
        "Continue conversation",
        "a" * 32,
    )

    assert response.status_code == 404


# ==========================================
# TEST 8 - PROPERTY INVENTORY
# ==========================================

def test_property_inventory(setup_chat):

    response = send_message(
        setup_chat,
        "Show available properties",
    )

    assert response.status_code == 200

    instructions = setup_chat["fake_ai"].calls[-1][
        "instructions"
    ]

    assert "AG001" in instructions

    assert "AG002" in instructions

    assert "Canary Wharf" in instructions

    assert "Stratford" in instructions


# ==========================================
# TEST 9 - EMPTY MESSAGE
# ==========================================

def test_empty_message(setup_chat):

    response = send_message(
        setup_chat,
        "",
    )

    assert response.status_code == 422


# ==========================================
# TEST 10 - HISTORY LIMIT
# ==========================================

def test_history_limit(setup_chat):

    first = send_message(
        setup_chat,
        "First message",
    )

    assert first.status_code == 200

    session_id = first.json()["session_id"]

    for number in range(8):

        response = send_message(
            setup_chat,
            f"Question {number}",
            session_id,
        )

        assert response.status_code == 200

    customer_id = setup_chat["customer"]["customer_id"]

    saved = customers.read_owned_session(
        TEST_AGENCY_ID,
        customer_id,
        session_id,
    )

    assert len(saved["history"]) <= 12

    assert saved["history"][-1]["role"] == (
        "assistant"
    )


# ==========================================
# TEST 11 - OPENAI STORE DISABLED
# ==========================================

def test_openai_store_disabled(setup_chat):

    response = send_message(
        setup_chat,
        "Hello",
    )

    assert response.status_code == 200

    assert setup_chat["fake_ai"].calls[-1][
        "store"
    ] is False


# ==========================================
# TEST 12 - SESSION EXPIRATION
# ==========================================

def test_session_expiration(setup_chat):

    first = send_message(
        setup_chat,
        "Hello",
    )

    assert first.status_code == 200

    session_id = first.json()["session_id"]

    conn = store.get_connection()

    try:
        with conn:
            conn.execute(
                """
                UPDATE agency_chat_sessions
                SET expires_at = 1
                WHERE session_hash = ?
                """,
                (
                    store.token_hash(session_id),
                ),
            )

    finally:
        conn.close()

    response = send_message(
        setup_chat,
        "Continue",
        session_id,
    )

    assert response.status_code == 404


# ==========================================
# TEST 13 - DELETE CONVERSATION
# ==========================================

def test_delete_conversation(setup_chat):

    first = send_message(
        setup_chat,
        "Hello",
    )

    assert first.status_code == 200

    session_id = first.json()["session_id"]

    response = setup_chat["client"].delete(
        f"/v1/chat/sessions/{session_id}",
        headers=setup_chat["headers"](),
    )

    assert response.status_code == 200

    assert response.json()["status"] == "deleted"

    continuation = send_message(
        setup_chat,
        "Continue",
        session_id,
    )

    assert continuation.status_code == 404


# ==========================================
# TEST 14 - SQLITE CONVERSATION PERSISTENCE
# ==========================================

def test_sqlite_persistence(setup_chat):

    response = send_message(
        setup_chat,
        "Hello",
    )

    assert response.status_code == 200

    session_id = response.json()["session_id"]

    customer_id = setup_chat["customer"]["customer_id"]

    # Independently read the stored session
    # using a new SQLite connection.

    saved = customers.read_owned_session(
        TEST_AGENCY_ID,
        customer_id,
        session_id,
    )

    assert saved["version"] == 1

    assert saved["history"][0]["content"] == "Hello"

    assert saved["history"][1]["role"] == (
        "assistant"
    )


# ==========================================
# TEST 15 - REVOKED CUSTOMER CANNOT CHAT
# ==========================================

def test_revoked_customer(setup_chat):

    customer_id = setup_chat["customer"]["customer_id"]

    revoked = customers.revoke_customer(
        TEST_AGENCY_ID,
        customer_id,
    )

    assert revoked is True

    response = send_message(
        setup_chat,
        "Hello",
    )

    assert response.status_code == 401


# ==========================================
# TEST 16 - INVALID SESSION FORMAT
# ==========================================

def test_invalid_session_format(setup_chat):

    response = send_message(
        setup_chat,
        "Continue",
        "not-a-valid-session-id",
    )

    assert response.status_code == 422
