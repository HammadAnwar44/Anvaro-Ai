
"""
STEP 5 - HUMAN HANDOFF API TESTS

Tests:
1. Customer request and staff status
2. Explicit consent requirement
3. Invalid property protection
4. Agency isolation
5. Customer authentication

No OpenAI API calls.
No real customer information.
"""

import pytest

from fastapi.testclient import TestClient

from app import database
from app import chat_api

from app import (
    customer_sessions as customers,
)

from app.api import app


# ==========================================
# 1. TEST ENVIRONMENT
# ==========================================

@pytest.fixture
def setup(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "handoffs.db",
    )

    # Anvaro test setup: published examples
    if __package__:
        from .anvaro_example_inventory import published_examples
    else:
        from anvaro_example_inventory import published_examples
    published_examples(tmp_path, 'AGENCY001',
        [{'property_id': 'AG001', 'area': 'Canary Wharf'}]
    )

    customers.initialize_customer_sessions()

    customer_one = (
        customers.create_demo_customer(
            "AGENCY001"
        )
    )

    customer_two = (
        customers.create_demo_customer(
            "AGENCY002"
        )
    )

    agency_keys = {
        "key-one": "AGENCY001",
        "key-two": "AGENCY002",
    }

    monkeypatch.setattr(
        chat_api,
        "authenticate_agency",
        lambda key: agency_keys.get(key),
    )

    def fake_inventory(key):

        return {
            "status": "success",
            "agency_id": agency_keys[key],
            "properties": [
                {
                    "property_id": "AG001",
                    "area": "Canary Wharf",
                }
            ],
        }

    monkeypatch.setattr(
        chat_api,
        "list_authenticated_properties",
        fake_inventory,
    )

    headers_one = {
        "Authorization": "Bearer key-one",
        "X-Customer-Token": (
            customer_one["customer_token"]
        ),
    }

    headers_two = {
        "Authorization": "Bearer key-two",
        "X-Customer-Token": (
            customer_two["customer_token"]
        ),
    }

    with TestClient(app) as client:

        yield (
            client,
            headers_one,
            headers_two,
        )


# ==========================================
# 2. REQUEST HELPER
# ==========================================

def make_request(
    client,
    headers,
    **kwargs,
):

    data = {
        "reason": "speak_to_agent",
        "message": (
            "Please arrange a call "
            "with a human agent."
        ),
        "consent_to_share": True,
    }

    data.update(kwargs)

    return client.post(
        "/v1/handoffs",
        json=data,
        headers=headers,
    )


# ==========================================
# TEST 1 - CREATE AND UPDATE HANDOFF
# ==========================================

def test_customer_request_and_staff_status(
    setup,
):

    client, one, two = setup

    response = make_request(
        client,
        one,
        property_id="AG001",
    )

    assert response.status_code == 201

    handoff_id = response.json()[
        "handoff_id"
    ]

    staff_response = client.get(
        "/v1/handoffs",
        headers={
            "Authorization": "Bearer key-one"
        },
    )

    assert staff_response.status_code == 200

    assert (
        staff_response.json()["handoffs"][0][
            "handoff_id"
        ]
        == handoff_id
    )

    update = client.patch(
        f"/v1/handoffs/{handoff_id}",
        headers={
            "Authorization": "Bearer key-one"
        },
        json={
            "status": "in_progress",
            "staff_note": "Will follow up.",
        },
    )

    assert update.status_code == 200

    assert (
        update.json()["status"]
        == "in_progress"
    )


# ==========================================
# TEST 2 - CONSENT REQUIRED
# ==========================================

def test_consent_required(setup):

    client, one, _ = setup

    response = make_request(
        client,
        one,
        consent_to_share=False,
    )

    assert response.status_code == 422

    staff = client.get(
        "/v1/handoffs",
        headers={
            "Authorization": "Bearer key-one"
        },
    )

    assert staff.json()["handoffs"] == []


# ==========================================
# TEST 3 - PROPERTY RESTRICTION
# ==========================================

def test_invalid_property_rejected(setup):

    client, one, _ = setup

    response = make_request(
        client,
        one,
        property_id="OTHER",
    )

    assert response.status_code == 404


# ==========================================
# TEST 4 - AGENCY ISOLATION
# ==========================================

def test_staff_agency_isolation(setup):

    client, one, two = setup

    response = make_request(
        client,
        one,
    )

    handoff_id = response.json()[
        "handoff_id"
    ]

    other_agency = {
        "Authorization": "Bearer key-two"
    }

    staff = client.get(
        "/v1/handoffs",
        headers=other_agency,
    )

    assert staff.json()["handoffs"] == []

    update = client.patch(
        f"/v1/handoffs/{handoff_id}",
        headers=other_agency,
        json={
            "status": "resolved",
        },
    )

    assert update.status_code == 404

    customer_view = client.get(
        "/v1/handoffs/mine",
        headers=two,
    )

    assert (
        customer_view.json()["handoffs"]
        == []
    )


# ==========================================
# TEST 5 - CUSTOMER TOKEN REQUIRED
# ==========================================

def test_customer_token_required(setup):

    client, one, _ = setup

    response = make_request(
        client,
        {
            "Authorization": "Bearer key-one"
        },
    )

    assert response.status_code == 401
