
"""
PROPERTY DOCUMENT CHAT INTEGRATION TESTS

Uses a temporary database, fictional
customer, fictional documents and mock AI.

No OpenAI API credits are consumed.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import database, chat_api
from app import customer_sessions as customers
from app.property_documents import import_document
from app.api import app


@pytest.fixture
def env(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "document_chat_test.db",
    )

    # Anvaro test setup: published examples
    if __package__:
        from .anvaro_example_inventory import published_examples
    else:
        from anvaro_example_inventory import published_examples
    published_examples(tmp_path, 'AGENCY001',
        [{'property_id': 'AG001', 'area': 'Canary Wharf'},
         {'property_id': 'AG002', 'area': 'Stratford'}]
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
            if key == "fake-agency"
            else None
        ),
    )

    def fake_properties(key):
        return {
            "status": "success",
            "agency_id": "AGENCY001",
            "properties": [
                {
                    "property_id": "AG001",
                    "area": "Canary Wharf",
                },
                {
                    "property_id": "AG002",
                    "area": "Stratford",
                },
            ],
        }

    monkeypatch.setattr(
        chat_api,
        "list_authenticated_properties",
        fake_properties,
    )

    calls = []

    class FakeResponses:

        def create(self, **kwargs):
            calls.append(kwargs)

            return SimpleNamespace(
                output_text=(
                    "The document states EPC B [1]."
                )
            )

    monkeypatch.setattr(
        chat_api,
        "get_openai_client",
        lambda: SimpleNamespace(
            responses=FakeResponses()
        ),
    )

    brochure = tmp_path / "brochure.txt"

    brochure.write_text(
        "AG001 fictional apartment. "
        "EPC rating B. "
        "Parking not included. "
        "Pets require landlord approval.",
        encoding="utf-8",
    )

    import_document(
        "AGENCY001",
        "AG001",
        brochure,
    )

    headers = {
        "Authorization": "Bearer fake-agency",
        "X-Customer-Token": (
            customer["customer_token"]
        ),
    }

    with TestClient(app) as client:
        yield client, headers, calls


def test_brochure_evidence(env):

    client, headers, calls = env

    response = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": (
                "What is the EPC rating for AG001?"
            )
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data["sources"]) == 1

    assert data["sources"][0]["filename"] == (
        "brochure.txt"
    )

    assert "EPC rating B" in (
        calls[-1]["instructions"]
    )


def test_followup_document_question(env):

    client, headers, calls = env

    first = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": (
                "What is the EPC rating for AG001?"
            )
        },
    )

    assert first.status_code == 200

    session_id = first.json()["session_id"]

    second = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": "Is parking included?",
            "session_id": session_id,
        },
    )

    assert second.status_code == 200

    assert len(second.json()["sources"]) == 1

    assert "Parking not included" in (
        calls[-1]["instructions"]
    )


def test_other_property_evidence_not_used(env):

    client, headers, calls = env

    response = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": (
                "What is the EPC for AG002?"
            )
        },
    )

    assert response.status_code == 200

    assert response.json()["sources"] == []

    assert "EPC rating B" not in (
        calls[-1]["instructions"]
    )


def test_general_search_has_no_documents(env):

    client, headers, calls = env

    response = client.post(
        "/v1/chat",
        headers=headers,
        json={
            "message": (
                "Show me apartments in Canary Wharf"
            )
        },
    )

    assert response.status_code == 200

    assert response.json()["sources"] == []

    assert "PROPERTY DOCUMENT EVIDENCE" not in (
        calls[-1]["instructions"]
    )


def test_customer_token_required(env):

    client, headers, calls = env

    response = client.post(
        "/v1/chat",
        headers={
            "Authorization": "Bearer fake-agency"
        },
        json={
            "message": (
                "What is the EPC for AG001?"
            )
        },
    )

    assert response.status_code == 401

    assert not calls
