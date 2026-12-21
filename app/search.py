from typing import List, Optional

from app.models import Property


def search_properties(
    properties: List[Property],
    listing_type: Optional[str] = None,
    area: Optional[str] = None,
    max_price: Optional[int] = None,
    min_bedrooms: Optional[int] = None,
    furnished: Optional[bool] = None,
) -> List[Property]:
    results = []

    for property_obj in properties:
        if listing_type and property_obj.listing_type.lower() != listing_type.lower():
            continue

        if area and property_obj.area.lower() != area.lower():
            continue

        if max_price is not None and property_obj.price > max_price:
            continue

        if min_bedrooms is not None and property_obj.bedrooms < min_bedrooms:
            continue

        if furnished is not None and property_obj.furnished != furnished:
            continue

        results.append(property_obj)

    return results