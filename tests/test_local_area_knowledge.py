
"""
LOCAL AREA INTELLIGENCE TESTS

- Curated area retrieval
- Topic selection
- Unknown area handling
- Agency inventory restriction
- Conversation follow-up context
- Authenticated FastAPI integration

No live API calls.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import database
from app import chat_api
from app import customer_sessions as customers

from app.local_area_knowledge import (
    choose_area,
    area_evidence,
    area_instructions,
)

from app.api import app


PROPERTIES = [
    {
        "property_id": "AG001",
        "area": "Canary Wharf",
        "price": 2450,
    },
    {
        "property_id": "AG002",
        "area": "Stratford",
        "price": 1950,
    },
    {
        "property_id": "AG003",
        "area": "Ilford",
        "price": 1750,
    },
]


# TEST 1 - CANARY WHARF TRANSPORT

def test_canary_wharf_transport():

    sources = area_evidence(
        "What transport is in Canary Wharf?",
        [],
        PROPERTIES,
    )

    assert len(sources) == 1
    assert sources[0]["area"] == "Canary Wharf"
    assert sources[0]["topic"] == "transport"
    assert "Jubilee" in sources[0]["fact"]


# TEST 2 - STRATFORD AMENITIES

def test_stratford_amenities():

    sources = area_evidence(
        "What shopping is available in Stratford?",
        [],
        PROPERTIES,
    )

    assert len(sources) == 1
    assert sources[0]["area"] == "Stratford"
    assert sources[0]["topic"] == "amenities"


# TEST 3 - ILFORD TRANSPORT

def test_ilford_transport():

    sources = area_evidence(
        "Tell me about trains in Ilford.",
        [],
        PROPERTIES,
    )

    assert len(sources) == 1
    assert "Elizabeth line" in sources[0]["fact"]


# TEST 4 - UNKNOWN AREA

def test_unknown_area():

    sources = area_evidence(
        "What transport is available in Bristol?",
        [],
        PROPERTIES,
    )

    assert sources == []


# TEST 5 - UNAVAILABLE AGENCY AREA

def test_agency_area_restriction():

    agency_properties = [
        {
            "property_id": "AG001",
            "area": "Canary Wharf",
        }
    ]

    sources = area_evidence(
        "What trains are in Stratford?",
        [],
        agency_properties,
    )

    assert sources == []


# TEST 6 - CONVERSATION CONTEXT

def test_area_followup():

    history = [
        {
            "role": "user",
            "content": (
                "Tell me about Stratford."
            ),
        },
        {
            "role": "assistant",
            "content": "How can I help?",
        },
    ]

    area = choose_area(
        "What transport does it have?",
        history,
        PROPERTIES,
    )

    assert area == "stratford"


# TEST 7 - PROPERTY ID CONTEXT

def test_property_id_context():

    area = choose_area(
        "What transport is near AG001?",
        [],
        PROPERTIES,
    )

    assert area == "canary wharf"


# TEST 8 - SOURCE INSTRUCTIONS

def test_source_instructions():

    sources = area_evidence(
        "What trains are in Ilford?",
        [],
        PROPERTIES,
    )

    instructions = area_instructions(
        sources,
        start_index=2,
    )

    assert "[2]" in instructions
    assert "National Rail" in instructions
    assert "live" in instructions.lower()


# ==========================================
# FASTAPI INTEGRATION TESTS
# ==========================================

@pytest.fixture
def api_environment(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "local_area_test.db",
    )

    # Anvaro test setup: published examples
    if __package__:
        from .anvaro_example_inventory import published_examples
    else:
        from anvaro_example_inventory import published_examples
    published_examples(tmp_path, 'AGENCY001',
        [{'property_id': 'AG001', 'area': 'Canary Wharf', 'price': 2450},
         {'property_id': 'AG002', 'area': 'Stratford', 'price': 1950},
         {'property_id': 'AG003', 'area': 'Ilford', 'price': 1750}]
    )

    customers.initialize_customer_sessions()

    customer = customers.create_demo_customer(
        "AGENCY001"
    )

    monkeypatch.setattr(
        chat_api,
        "authenticate_agency",
        lambda key: (
            "AGENCY001"
            if key == "demo-agency"
            else None
        ),
    )

    monkeypatch.setattr(
        chat_api,
        "list_authenticated_properties",
        lambda key: {
            "status": "success",
            "agency_id": "AGENCY001",
            "count": len(PROPERTIES),
            "properties": PROPERTIES,
        },
    )

    calls = []

    class FakeResponses:

        def create(self, **kwargs):
            calls.append(kwargs)

            return SimpleNamespace(
                output_text=(
                    "Canary Wharf is served by "
                    "several transport connections."
                )
            )

    monkeypatch.setattr(
        chat_api,
        "get_openai_client",
        lambda: SimpleNamespace(
            responses=FakeResponses()
        ),
    )

    headers = {
        "Authorization": "Bearer demo-agency",
        "X-Customer-Token": (
            customer["customer_token"]
        ),
    }

    with TestClient(app) as client:
        yield client, headers, calls


# TEST 9 - LOCAL AREA CHAT

def test_local_area_chat(api_environment):

    client, headers, calls = api_environment

    response = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": (
                "What transport is in Canary Wharf?"
            ),
            "session_id": None,
        },
    )

    assert response.status_code == 200

    result = response.json()

    assert result["agency_id"] == "AGENCY001"
    assert len(result["sources"]) >= 1

    assert result["sources"][0]["type"] == "area"

    assert "CURATED LOCAL AREA FACTS" in (
        calls[-1]["instructions"]
    )


# TEST 10 - CUSTOMER AUTH REQUIRED

def test_customer_auth_required(api_environment):

    client, headers, calls = api_environment

    response = client.post(
        "/v1/chat",
        headers={
            "Authorization": "Bearer demo-agency"
        },
        json={
            "message": (
                "What transport is in Canary Wharf?"
            )
        },
    )

    assert response.status_code == 401


# TEST 11 - GENERAL PROPERTY SEARCH

def test_general_property_search(api_environment):

    client, headers, calls = api_environment

    response = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": (
                "Show me two-bedroom flats "
                "under £2500."
            ),
            "session_id": None,
        },
    )

    assert response.status_code == 200
    assert response.json()["sources"] == []

    assert "CURATED LOCAL AREA FACTS" not in (
        calls[-1]["instructions"]
    )
