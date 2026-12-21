
import json

import pytest

from app.models import Property
from app import leads


# -----------------------------------------
# CREATE TEST ENVIRONMENT
# -----------------------------------------

@pytest.fixture
def setup_leads(tmp_path, monkeypatch):

    test_file = tmp_path / "leads.json"

    monkeypatch.setattr(
        leads,
        "DATA_FILE",
        test_file,
    )

    property_obj = Property(
        id="PROP001",
        listing_type="rent",
        area="Canary Wharf",
        postcode="E14 5AB",
        price=2400,
        bedrooms=2,
        bathrooms=2,
        property_type="Apartment",
        furnished=True,
        available_from="2099-01-01",
        description="Test apartment.",
        features=["Gym"],
    )

    details = {
        "name": "John Smith",
        "email": "john@example.com",
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "property_id": "PROP001",
    }

    return [property_obj], details, test_file


# -----------------------------------------
# TEST 1: EMPTY DATABASE
# -----------------------------------------

def test_empty_lead_database(setup_leads):

    _, _, test_file = setup_leads

    assert leads.load_leads() == []

    test_file.write_text("", encoding="utf-8")

    assert leads.load_leads() == []


# -----------------------------------------
# TEST 2: SUCCESSFUL LEAD CREATION
# -----------------------------------------

def test_create_lead(
    setup_leads,
    monkeypatch,
):

    properties, details, test_file = setup_leads

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CONFIRM",
    )

    result = leads.create_lead(
        properties,
        details,
    )

    assert result["status"] == "saved"
    assert result["lead_id"].startswith("LEAD-")

    saved = json.loads(
        test_file.read_text(encoding="utf-8")
    )

    assert len(saved) == 1
    assert saved[0]["name"] == "John Smith"
    assert saved[0]["email"] == "john@example.com"


# -----------------------------------------
# TEST 3: INVALID EMAIL
# -----------------------------------------

def test_invalid_email(setup_leads):

    properties, details, _ = setup_leads

    details["email"] = "not-an-email"

    result = leads.create_lead(
        properties,
        details,
    )

    assert result["status"] == "error"


# -----------------------------------------
# TEST 4: NEGATIVE BUDGET
# -----------------------------------------

def test_negative_budget(setup_leads):

    properties, details, _ = setup_leads

    details["max_price"] = -500

    result = leads.create_lead(
        properties,
        details,
    )

    assert result["status"] == "error"


# -----------------------------------------
# TEST 5: CUSTOMER CANCELS
# -----------------------------------------

def test_cancel_lead(
    setup_leads,
    monkeypatch,
):

    properties, details, test_file = setup_leads

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CANCEL",
    )

    result = leads.create_lead(
        properties,
        details,
    )

    assert result["status"] == "cancelled"
    assert not test_file.exists()


# -----------------------------------------
# TEST 6: SAVED LEAD PERSISTS
# -----------------------------------------

def test_lead_persistence(
    setup_leads,
    monkeypatch,
):

    properties, details, _ = setup_leads

    monkeypatch.setattr(
        "builtins.input",
        lambda _: "CONFIRM",
    )

    leads.create_lead(
        properties,
        details,
    )

    reloaded = leads.load_leads()

    assert len(reloaded) == 1
    assert reloaded[0]["property_id"] == "PROP001"


# -----------------------------------------
# TEST 7: MALFORMED JSON
# -----------------------------------------

def test_invalid_json_file(setup_leads):

    _, _, test_file = setup_leads

    test_file.write_text(
        "this is not valid json",
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        leads.load_leads()
