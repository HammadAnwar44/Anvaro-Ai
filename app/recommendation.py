
import re

from app.models import Property


# ---------------------------------------------
# 1. CONFIGURATION
# ---------------------------------------------

# Maximum price tolerance for alternatives.
# A property cannot exceed the budget by more
# than 20% to qualify as an alternative.

MAX_OVER_BUDGET_PERCENT = 20


# Manually selected neighbouring areas.
# These are examples, not distance calculations.

NEARBY_AREAS = {
    "canary wharf": [
        "isle of dogs",
        "poplar",
        "limehouse",
    ],
    "stratford": [
        "leyton",
        "bow",
        "west ham",
    ],
    "greenwich": [
        "deptford",
        "blackheath",
        "charlton",
    ],
    "hackney": [
        "dalston",
        "homerton",
        "bethnal green",
    ],
    "redbridge": [
        "ilford",
        "gants hill",
        "newbury park",
    ],
}


# ---------------------------------------------
# 2. NORMALISE LOCATION NAMES
# ---------------------------------------------

def normalise_area(area):
    """
    Make area comparisons case-insensitive
    and tolerant of extra spaces and hyphens.
    """

    if not isinstance(area, str):
        return ""

    area = area.casefold().strip()

    area = re.sub(
        r"[-_]+",
        " ",
        area,
    )

    area = re.sub(
        r"\s+",
        " ",
        area,
    )

    return area


# ---------------------------------------------
# 3. COMPARE LOCATIONS
# ---------------------------------------------

def get_location_match(property_area, preferred_area):
    """
    Return exact, nearby, different
    or unspecified location matching.
    """

    if not preferred_area:
        return "unspecified"

    property_area = normalise_area(property_area)
    preferred_area = normalise_area(preferred_area)

    if property_area == preferred_area:
        return "exact"

    nearby = NEARBY_AREAS.get(
        preferred_area,
        [],
    )

    if property_area in nearby:
        return "nearby"

    return "different"


# ---------------------------------------------
# 4. CONVERT PROPERTY TO DICTIONARY
# ---------------------------------------------

def property_to_dict(property_obj):
    """
    Convert Property object into a dictionary.
    """

    return {
        "id": property_obj.id,
        "listing_type": property_obj.listing_type,
        "area": property_obj.area,
        "postcode": property_obj.postcode,
        "price": property_obj.price,
        "bedrooms": property_obj.bedrooms,
        "bathrooms": property_obj.bathrooms,
        "property_type": property_obj.property_type,
        "furnished": property_obj.furnished,
        "available_from": property_obj.available_from,
        "description": property_obj.description,
        "features": property_obj.features,
    }


# ---------------------------------------------
# 5. CALCULATE PROPERTY MATCH SCORE
# ---------------------------------------------

def score_property(property_obj, requirements):
    """
    Score property preference matching.

    Maximum score: 100

    Location:   35 points
    Budget:     30 points
    Bedrooms:   25 points
    Furnishing: 10 points

    This is not tenant eligibility scoring.
    """

    score = 0

    reasons = []
    differences = []

    area = requirements.get("area")
    budget = requirements.get("max_price")
    bedrooms = requirements.get("min_bedrooms")
    furnished = requirements.get("furnished")

    # -----------------------------------------
    # LOCATION MATCHING
    # -----------------------------------------

    location_match = get_location_match(
        property_obj.area,
        area,
    )

    if location_match == "exact":

        score += 35

        reasons.append(
            "Matches preferred location"
        )

    elif location_match == "nearby":

        score += 20

        differences.append(
            f"Nearby alternative area: {property_obj.area}"
        )

    elif location_match == "different":

        differences.append(
            f"Different location: {property_obj.area}"
        )

    else:

        score += 35

    # -----------------------------------------
    # BUDGET MATCHING
    # -----------------------------------------

    if budget is None:

        score += 30

    elif property_obj.price <= budget:

        score += 30

        reasons.append(
            "Within budget"
        )

    else:

        extra = property_obj.price - budget

        percentage = (
            extra / budget * 100
            if budget > 0
            else 100
        )

        score += max(
            0,
            30 - round(percentage * 1.5),
        )

        differences.append(
            f"£{extra:,} over budget "
            f"({percentage:.1f}%)"
        )

    # -----------------------------------------
    # BEDROOM MATCHING
    # -----------------------------------------

    if bedrooms is None:

        score += 25

    elif property_obj.bedrooms >= bedrooms:

        score += 25

        reasons.append(
            "Meets bedroom requirement"
        )

    else:

        differences.append(
            f"Has {property_obj.bedrooms} bedrooms; "
            f"requested at least {bedrooms}"
        )

    # -----------------------------------------
    # FURNISHING MATCHING
    # -----------------------------------------

    if furnished is None:

        score += 10

    elif property_obj.furnished == furnished:

        score += 10

        reasons.append(
            "Matches furnishing preference"
        )

    else:

        differences.append(
            "Does not match furnishing preference"
        )

    return {
        "score": max(
            0,
            min(100, score),
        ),
        "location_match": location_match,
        "reasons": reasons,
        "differences": differences,
    }


# ---------------------------------------------
# 6. CREATE RECOMMENDATION RECORD
# ---------------------------------------------

def make_recommendation(property_obj, requirements):
    """
    Combine property details with the
    calculated matching score.
    """

    scoring = score_property(
        property_obj,
        requirements,
    )

    return {
        **property_to_dict(property_obj),
        "match_score": scoring["score"],
        "location_match": scoring["location_match"],
        "match_reasons": scoring["reasons"],
        "differences": scoring["differences"],
    }


# ---------------------------------------------
# 7. MAIN RECOMMENDATION ENGINE
# ---------------------------------------------

def recommend_properties(properties, requirements):
    """
    Find exact matching properties and
    suitable alternatives.

    Rules:
    - Never mix rental and sale properties.
    - Exact matches take priority.
    - Within-budget alternatives take priority.
    - Maximum 20% above budget for alternatives.
    - Alternatives must have no more than
      two unmet requirements.
    """

    listing_type = requirements.get("listing_type")

    area = requirements.get("area")
    budget = requirements.get("max_price")
    bedrooms = requirements.get("min_bedrooms")
    furnished = requirements.get("furnished")

    # -----------------------------------------
    # VALIDATE LISTING TYPE
    # -----------------------------------------

    if listing_type not in ("rent", "sale"):

        return {
            "status": "need_listing_type",
            "exact_matches": [],
            "alternatives": [],
            "message": (
                "Ask whether the customer "
                "wants to rent or buy."
            ),
        }

    # -----------------------------------------
    # VALIDATE NUMERICAL REQUIREMENTS
    # -----------------------------------------

    for value in (budget, bedrooms):

        if value is not None:

            if type(value) is not int or value < 0:

                return {
                    "status": "invalid_requirements",
                    "exact_matches": [],
                    "alternatives": [],
                    "message": (
                        "Budget or bedroom count is invalid."
                    ),
                }

    exact_matches = []
    alternatives = []

    # -----------------------------------------
    # EVALUATE AVAILABLE PROPERTIES
    # -----------------------------------------

    for property_obj in properties:

        # Never mix rental and sale properties
        if property_obj.listing_type != listing_type:
            continue

        recommendation = make_recommendation(
            property_obj,
            requirements,
        )

        differences = recommendation["differences"]

        # All specified criteria satisfied
        if not differences:

            exact_matches.append(
                recommendation
            )

            continue

        # -------------------------------------
        # CHECK ALTERNATIVE BUDGET TOLERANCE
        # -------------------------------------

        if budget is not None:

            if budget == 0 and property_obj.price > 0:
                continue

            max_allowed = budget * (
                1 + MAX_OVER_BUDGET_PERCENT / 100
            )

            if property_obj.price > max_allowed:
                continue

        # Limit how many criteria differ
        if len(differences) > 2:
            continue

        alternatives.append(
            recommendation
        )

    # -----------------------------------------
    # RANK PROPERTIES
    # -----------------------------------------

    def ranking_key(item):
        """
        First prioritise properties within budget.

        Then use match score, price and ID.
        """

        over_budget = (
            budget is not None
            and item["price"] > budget
        )

        return (
            over_budget,
            -item["match_score"],
            item["price"],
            item["id"],
        )

    exact_matches.sort(
        key=ranking_key
    )

    alternatives.sort(
        key=ranking_key
    )

    # -----------------------------------------
    # RETURN EXACT MATCHES
    # -----------------------------------------

    if exact_matches:

        return {
            "status": "exact_matches_found",
            "exact_matches": exact_matches[:3],
            "alternatives": [],
            "message": (
                "Exact fictional property matches found. "
                "Availability has not been confirmed."
            ),
        }

    # -----------------------------------------
    # RETURN ALTERNATIVES
    # -----------------------------------------

    if alternatives:

        return {
            "status": "alternatives_found",
            "exact_matches": [],
            "alternatives": alternatives[:3],
            "message": (
                "No exact matches found. "
                "Explain which requirements each "
                "alternative does not meet. "
                "Availability is not confirmed."
            ),
        }

    # -----------------------------------------
    # NO PROPERTIES FOUND
    # -----------------------------------------

    return {
        "status": "no_matches",
        "exact_matches": [],
        "alternatives": [],
        "message": (
            "No suitable fictional properties found. "
            "Ask whether the customer would like "
            "to adjust their requirements."
        ),
    }
