
from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class CustomerMemory:
    """
    Store non-sensitive customer preferences
    during a single terminal session.
    """

    listing_type: Optional[str] = None
    area: Optional[str] = None
    max_price: Optional[int] = None
    min_bedrooms: Optional[int] = None
    furnished: Optional[bool] = None
    interested_property_id: Optional[str] = None

    def update(self, changes):
        """
        Update supplied preferences only.

        None means 'no new information'.
        Existing preferences are preserved.
        """

        allowed = {
            "listing_type",
            "area",
            "max_price",
            "min_bedrooms",
            "furnished",
            "interested_property_id",
        }

        updated = []

        for key, value in changes.items():
            if key not in allowed or value is None:
                continue

            if key == "listing_type":
                if value not in ("rent", "sale"):
                    continue

            elif key in ("max_price", "min_bedrooms"):
                if type(value) is not int or value < 0:
                    continue

            elif key == "furnished":
                if type(value) is not bool:
                    continue

            elif key in ("area", "interested_property_id"):
                if not isinstance(value, str):
                    continue

                value = value.strip()

                if not value:
                    continue

                if key == "interested_property_id":
                    value = value.upper()

            if getattr(self, key) != value:
                setattr(self, key, value)
                updated.append(key)

        return updated

    def clear(self):
        """Forget the preferences for this session."""

        fresh = CustomerMemory()

        for key, value in asdict(fresh).items():
            setattr(self, key, value)

    def to_dict(self):
        """Convert memory into a normal dictionary."""

        return asdict(self)

    def summary(self):
        """Return a readable summary."""

        listing = {
            "rent": "Renting",
            "sale": "Buying",
        }.get(self.listing_type, "Not specified")

        furnished = {
            True: "Furnished",
            False: "Unfurnished",
            None: "Not specified",
        }[self.furnished]

        return (
            "\n--- CUSTOMER MEMORY ---\n"
            f"Looking to: {listing}\n"
            f"Area: {self.area or 'Not specified'}\n"
            f"Maximum budget: "
            f"{self.max_price if self.max_price is not None else 'Not specified'}\n"
            f"Minimum bedrooms: "
            f"{self.min_bedrooms if self.min_bedrooms is not None else 'Not specified'}\n"
            f"Furnishing: {furnished}\n"
            f"Interested property: "
            f"{self.interested_property_id or 'Not specified'}"
        )
