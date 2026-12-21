"""Offline route contracts using test-only staff identities and an isolated DB."""

import sqlite3
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.agency_staff_properties_api import (
    StaffPropertyAccess,
    create_staff_properties_router,
)


BASE = "/v1/agency/staff/manage/properties"


class StaffPropertiesApiTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "properties.sqlite"
        self.db_opens = 0
        self.access = StaffPropertyAccess("A", can_change_price=True)
        self.write_ok = True

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """CREATE TABLE agency_properties (
                     agency_id TEXT, property_id TEXT, listing_type TEXT,
                     area TEXT, postcode TEXT, price INTEGER, bedrooms INTEGER,
                     bathrooms INTEGER, property_type TEXT, furnished INTEGER,
                     available_from TEXT, description TEXT, features TEXT,
                     imported_at TEXT, UNIQUE(agency_id, property_id)
                   )"""
            )
            db.executemany(
                "INSERT INTO agency_properties (agency_id, property_id, price) VALUES (?, ?, ?)",
                [("A", "P2", 1700), ("B", "P1", 1500), ("A", "P1", 1500), ("B", "P3", 1500)],
            )

        def staff_access():
            if self.access is None:
                raise HTTPException(401, "Sign in")
            return self.access

        def check_write():
            return self.write_ok

        def connect():
            self.db_opens += 1
            return sqlite3.connect(self.path)

        api = FastAPI()
        api.include_router(create_staff_properties_router(
            staff_access=staff_access, browser_write=check_write, get_connection=connect
        ))
        self.client = TestClient(api)
        self.addCleanup(self.client.close)

    def patch(self, listing="P1", **changes):
        data = {"expected_price": 1500, "new_price": 1600, **changes}
        return self.client.patch(f"{BASE}/{listing}/price", json=data)

    def price(self, agency="A", listing="P1"):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT price FROM agency_properties WHERE agency_id=? AND property_id=?",
                (agency, listing),
            ).fetchone()[0]

    def test_signed_out_is_rejected_before_database_use(self):
        self.access = None
        self.assertEqual(self.client.get(BASE).status_code, 401)
        self.assertEqual(self.patch().status_code, 401)
        self.assertEqual(self.db_opens, 0)

    def test_identity_requires_a_valid_agency(self):
        for access in (StaffPropertyAccess(" "), {"agency_id": "A"}, "A"):
            with self.subTest(access=access):
                self.access = access
                self.assertEqual(self.client.get(BASE).status_code, 401)
                self.assertEqual(self.patch().status_code, 401)
        self.assertEqual(self.db_opens, 0)

    def test_read_only_staff_see_own_listings_and_cannot_change_prices(self):
        self.access = StaffPropertyAccess("A")
        result = self.client.get(BASE)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["cache-control"], "no-store")
        items = result.json()["properties"]
        self.assertEqual([item["property_id"] for item in items], ["P1", "P2"])
        self.assertEqual(self.patch().status_code, 403)
        self.assertEqual(self.price(), 1500)

    def test_browser_check_must_explicitly_succeed(self):
        for decision in (False, None, "yes"):
            self.write_ok = decision
            self.assertEqual(self.patch().status_code, 403)
        self.assertEqual(self.db_opens, 0)

    def test_request_cannot_choose_its_agency_or_permissions(self):
        self.assertEqual(self.client.get(BASE + "?agency_id=B").status_code, 422)
        self.assertEqual(self.patch(agency_id="B").status_code, 422)
        self.assertEqual(self.patch(can_change_price=True).status_code, 422)
        response = self.client.patch(
            BASE + "/P1/price?agency_id=B", json={"expected_price": 1500, "new_price": 20}
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.db_opens, 0)

    def test_page_and_bounds(self):
        result = self.client.get(BASE + "?limit=1&offset=1")
        self.assertEqual(result.json()["properties"][0]["property_id"], "P2")
        self.assertEqual(result.json()["count"], 1)
        for q in ("limit=0", "limit=101", "offset=-1"):
            self.assertEqual(self.client.get(BASE + "?" + q).status_code, 422)

    def test_price_is_committed_only_in_current_agency(self):
        result = self.patch()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"property_id": "P1", "price": 1600})
        self.assertEqual(self.price("A"), 1600)
        self.assertEqual(self.price("B"), 1500)
        self.assertEqual(self.price("A", "P2"), 1700)

    def test_stale_price_cannot_overwrite_new_price(self):
        self.assertEqual(self.patch().status_code, 200)
        self.assertEqual(self.patch(new_price=2000).status_code, 409)
        self.assertEqual(self.price(), 1600)

    def test_foreign_and_missing_listings_look_the_same(self):
        foreign = self.patch("P3")
        missing = self.patch("missing")
        self.assertEqual(foreign.status_code, 409)
        self.assertEqual(missing.status_code, 409)
        self.assertEqual(foreign.json(), missing.json())
        self.assertEqual(self.price("B", "P3"), 1500)

    def test_invalid_prices_do_not_write(self):
        for bad in (0, -1, True, "1500", 1500.5, 2**63, None):
            with self.subTest(bad=bad):
                self.assertEqual(self.patch(new_price=bad).status_code, 422)
        self.assertEqual(self.patch(expected_price="1500").status_code, 422)
        self.assertEqual(self.client.patch(BASE + "/P1/price", json={"new_price": 2000}).status_code, 422)
        self.assertEqual(self.db_opens, 0)


if __name__ == "__main__":
    unittest.main()
