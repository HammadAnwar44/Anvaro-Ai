"""Owner creation checks. Uses a disposable database and real importer validation."""
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agency_import import initialise_agency_tables
from app.agency_staff_properties_api import StaffPropertyAccess, create_staff_properties_router

URL = "/v1/agency/staff/manage/properties"
HOUSE = dict(property_id="AN-01", listing_type="rent", area=" Greenwich ", postcode="SE10 9EE",
             price=1975, bedrooms=0, bathrooms=1, property_type="Studio", furnished=True,
             available_from="2028-02-29", description="Near the park.", features=" Lift | | Balcony ")


class CreateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "example.sqlite"
        self.access = StaffPropertyAccess("A", True)
        self.allowed = True
        with closing(self.db()) as db, db:
            initialise_agency_tables(db)
            db.executemany("INSERT INTO agencies VALUES (?, ?)", [("A", "Oak"), ("B", "Elm")])
        api = FastAPI()
        api.include_router(create_staff_properties_router(
            staff_access=lambda: self.access, browser_write=lambda: self.allowed, get_connection=self.db))
        self.c = TestClient(api)
        self.addCleanup(self.c.close)

    def db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def rows(self):
        with closing(self.db()) as db:
            return [dict(x) for x in db.execute("SELECT * FROM agency_properties ORDER BY agency_id")]

    def add(self, code=201, **change):
        r = self.c.post(URL, json={**HOUSE, **change})
        self.assertEqual(r.status_code, code, r.text)
        return r

    def test_owner_and_csv_storage(self):
        r = self.add()
        self.assertEqual(r.json(), {"status":"created","property_id":"AN-01"})
        self.assertEqual(r.headers["cache-control"], "no-store")
        h, = self.rows()
        self.assertEqual((h["agency_id"],h["area"],h["furnished"]), ("A","Greenwich",1))
        self.assertEqual(json.loads(h["features"]),["Lift","Balcony"])
        self.assertTrue(h["imported_at"].endswith("+00:00"))
        self.assertEqual(self.c.get(URL).json()["properties"][0]["price"],1975)

    def test_duplicate_preserves_every_field(self):
        self.add()
        before=self.rows()
        for value in ["AN-01","an-01"," AN-01 "]:
            self.add(409,property_id=value,price=999)
        self.assertEqual(self.rows(),before)

    def test_own_agency_only(self):
        self.add()
        self.access=StaffPropertyAccess("B",True)
        self.add(price=1900)
        self.assertEqual([x["price"] for x in self.rows()],[1975,1900])
        self.assertEqual(self.c.get(URL).json()["count"],1)

    def test_no_staff_write(self):
        self.access=StaffPropertyAccess("A",False)
        self.add(403)
        self.assertFalse(self.rows())

    def test_missing_session(self):
        self.access=None
        self.add(401)
        self.assertFalse(self.rows())

    def test_guard(self):
        for self.allowed in [False,None]:
            self.add(403)
        self.assertFalse(self.rows())

    def test_injected_identity(self):
        self.add(422,agency_id="B")
        self.add(422,role="owner")
        self.assertEqual(self.c.post(URL+"?agency_id=B",json=HOUSE).status_code,422)
        self.assertFalse(self.rows())

    def test_invalid_types_and_bounds(self):
        for k,v in [("price",0),("price",True),("price",1.5),("bedrooms",-1),("price",2**63),
                    ("bathrooms","3"),("furnished","false"),("features",["garden"])]:
            self.add(422,**{k:v})
        self.assertFalse(self.rows())

    def test_importer_required_fields(self):
        for k,v in [("description"," "),("postcode"," "),("listing_type","lease"),
                    ("available_from","2027-02-29"),("property_id","../A"),("area"," ")]:
            self.add(422,**{k:v})
        self.assertFalse(self.rows())

    def test_sale_and_price_edit(self):
        self.add(listing_type="SALE",furnished=False,features="",price=450000)
        self.assertEqual(self.rows()[0]["listing_type"],"sale")
        self.assertEqual(self.c.patch(URL+"/AN-01/price",json={"expected_price":450000,"new_price":440000}).status_code,200)
        self.assertEqual(self.rows()[0]["price"],440000)

    def test_missing_agency(self):
        self.access=StaffPropertyAccess("unknown",True)
        self.add(409)
        self.assertFalse(self.rows())
