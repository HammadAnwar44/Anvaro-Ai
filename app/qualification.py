from app.models import CustomerQualification, CustomerRequirements


def get_missing_qualification_fields(
    requirements: CustomerRequirements,
    qualification: CustomerQualification,
):
    missing = []

    if not qualification.name:
        missing.append("name")

    if not qualification.email and not qualification.phone:
        missing.append("email or phone number")

    if not qualification.move_date:
        missing.append("move date")

    if requirements.listing_type == "rent":

        if not qualification.employment_status:
            missing.append("employment status")

        if qualification.annual_income is None:
            missing.append("annual income")

        if qualification.number_of_occupants is None:
            missing.append("number of occupants")

    elif requirements.listing_type == "sale":

        if not qualification.buying_position:
            missing.append("buying position")

        if qualification.mortgage_agreement is None:
            missing.append("mortgage agreement status")

    if qualification.ready_to_view is None:
        missing.append("ready to view")

    return missing


def is_customer_qualified(
    requirements: CustomerRequirements,
    qualification: CustomerQualification,
):
    missing = get_missing_qualification_fields(
        requirements,
        qualification,
    )

    return len(missing) == 0