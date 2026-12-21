
def get_property_details(properties, property_id):
    """
    Find a property by ID and return its details.

    Property data comes from our local JSON file,
    not from the AI model.
    """

    if not isinstance(property_id, str):
        return {
            "found": False,
            "message": "Invalid property ID.",
        }

    property_id = property_id.strip().upper()

    for property_obj in properties:

        if property_obj.id.upper() == property_id:

            return {
                "found": True,
                "property": {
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
                },
                "note": (
                    "This is a fictional listing. "
                    "Only listed features are confirmed "
                    "in the test database. "
                    "Missing information is unknown. "
                    "The available_from date does not "
                    "confirm current availability."
                ),
            }

    return {
        "found": False,
        "message": (
            f"Property {property_id} was not found "
            "in the fictional database."
        ),
    }
