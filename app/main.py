
import json
from pathlib import Path

from app.models import (
    Property,
    CustomerRequirements,
    CustomerQualification,
)
from app.search import search_properties
from app.qualification import (
    get_missing_qualification_fields,
    is_customer_qualified,
)


# Load fake property data from JSON
def load_properties():
    data_file = (
        Path(__file__).resolve().parent.parent
        / "data"
        / "properties.json"
    )

    with open(data_file, "r", encoding="utf-8") as file:
        raw_properties = json.load(file)

    return [Property(**item) for item in raw_properties]


# Ask for a non-empty answer
def ask_text(question):
    while True:
        answer = input(question).strip()

        if answer:
            return answer

        print("Please enter a value.")


# Ask for a valid non-negative number
def ask_number(question):
    while True:
        answer = input(question).strip()

        try:
            number = int(answer)

            if number >= 0:
                return number

            print("Please enter a number of 0 or more.")

        except ValueError:
            print("Please enter a valid whole number.")


# Ask a yes/no question
def ask_yes_no(question):
    while True:
        answer = input(question).strip().lower()

        if answer in ["yes", "y"]:
            return True

        if answer in ["no", "n"]:
            return False

        print("Please answer yes or no.")


# Ask whether the customer wants to rent or buy
def ask_listing_type():
    while True:
        answer = ask_text(
            "Are you looking to rent or buy? "
        ).lower()

        if answer in ["rent", "rental"]:
            return "rent"

        if answer in ["buy", "sale", "purchase"]:
            return "sale"

        print("Please enter rent or buy.")


# Collect property requirements
def collect_requirements():
    print("\n--- PROPERTY REQUIREMENTS ---")

    listing_type = ask_listing_type()

    area = ask_text(
        "Which area are you interested in? "
    )

    max_price = ask_number(
        "Maximum budget (£)? "
    )

    min_bedrooms = ask_number(
        "Minimum number of bedrooms? "
    )

    # Furnished preference is mainly for rentals
    furnished = None

    if listing_type == "rent":
        furnished = ask_yes_no(
            "Do you want a furnished property? (yes/no): "
        )

    return CustomerRequirements(
        listing_type=listing_type,
        area=area,
        max_price=max_price,
        min_bedrooms=min_bedrooms,
        furnished=furnished,
    )


# Collect buyer or tenant qualification information
def collect_qualification(requirements):
    print("\n--- CUSTOMER QUALIFICATION ---")

    name = ask_text("Your full name: ")

    email = ask_text("Your email address: ")

    move_date = ask_text(
        "Expected move date (YYYY-MM-DD): "
    )

    qualification = CustomerQualification(
        name=name,
        email=email,
        move_date=move_date,
    )

    if requirements.listing_type == "rent":

        qualification.employment_status = ask_text(
            "Employment status: "
        )

        qualification.annual_income = ask_number(
            "Annual income (£): "
        )

        qualification.number_of_occupants = ask_number(
            "Number of occupants: "
        )

    elif requirements.listing_type == "sale":

        qualification.buying_position = ask_text(
            "Buying position (e.g. first-time buyer): "
        )

        qualification.mortgage_agreement = ask_yes_no(
            "Do you have a mortgage agreement in principle? "
            "(yes/no): "
        )

    qualification.ready_to_view = ask_yes_no(
        "Are you ready to arrange a viewing? (yes/no): "
    )

    return qualification


# Display matching properties
def display_properties(matches):
    print("\n--- MATCHING PROPERTIES ---")

    if not matches:
        print("No matching properties found.")
        return

    print(f"Found {len(matches)} matching properties:\n")

    for property_obj in matches:
        price_label = (
            "pcm"
            if property_obj.listing_type == "rent"
            else ""
        )

        print(
            f"{property_obj.id} | "
            f"{property_obj.area} | "
            f"£{property_obj.price:,} {price_label} | "
            f"{property_obj.bedrooms} bedrooms"
        )

        print(f"  {property_obj.description}")
        print()


# Main application
def main():
    print("=" * 45)
    print("WELCOME TO AI ESTATE AGENT")
    print("=" * 45)

    properties = load_properties()

    print(f"\nLoaded {len(properties)} properties.")

    # Step 1: Ask customer what they want
    requirements = collect_requirements()

    # Step 2: Search fake property data
    matches = search_properties(
        properties=properties,
        listing_type=requirements.listing_type,
        area=requirements.area,
        max_price=requirements.max_price,
        min_bedrooms=requirements.min_bedrooms,
        furnished=requirements.furnished,
    )

    # Step 3: Show recommendations
    display_properties(matches)

    # Step 4: Collect qualification details
    qualification = collect_qualification(requirements)

    # Step 5: Check whether information is complete
    missing_fields = get_missing_qualification_fields(
        requirements,
        qualification,
    )

    qualified = is_customer_qualified(
        requirements,
        qualification,
    )

    print("\n--- CUSTOMER SUMMARY ---")
    print(f"Name: {qualification.name}")
    print(f"Email: {qualification.email}")
    print(f"Interested area: {requirements.area}")
    print(f"Maximum budget: £{requirements.max_price:,}")
    print(f"Matching properties: {len(matches)}")

    print("\n--- QUALIFICATION RESULT ---")

    if qualified:
        print("Customer qualification information is complete.")

        if qualification.ready_to_view:
            print("Customer is interested in arranging a viewing.")
        else:
            print("Customer is not ready to arrange a viewing yet.")

    else:
        print("Customer qualification is incomplete.")

        for field in missing_fields:
            print(f"- Missing: {field}")

    print("\nThank you for using AI Estate Agent!")
    print("Goodbye!")


if __name__ == "__main__":
    main()
