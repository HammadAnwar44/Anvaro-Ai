"""Status, availability dates, agency boundaries and concurrent edits."""
import unittest
from contextlib import closing
if __package__:
    from . import test_agency_property_creation as base
    from . import test_agency_staff_property_sessions as sessions
else:
    import test_agency_property_creation as base
    import test_agency_staff_property_sessions as sessions
from app.agency_staff_properties_api import StaffPropertyAccess


class StatusTests(unittest.TestCase):
    db = base.CreateTests.db
    rows = base.CreateTests.rows
    add = base.CreateTests.add

    def setUp(self):
        base.CreateTests.setUp(self)
        self.add()
        self.url = base.URL + "/AN-01"
        self.prev = self.c.get(self.url).json()

    def change(self, state, code=200, **fields):
        body = {"status":state, "expected_version":self.prev["version"], **fields}
        r = self.c.patch(self.url+"/status", json=body)
        self.assertEqual(r.status_code, code, r.text)
        if code==200:
            self.assertEqual(r.headers.get("cache-control"),"no-store")
            self.prev=r.json()
            self.assertEqual(self.prev,self.c.get(self.url).json())
            self.assertEqual(self.prev["listing_status"],state)
            self.assertEqual(self.c.get(base.URL).json()["properties"][0]["listing_status"], state)

    def test_initial_state_and_no_listing_rewrite(self):
        before=self.rows()
        self.assertEqual(self.prev["listing_status"],"unconfirmed")
        for state in ("let_agreed","let","on_hold","withdrawn","unconfirmed"):
            self.change(state)
        self.assertEqual(self.rows(),before)

    def test_availability_date(self):
        old=self.rows()[0]
        self.change("available",available_from="2028-02-28")
        self.assertEqual(self.rows()[0],{**old,"available_from":"2028-02-28"})
        same=self.prev.copy()
        self.change("available",available_from="2028-02-28")
        self.assertEqual(self.prev,same)
        self.change("let")
        self.assertEqual(self.prev["listing"]["available_from"],"2028-02-28")

    def test_status_and_date_validation(self):
        for status in ("sold","under_offer","bad","",True):
            self.change(status,422)
        for day in (None,False,"2026-02-29","2026-13-20","20261203","2026-01-02T12:00"):
            self.change("available",422,available_from=day)
        self.change("withdrawn",422,available_from="2028-01-01")
        self.assertEqual(self.prev,self.c.get(self.url).json())

    def test_sale_and_type_change(self):
        self.change("let")
        r=self.c.patch(self.url,json={"expected_version":self.prev["version"],
            "listing":{**self.prev["listing"],"listing_type":"sale"}})
        self.assertEqual(r.status_code,200,r.text)
        self.prev=r.json()
        self.assertEqual(self.prev["listing_status"],"unconfirmed")
        self.change("let",422)
        self.change("let_agreed",422)
        self.change("under_offer")
        self.change("sold")

    def test_stale_and_cyclic_edits(self):
        old=self.prev
        self.change("let")
        self.change("unconfirmed")
        self.change("on_hold",409,expected_version=old["version"])
        self.assertEqual(self.c.patch(self.url,json={"expected_version":old["version"],"listing":old["listing"]}).status_code,409)
        self.c.patch(self.url+"/price",json={"expected_price":1975,"new_price":2050})
        self.change("let",409)

    def test_duplicate_refs_private(self):
        self.change("let")
        a=self.prev
        self.access=StaffPropertyAccess("B",True)
        self.change("withdrawn",404)
        self.add()
        self.change("withdrawn",409)
        self.prev=self.c.get(self.url).json()
        self.assertEqual(self.prev["listing_status"],"unconfirmed")
        self.change("withdrawn")
        self.access=StaffPropertyAccess("A",True)
        self.assertEqual(a,self.c.get(self.url).json())

    def test_guard_and_permissions(self):
        self.change("let")
        self.access=StaffPropertyAccess("A",False)
        self.assertEqual(self.prev,self.c.get(self.url).json())
        self.change("on_hold",403)
        self.access=StaffPropertyAccess("A",True)
        for self.allowed in (False,None):
            self.change("on_hold",403)
        self.allowed=True
        self.access=None
        self.change("on_hold",401)

    def test_injection_and_delete(self):
        self.change("let",422,agency_id="B")
        self.change("let",422,role="owner")
        r=self.c.patch(self.url+"/status?agency_id=B",json={"expected_version":self.prev["version"],"status":"let"})
        self.assertEqual(r.status_code,422)
        self.change("let")
        with closing(self.db()) as db,db:
            db.execute("DELETE FROM agency_properties")
        self.add()
        self.assertEqual(self.c.get(self.url).json()["listing_status"],"unconfirmed")


class SessionStatus(unittest.TestCase):
    connect=sessions.StaffPropertySessionTests.connect
    login=sessions.StaffPropertySessionTests.login
    setUp=sessions.StaffPropertySessionTests.setUp
    setUpClass=classmethod(sessions.StaffPropertySessionTests.setUpClass.__func__)

    def test_session_check(self):
        url=sessions.PROPERTIES+"/P1"
        body={"expected_version":"x","status":"on_hold"}
        self.assertEqual(self.client.patch(url+"/status",headers=sessions.PORTAL,json=body).status_code,401)
        self.login()
        body["expected_version"]=self.client.get(url).json()["version"]
        self.assertEqual(self.client.patch(url+"/status",json=body).status_code,403)
        self.assertEqual(self.client.patch(url+"/status",headers=sessions.PORTAL,json=body).status_code,200)
