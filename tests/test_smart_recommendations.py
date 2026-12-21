
import pytest

from app.models import Property
from app.recommendation import (
    normalise_area,
    get_location_match,
    score_property,
    recommend_properties,
)


# ---------------------------------------------
# 1. CREATE FICTIONAL TEST PROPERTIES
# ---------------------------------------------

@pytest.fixture
def properties():
    return [
        Property(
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
            description="Modern furnished apartment.",
            features=["Gym", "Balcony"],
        ),
        Property(
            id="PROP002",
            listing_type="rent",
            area="Stratford",
            postcode="E15 2XY",
            price=1900,
            bedrooms=2,
            bathrooms=1,
            property_type="Flat",
            furnished=True,
            available_from="2099-01-01",
            description="Bright modern flat.",
            features=["Near station"],
        ),
        Property(
            id="PROP003",
            listing_type="rent",
            area="Poplar",
            postcode="E14 0AB",
            price=2100,
            bedrooms=2,
            bathrooms=1,
            property_type="Apartment",
            furnished=True,
            available_from="2099-01-01",
            description="Apartment in Poplar.",
            features=["Balcony"],
        ),
        Property(
            id="PROP004",
            listing_type="sale",
            area="Hackney",
            postcode="E8 3RL",
            price=750000,
            bedrooms=3,
            bathrooms=2,
            property_type="Terraced House",
            furnished=False,
            available_from="2099-01-01",
            description="Family home.",
            features=["Garden"],
        ),
    ]


# ---------------------------------------------
# 2. HELPER FOR CUSTOMER REQUIREMENTS
# ---------------------------------------------

def requirements(**changes):
    result = {
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "furnished": True,
    }

    result.update(changes)
    return result


# ---------------------------------------------
# TEST 1: NORMALISE LOCATION
# ---------------------------------------------

def test_location_normalisation():
    assert normalise_area(
        " CANARY-WHARF "
    ) == "canary wharf"


# ---------------------------------------------
# TEST 2: NEARBY LOCATION RECOGNITION
# ---------------------------------------------

def test_nearby_location():
    assert get_location_match(
        "Poplar",
        "Canary Wharf",
    ) == "nearby"


# ---------------------------------------------
# TEST 3: EXACT PROPERTY MATCH
# ---------------------------------------------

def test_exact_property_match(properties):
    result = recommend_properties(
        properties,
        requirements(),
    )

    assert result["status"] == "exact_matches_found"
    assert result["exact_matches"][0]["id"] == "PROP001"
    assert result["exact_matches"][0]["match_score"] == 100


# ---------------------------------------------
# TEST 4: ALTERNATIVE RANKING
# ---------------------------------------------

def test_alternative_ranking(properties):
    result = recommend_properties(
        properties,
        requirements(max_price=2200),
    )

    assert result["status"] == "alternatives_found"
    assert result["exact_matches"] == []

    ids = [
        item["id"]
        for item in result["alternatives"]
    ]

    # Poplar is nearby and within budget.
    assert ids[0] == "PROP003"

    # Canary Wharf is above the budget.
    assert "PROP001" in ids


# ---------------------------------------------
# TEST 5: OVER-BUDGET PROPERTY EXCLUDED
# ---------------------------------------------

def test_over_budget_limit(properties):
    result = recommend_properties(
        properties,
        requirements(max_price=1000),
    )

    assert result["status"] == "no_matches"
    assert result["alternatives"] == []


# ---------------------------------------------
# TEST 6: NEVER MIX RENT AND SALE
# ---------------------------------------------

def test_never_mix_listing_types(properties):
    result = recommend_properties(
        properties,
        requirements(
            listing_type="sale",
            area="Hackney",
            max_price=800000,
            min_bedrooms=3,
            furnished=False,
        ),
    )

    assert result["status"] == "exact_matches_found"

    assert all(
        item["listing_type"] == "sale"
        for item in result["exact_matches"]
    )


# ---------------------------------------------
# TEST 7: EXPLAIN BUDGET DIFFERENCE
# ---------------------------------------------

def test_budget_difference_explained(properties):
    scoring = score_property(
        properties[0],
        requirements(max_price=2200),
    )

    assert any(
        "£200 over budget" in difference
        for difference in scoring["differences"]
    )


# ---------------------------------------------
# TEST 8: MISSING LISTING TYPE
# ---------------------------------------------

def test_missing_listing_type(properties):
    result = recommend_properties(
        properties,
        requirements(listing_type=None),
    )

    assert result["status"] == "need_listing_type"


# ---------------------------------------------
# TEST 9: INVALID BUDGET
# ---------------------------------------------

def test_invalid_budget(properties):
    result = recommend_properties(
        properties,
        requirements(max_price=-500),
    )

    assert result["status"] == "invalid_requirements"
