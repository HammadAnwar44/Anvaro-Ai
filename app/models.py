from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Property:
    id: str
    listing_type: str
    area: str
    postcode: str
    price: int
    bedrooms: int
    bathrooms: int
    property_type: str
    furnished: bool
    available_from: str
    description: str
    features: List[str]


@dataclass
class CustomerRequirements:
    listing_type: Optional[str] = None
    area: Optional[str] = None
    max_price: Optional[int] = None
    min_bedrooms: Optional[int] = None
    furnished: Optional[bool] = None


@dataclass
class CustomerQualification:
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None

    move_date: Optional[str] = None
    employment_status: Optional[str] = None
    annual_income: Optional[int] = None
    number_of_occupants: Optional[int] = None

    buying_position: Optional[str] = None
    mortgage_agreement: Optional[bool] = None

    ready_to_view: Optional[bool] = None