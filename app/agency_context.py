
from app.agency_auth import (
    authenticate_agency,
    list_authenticated_properties,
)
from app.models import Property
from app.recommendation import recommend_properties
from app.property_details import get_property_details


# ---------------------------------------------
# STEP 23 - AUTHENTICATED AGENCY CONTEXT
# ---------------------------------------------


class AgencyAccessError(Exception):
    """Raised when agency authentication fails."""
    pass


class AgencyContext:
    """
    An agency-scoped property service.

    The agency identity is obtained from the
    verified secret key, never from customer input.

    Every property operation revalidates the key,
    including checking whether it was revoked.
    """

    def __init__(self, api_key):

        agency_id = authenticate_agency(api_key)

        if agency_id is None:
            raise AgencyAccessError(
                "Invalid or revoked agency access key."
            )

        self._api_key = api_key
        self._agency_id = agency_id

    @property
    def agency_id(self):
        return self._agency_id

    # -----------------------------------------
    # 1. LOAD ONLY AUTHORIZED LISTINGS
    # -----------------------------------------

    def load_properties(self):

        result = list_authenticated_properties(
            self._api_key
        )

        if result["status"] != "success":
            raise AgencyAccessError(
                "Agency access denied or key revoked."
            )

        # Defence in depth: verify the returned
        # agency still matches the session identity.
        if result["agency_id"] != self._agency_id:
            raise AgencyAccessError(
                "Agency identity mismatch."
            )

        properties = []

        for item in result["properties"]:

            # Reuse the Property model already
            # used by our recommendation engine.
            property_obj = Property(
                id=item["property_id"],
                listing_type=item["listing_type"],
                area=item["area"],
                postcode=item["postcode"],
                price=item["price"],
                bedrooms=item["bedrooms"],
                bathrooms=item["bathrooms"],
                property_type=item["property_type"],
                furnished=item["furnished"],
                available_from=item["available_from"],
                description=item["description"],
                features=item["features"],
            )

            properties.append(property_obj)

        return properties

    # -----------------------------------------
    # 2. AGENCY-SCOPED RECOMMENDATIONS
    # -----------------------------------------

    def search_properties(self, requirements):

        properties = self.load_properties()

        result = recommend_properties(
            properties,
            requirements,
        )

        return {
            **result,
            "agency_id": self._agency_id,
            "note": (
                "Results are limited to the "
                "authenticated agency's fictional "
                "property inventory."
            ),
        }

    # -----------------------------------------
    # 3. AGENCY-SCOPED PROPERTY DETAILS
    # -----------------------------------------

    def property_details(self, property_id):

        if not isinstance(property_id, str):
            return {
                "found": False,
                "message": "Invalid property reference.",
            }

        properties = self.load_properties()

        result = get_property_details(
            properties,
            property_id,
        )

        if not result["found"]:
            return {
                "found": False,
                "message": (
                    "Property is not available in "
                    "this agency's accessible inventory."
                ),
            }

        return {
            **result,
            "agency_id": self._agency_id,
        }

    # -----------------------------------------
    # 4. SESSION INFORMATION
    # -----------------------------------------

    def session_info(self):

        properties = self.load_properties()

        return {
            "agency_id": self._agency_id,
            "property_count": len(properties),
            "status": "authenticated",
        }
