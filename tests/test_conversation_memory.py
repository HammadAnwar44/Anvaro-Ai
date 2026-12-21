
from app.conversation_memory import CustomerMemory


def test_memory_starts_empty():
    memory = CustomerMemory()

    assert memory.area is None
    assert memory.max_price is None
    assert memory.listing_type is None


def test_remember_customer_preferences():
    memory = CustomerMemory()

    updated = memory.update({
        "listing_type": "rent",
        "area": "Canary Wharf",
        "max_price": 2500,
        "min_bedrooms": 2,
        "furnished": True,
    })

    assert memory.listing_type == "rent"
    assert memory.area == "Canary Wharf"
    assert memory.max_price == 2500
    assert memory.min_bedrooms == 2
    assert memory.furnished is True
    assert "max_price" in updated


def test_budget_update_keeps_other_preferences():
    memory = CustomerMemory()

    memory.update({
        "area": "Canary Wharf",
        "max_price": 2500,
    })

    memory.update({
        "max_price": 2700,
        "area": None,
    })

    assert memory.max_price == 2700
    assert memory.area == "Canary Wharf"


def test_property_id_normalisation():
    memory = CustomerMemory()

    memory.update({
        "interested_property_id": "prop001",
    })

    assert memory.interested_property_id == "PROP001"


def test_invalid_values_are_ignored():
    memory = CustomerMemory()

    memory.update({
        "listing_type": "holiday",
        "max_price": -100,
        "min_bedrooms": -1,
        "furnished": "yes",
    })

    assert memory.listing_type is None
    assert memory.max_price is None
    assert memory.min_bedrooms is None
    assert memory.furnished is None


def test_reset_memory():
    memory = CustomerMemory()

    memory.update({
        "listing_type": "rent",
        "area": "Stratford",
        "max_price": 2000,
    })

    memory.clear()

    assert memory.listing_type is None
    assert memory.area is None
    assert memory.max_price is None


def test_memory_summary():
    memory = CustomerMemory()

    memory.update({
        "area": "Canary Wharf",
        "max_price": 2500,
    })

    summary = memory.summary()

    assert "Canary Wharf" in summary
    assert "2500" in summary
