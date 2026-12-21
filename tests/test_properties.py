
import pytest

from app.models import Property
from app.search import search_properties
from app.recommendation import recommend_properties
from app.property_details import get_property_details


# -----------------------------------------
# CREATE TEST PROPERTIES
# -----------------------------------------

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
            description="Modern apartment.",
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
            description="Bright flat.",
            features=["Near station"],
        ),
        Property(
            id="PROP003",
            listing_type="sale",
            area="Hackney",
            postcode="E8 3RL",
            price=750000,
            bedrooms=3,
            bathrooms=2,
            property_type="Terraced House",
            furnished=False,
            available_from="2099-01-01",
            description="Family house.",
            features=["Garden"],
        ),
    ]


# -----------------------------------------
# TEST 1: PROPERTY SEARCH
# -----------------------------------------

def test_property_search(properties):

    results = search_properties(
        properties=properties,
        listing_type="rent",
        area="Canary Wharf",
        max_price=2500,
        min_bedrooms=2,
        furnished=True,
    )

    assert len(results) == 1
    assert results[0].id == "PROP001"


# -----------------------------------------
# TEST 2: NO MATCH
# -----------------------------------------

def test_no_matching_properties(properties):

    results = search_properties(
        properties=properties,
        listing_type="rent",
        area="Redbridge",
        max_price=600,
    )

    assert results == []


# -----------------------------------------
# TEST 3: EXACT RECOMMENDATION
# -----------------------------------------

def test_exact_recommendation(properties):

    requirements = {
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "furnished": True,
    }

    result = recommend_properties(
        properties,
        requirements,
    )

    assert result["status"] == "exact_matches_found"
    assert len(result["exact_matches"]) == 1
    assert result["exact_matches"][0]["id"] == "PROP001"


# -----------------------------------------
# TEST 4: ALTERNATIVE RECOMMENDATIONS
# -----------------------------------------

def test_alternative_recommendations(properties):

    requirements = {
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2200,
        "min_bedrooms": 2,
        "furnished": True,
    }

    result = recommend_properties(
        properties,
        requirements,
    )

    assert result["status"] == "alternatives_found"
    assert len(result["exact_matches"]) == 0

    alternative_ids = [
        item["id"]
        for item in result["alternatives"]
    ]

    assert "PROP001" in alternative_ids
    assert "PROP002" in alternative_ids

    # Sale properties must not be suggested
    assert "PROP003" not in alternative_ids


# -----------------------------------------
# TEST 5: PROPERTY DETAILS
# -----------------------------------------

def test_property_details(properties):

    result = get_property_details(
        properties,
        "PROP001",
    )

    assert result["found"] is True
    assert result["property"]["price"] == 2400
    assert "Gym" in result["property"]["features"]


# -----------------------------------------
# TEST 6: UNKNOWN PROPERTY
# -----------------------------------------

def test_unknown_property(properties):

    result = get_property_details(
        properties,
        "PROP999",
    )

    assert result["found"] is False
