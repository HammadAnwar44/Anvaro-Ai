"""Integration checks for Anvaro staff properties with temporary SQLite data.

Use the offline test container. Importing the main app runs its normal startup
initialisers. All staff session and property requests below use a test database.
"""

import os
import secrets
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import agency_staff_auth_api as auth
from app import api


STAFF = "/v1/agency/staff"
PROPERTIES = STAFF + "/manage/properties"
PRICE = PROPERTIES + "/P1/price"
ORIGIN = "http://localhost:4200"
PORTAL = {"Origin": ORIGIN, "X-Anvaro-Client": "agency-portal"}
CHANGE = {"expected_price": 1500, "new_price": 1625}


class StaffPropertySessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = secrets.token_urlsafe(24)
        cls.salt = secrets.token_bytes(16)
        cls.digest = auth.password_hash(cls.password, cls.salt)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "staff.sqlite"
        for guard in (
            patch.dict(os.environ, {"WEB_COOKIE_SECURE": "0", "ANVARO_ALLOWED_ORIGINS": ""}),
            patch.object(auth, "get_connection", self.connect),
            patch.object(api.property_database, "get_connection", self.connect),
        ):
            guard.start()
            self.addCleanup(guard.stop)

        auth.initialise_staff_tables()
        with closing(self.connect()) as db, db:
            db.executemany(
                """INSERT INTO agency_staff_users
                   (staff_id, agency_id, email, password_salt, password_hash, role, created_at)
                   VALUES (?, 'A', ?, ?, ?, ?, ?)""",
                [(role, role + "@example.test", self.salt, self.digest, role, auth.now())
                 for role in ("owner", "staff")],
            )
            db.execute(
                """CREATE TABLE agency_properties (
                    agency_id TEXT NOT NULL, property_id TEXT NOT NULL,
                    listing_type TEXT, area TEXT, postcode TEXT, price INTEGER,
                    bedrooms INTEGER, bathrooms INTEGER, property_type TEXT,
                    furnished INTEGER, available_from TEXT, description TEXT,
                    features TEXT, imported_at TEXT,
                    UNIQUE (agency_id, property_id)
                )"""
            )
            db.executemany(
                "INSERT INTO agency_properties(agency_id, property_id, price) VALUES (?, ?, ?)",
                [("A", "P1", 1500), ("B", "P1", 1500), ("B", "P2", 1500)],
            )

        self.client = TestClient(api.app, base_url="http://localhost:8000")
        self.addCleanup(self.client.close)

    def login(self, role="owner"):
        r = self.client.post(
            STAFF + "/login",
            headers=PORTAL,
            json={"agency_id": "A", "email": role + "@example.test", "password": self.password},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["role"], role)
        self.assertIn(auth.COOKIE_NAME, self.client.cookies)

    def prices(self):
        with closing(self.connect()) as db:
            return [r[0] for r in db.execute(
                "SELECT price FROM agency_properties ORDER BY agency_id, property_id"
            )]

    def test_registration_and_existing_routes(self):
        paths = api.app.openapi()["paths"]
        self.assertIn("get", paths[PROPERTIES])
        self.assertIn("patch", paths[PROPERTIES + "/{property_id}/price"])
        self.assertIn("patch", paths[STAFF + "/manage/crm/leads/{lead_id}"])
        self.assertIn("get", paths["/v1/properties"])
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_signed_out_session_is_rejected(self):
        self.assertEqual(self.client.get(PROPERTIES).status_code, 401)
        self.assertEqual(self.client.patch(PRICE, headers=PORTAL, json=CHANGE).status_code, 401)

    def test_staff_session_can_read_own_listings_only(self):
        self.login("staff")
        r = self.client.get(PROPERTIES, headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([p["property_id"] for p in r.json()["properties"]], ["P1"])
        self.assertEqual(self.client.patch(PRICE, headers=PORTAL, json=CHANGE).status_code, 403)
        self.assertEqual(self.prices(), [1500, 1500, 1500])

    def test_owner_session_can_edit_only_its_own_price(self):
        self.login()
        r = self.client.patch(PRICE, headers=PORTAL, json=CHANGE)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"property_id": "P1", "price": 1625})
        self.assertEqual(self.client.get(PROPERTIES).json()["properties"][0]["price"], 1625)
        self.assertEqual(self.client.patch(PRICE, headers=PORTAL, json=CHANGE).status_code, 409)
        self.assertEqual(self.prices(), [1625, 1500, 1500])

    def test_cannot_select_another_agency(self):
        self.login()
        self.assertEqual(self.client.get(PROPERTIES + "?agency_id=B").status_code, 422)
        r = self.client.patch(PRICE, headers=PORTAL, json={**CHANGE, "agency_id": "B"})
        self.assertEqual(r.status_code, 422)
        foreign = self.client.patch(PROPERTIES + "/P2/price", headers=PORTAL, json=CHANGE)
        self.assertEqual(foreign.status_code, 409)
        self.assertEqual(self.prices(), [1500, 1500, 1500])

    def test_portal_request_checks_are_enforced(self):
        self.login()
        for headers in ({"Origin": ORIGIN}, {**PORTAL, "Origin": "https://other.invalid"}):
            r = self.client.patch(PRICE, headers=headers, json=CHANGE)
            self.assertEqual(r.status_code, 403)
        self.assertEqual(self.prices(), [1500, 1500, 1500])

    def test_role_and_active_flag_are_rechecked(self):
        self.login()
        with closing(self.connect()) as db, db:
            db.execute("UPDATE agency_staff_users SET role='staff' WHERE staff_id='owner'")
        self.assertEqual(self.client.patch(PRICE, headers=PORTAL, json=CHANGE).status_code, 403)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE agency_staff_users SET active=0 WHERE staff_id='owner'")
        self.assertEqual(self.client.get(PROPERTIES).status_code, 401)
        self.assertEqual(self.prices(), [1500, 1500, 1500])

    def test_expired_session_cannot_edit(self):
        self.login()
        with closing(self.connect()) as db, db:
            db.execute("UPDATE agency_staff_sessions SET expires_at=0")
        self.assertEqual(self.client.patch(PRICE, headers=PORTAL, json=CHANGE).status_code, 401)
        self.assertEqual(self.prices(), [1500, 1500, 1500])

    def test_logout_ends_access(self):
        self.login()
        self.assertEqual(self.client.post(STAFF + "/logout", headers=PORTAL).status_code, 200)
        self.assertEqual(self.client.get(PROPERTIES).status_code, 401)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM agency_staff_sessions").fetchone()[0], 0)

    def test_portal_preflight_and_customer_cors_are_separate(self):
        headers = {
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Content-Type, X-Anvaro-Client",
        }
        for origin in (ORIGIN, "http://127.0.0.1:4200"):
            r = self.client.options(PRICE, headers={**headers, "Origin": origin})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers.get("access-control-allow-origin"), origin)
            self.assertEqual(r.headers.get("access-control-allow-credentials"), "true")
        other = self.client.options(PRICE, headers={**headers, "Origin": "https://other.invalid"})
        self.assertNotIn("access-control-allow-origin", other.headers)
        public = self.client.get("/health", headers={"Origin": ORIGIN})
        self.assertEqual(public.headers.get("access-control-allow-origin"), ORIGIN)
        self.assertNotIn("access-control-allow-credentials", public.headers)


if __name__ == "__main__":
    unittest.main()
