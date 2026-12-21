"""Temporary SQLite tests for full listing edits."""
import unittest
if __package__:
    from . import test_agency_property_creation as base
else:
    import test_agency_property_creation as base
from app.agency_staff_properties_api import StaffPropertyAccess

class EditTests(unittest.TestCase):
    db = base.CreateTests.db
    rows = base.CreateTests.rows
    add = base.CreateTests.add

    def setUp(self):
        base.CreateTests.setUp(self)
        self.add()
        self.url=base.URL+"/AN-01"
        self.prev=self.c.get(self.url).json()
        self.body=dict(listing=self.prev["listing"],expected_version=self.prev["version"])

    def update(self,code=200,**fields):
        r=self.c.patch(self.url,json={**self.body,"listing":{**self.body["listing"],**fields}})
        self.assertEqual(r.status_code,code,r.text)
        return r.json()

    def test_details(self):
        r=self.c.get(self.url)
        self.assertEqual(r.headers["cache-control"],"no-store")
        self.assertEqual(self.prev["listing"]["features"],"Lift | Balcony")
        self.assertNotIn("agency_id",self.prev["listing"])

    def test_whole_listing(self):
        stamp=self.rows()[0]["imported_at"]
        data=self.update(description="New", price=2345, bedrooms=3, bathrooms=2, available_from="2029-01-01",
            furnished=False, listing_type="sale", area="Ealing", postcode="W5", property_type="House",features=" Garden | | Patio ")
        self.assertEqual(self.c.get(self.url).json(),data)
        self.assertNotEqual(data["version"],self.prev["version"])
        self.assertEqual(data["listing"]["features"],"Garden | Patio")
        self.assertEqual(self.rows()[0]["imported_at"],stamp)
        self.assertEqual(self.c.get(base.URL).json()["properties"][0]["price"],2345)

    def test_stale_description(self):
        self.update(description="Winner")
        self.update(409,description="Late")
        self.assertEqual(self.rows()[0]["description"],"Winner")

    def test_quick_price_conflict(self):
        self.assertEqual(self.c.patch(self.url+"/price",json={"expected_price":1975,"new_price":2250}).status_code,200)
        self.update(409,area="Late")
        self.assertEqual(self.rows()[0]["price"],2250)

    def test_cross_agency(self):
        self.access=StaffPropertyAccess("B",True)
        self.assertEqual(self.c.get(self.url).status_code,404)
        self.update(404,postcode="ZZ")
        self.add()
        self.update(409,postcode="ZZ")
        self.assertEqual([h["postcode"] for h in self.rows()],["SE10 9EE"]*2)

    def test_staff(self):
        self.access=StaffPropertyAccess("A",False)
        self.assertEqual(self.c.get(self.url).status_code,200)
        self.update(403,price=9)

    def test_guard_and_expiry(self):
        self.allowed=False
        self.update(403)
        self.access=None
        self.assertEqual(self.c.get(self.url).status_code,401)
        self.update(401)

    def test_identity_and_validation(self):
        before=self.rows()
        for change in [dict(agency_id="B"),dict(property_id="Other"),dict(price=-1),dict(available_from="2026-02-30"),dict(description=" ")]:
            self.update(422,**change)
        self.assertEqual(self.c.patch(self.url+"?agency_id=B",json=self.body).status_code,422)
        self.assertEqual(self.rows(),before)

    def test_missing_features_must_not_clear(self):
        del self.body["listing"]["features"]
        self.assertEqual(self.c.patch(self.url,json=self.body).status_code,422)
