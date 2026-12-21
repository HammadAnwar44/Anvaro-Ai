"""Offline checks. Every test uses a fresh in-memory database."""

import sqlite3
import unittest

from app.agency_property_store import change_price, list_listings


class AgencyPropertyStoreTests(unittest.TestCase):
    def setUp(self):
        self.uri = f"file:anvaro_test_{id(self)}?mode=memory&cache=shared"
        self.db = sqlite3.connect(self.uri, uri=True)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            """
            CREATE TABLE agency_properties (
                agency_id TEXT NOT NULL, property_id TEXT NOT NULL,
                listing_type TEXT, area TEXT, postcode TEXT, price INTEGER,
                bedrooms INTEGER, bathrooms INTEGER, property_type TEXT,
                furnished INTEGER, available_from TEXT, description TEXT,
                features TEXT, imported_at TEXT,
                UNIQUE (agency_id, property_id)
            )
            """
        )
        self.db.executemany(
            """INSERT INTO agency_properties
               (agency_id, property_id, price, description, imported_at)
               VALUES (?, ?, ?, 'Keep this description', '2026-12-01')""",
            [("A", "P2", 1900), ("B", "P1", 1500), ("A", "P1", 1500),
             ("B", "P3", 1500)],
        )
        self.db.commit()

    def edit(self, **changes):
        args = dict(agency_id="A", property_id="P1", expected_price=1500, new_price=1600)
        return change_price(self.db, **{**args, **changes})

    def prices(self, agency="A"):
        return {r["property_id"]: r["price"] for r in list_listings(self.db, agency_id=agency)}

    def test_only_own_listings_in_stable_order(self):
        page = list_listings(self.db, agency_id="A", limit=1, offset=1)
        self.assertEqual([r["property_id"] for r in page], ["P2"])
        self.assertEqual(self.prices(), {"P1": 1500, "P2": 1900})
        self.assertEqual(self.prices("unknown"), {})

    def test_shared_id_edit_changes_only_one_price(self):
        with self.db:
            self.assertTrue(self.edit())
        self.assertEqual(self.prices(), {"P1": 1600, "P2": 1900})
        self.assertEqual(self.prices("B"), {"P1": 1500, "P3": 1500})
        row = self.db.execute(
            "SELECT description, imported_at FROM agency_properties WHERE agency_id='A' AND property_id='P1'"
        ).fetchone()
        self.assertEqual(tuple(row), ("Keep this description", "2026-12-01"))

    def test_missing_and_other_agency_look_the_same(self):
        self.assertFalse(self.edit(property_id="P3"))
        self.assertFalse(self.edit(property_id="missing"))
        self.assertEqual(self.prices("B")["P3"], 1500)

    def test_stale_edit_cannot_replace_a_new_price(self):
        second = sqlite3.connect(self.uri, uri=True)
        self.addCleanup(second.close)
        seen = list_listings(second, agency_id="A")[0]["price"]
        with self.db:
            self.assertTrue(self.edit())
        with second:
            self.assertFalse(change_price(
                second, agency_id="A", property_id="P1",
                expected_price=seen, new_price=1700,
            ))
        self.assertEqual(self.prices()["P1"], 1600)

    def test_caller_can_roll_back(self):
        self.assertTrue(self.edit())
        self.db.rollback()
        self.assertEqual(self.prices()["P1"], 1500)

    def test_invalid_prices_do_not_write(self):
        for bad in (0, -1, True, 15.5, "1500", None, 2**63):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.edit(new_price=bad)
        with self.assertRaises(ValueError):
            self.edit(expected_price=True)
        self.assertEqual(self.prices()["P1"], 1500)

    def test_blank_ids_rejected(self):
        for field in ("agency_id", "property_id"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.edit(**{field: " "})

    def test_pagination_bounds(self):
        for args in ({"limit": 0}, {"limit": 101}, {"offset": -1}, {"limit": True}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                list_listings(self.db, agency_id="A", **args)

    def test_same_price_is_accepted(self):
        self.assertTrue(self.edit(new_price=1500))
        self.assertEqual(self.prices()["P1"], 1500)

    def test_price_can_be_edited_again_after_refresh(self):
        with self.db:
            self.assertTrue(self.edit())
        latest = self.prices()["P1"]
        with self.db:
            self.assertTrue(self.edit(expected_price=latest, new_price=1700))
        self.assertEqual(self.prices()["P1"], 1700)


if __name__ == "__main__":
    unittest.main()
