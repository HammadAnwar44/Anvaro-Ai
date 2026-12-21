"""Isolated publication and customer visibility tests."""
import unittest
from contextlib import closing
from unittest.mock import patch
from fastapi import HTTPException
from app import agency_publication as stock
from app.agency_staff_properties_api import StaffPropertyAccess
if __package__:
    from . import test_agency_property_creation as base
    from . import test_agency_property_photos as photo
else:
    import test_agency_property_creation as base
    import test_agency_property_photos as photo


class PublicationTests(unittest.TestCase):
    db=base.CreateTests.db
    rows=base.CreateTests.rows
    add=base.CreateTests.add

    def setUp(self):
        base.CreateTests.setUp(self)
        self.add()
        self.url=base.URL+"/AN-01"
        dbpatch=patch("app.database.get_connection",self.db)
        dbpatch.start()
        self.addCleanup(dbpatch.stop)

    def current(self):
        return self.c.get(self.url).json()

    def change(self,action,code=200,**extra):
        body={"action":action,"expected_version":self.current().get("version","missing"),**extra}
        r=self.c.patch(self.url+"/publication",json=body)
        self.assertEqual(r.status_code,code,r.text)
        return r.json()

    def state(self,day="2001-01-01",status="available"):
        body={"expected_version":self.current()["version"],"status":status}
        if status=="available":body["available_from"]=day
        r=self.c.patch(self.url+"/status",json=body)
        self.assertEqual(r.status_code,200,r.text)

    def visible(self,agency="A",photos=True,refs=("AN-01",)):
        payload=dict(agency_id=agency,status="success",properties=[dict(property_id=r) for r in refs])
        return stock.inventory(payload,pictures=photos)["properties"]

    def upload(self,raw):
        u=self.url+"/photos"
        ver=self.c.get(u).json()["version"]
        r=self.c.post(u+"?version="+ver,content=raw,headers=photo.HEADERS)
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["photos"][-1]["id"]

    def test_draft_unconfirmed_and_future(self):
        self.assertEqual(self.current()["publication"],"draft")
        self.change("publish",409)
        self.state("9999-12-30")
        self.change("publish")
        self.assertEqual(self.visible(),[])
        self.state()
        self.assertEqual(self.current()["publication"],"draft")
        self.assertEqual(self.visible(),[])

    def test_customer_and_ai(self):
        self.state()
        self.change("publish")
        card,=self.visible()
        self.assertEqual(card["price"],1975)
        self.assertEqual(card["features"],["Lift","Balcony"])
        self.assertEqual(card["photo_ids"],[])
        self.assertNotIn("photo_ids",self.visible(photos=False)[0])
        for private in ("version","publication","agency_id","imported_at","listing_status"):
            self.assertNotIn(private,card)
        self.assertEqual(self.visible(refs=("OTHER",)),[])
        self.change("unpublish")
        self.assertFalse(self.visible())

    def test_archive_and_restore(self):
        self.state()
        self.change("publish")
        before=self.rows()
        self.change("archive")
        self.assertFalse(self.visible())
        self.change("publish",422)
        self.assertEqual(self.change("restore")["publication"],"draft")
        self.assertFalse(self.visible())
        self.assertEqual(self.rows(),before)

    def test_withdrawal_and_viewings(self):
        self.state()
        self.change("publish")
        with closing(self.db()) as db:stock.check_viewing(db,"A","AN-01")
        self.state(status="let")
        with closing(self.db()) as db,self.assertRaises(HTTPException):stock.check_viewing(db,"A","AN-01")
        self.assertFalse(self.visible())
        self.assertFalse(self.visible(photos=False))

    def test_agency_separation(self):
        self.state()
        self.change("publish")
        self.access=StaffPropertyAccess("B",True)
        self.change("archive",404)
        self.add(price=4444)
        self.assertEqual(self.visible("B"),[])
        self.assertEqual(self.visible()[0]["price"],1975)
        self.state()
        self.change("publish")
        self.assertEqual(self.visible("B")[0]["price"],4444)
        self.assertEqual(self.visible()[0]["price"],1975)

    def test_photo_consent_and_revocation(self):
        self.state()
        pid=self.upload(photo.RED)
        self.change("publish")
        self.assertFalse(self.visible()[0]["photo_ids"])
        with self.assertRaises(HTTPException):stock.customer_photo("A",pid,"thumb",{"AN-01"})
        self.change("unpublish")
        self.change("publish",share_photos=True)
        new=self.upload(photo.BLUE)
        self.assertEqual(self.visible()[0]["photo_ids"],[pid])
        self.assertEqual(stock.customer_photo("A",pid,"full",{"AN-01"}).media_type,"image/png")
        for ag,p,refs in (("B",pid,{"AN-01"}),("A",new,{"AN-01"}),("A",pid,set())):
            with self.assertRaises(HTTPException):stock.customer_photo(ag,p,"thumb",refs)
        self.change("archive")
        with self.assertRaises(HTTPException):stock.customer_photo("A",pid,"full",{"AN-01"})

    def test_owner_guard_and_stale(self):
        self.state()
        old=self.current()["version"]
        self.upload(photo.RED)
        self.change("publish",409,expected_version=old,share_photos=True)
        self.change("publish",422,agency_id="B")
        self.change("publish",422,share_photos="yes")
        self.access=StaffPropertyAccess("A",False)
        self.change("publish",403)
        self.access=StaffPropertyAccess("A",True)
        self.allowed=False
        self.change("publish",403)
        self.access=None
        self.change("publish",401)

    def test_live_price_and_edit_review(self):
        self.state()
        self.change("publish")
        self.c.patch(self.url+"/price",json={"expected_price":1975,"new_price":2200})
        self.assertEqual(self.visible()[0]["price"],2200)
        with closing(self.db()) as db, db:
            db.execute("UPDATE agency_properties SET description='Needs review'")
        self.assertFalse(self.visible())
        self.assertEqual(self.current()["publication"],"draft")

    def test_signed_out_customer_photo(self):
        from app import api
        from fastapi.testclient import TestClient
        client=TestClient(api.app)
        self.addCleanup(client.close)
        path="/v1/browser/listing-photos/"+"a"*32
        self.assertEqual(client.get(path).status_code,403)
        self.assertEqual(client.get(path,headers={"X-Estate-Client":"estate-angular"}).status_code,401)

    def test_browser_feed_and_revocation(self):
        from app import browser_auth_api as web
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI()
        app.include_router(web.router)
        app.dependency_overrides[web.browser_identity]=lambda:dict(agency_id="A",customer_id="sample",key="offline")
        payload=dict(status="success",agency_id="A",properties=[dict(property_id="AN-01")])
        headers={"X-Estate-Client":"estate-angular"}
        self.state()
        pid=self.upload(photo.RED)
        img="/v1/browser/listing-photos/"+pid
        with patch.object(web,"list_authenticated_properties",return_value=payload), TestClient(app,headers=headers) as client:
            self.assertEqual(client.get("/v1/browser/properties").json()["properties"],[])
            self.change("publish",share_photos=True)
            card,=client.get("/v1/browser/properties").json()["properties"]
            self.assertEqual(card["photo_ids"],[pid])
            self.assertEqual(client.get(img).status_code,200)
            self.change("archive")
            self.assertFalse(client.get("/v1/browser/properties").json()["properties"])
            self.assertEqual(client.get(img).status_code,404)
            self.assertIn(client.post("/v1/browser/viewing-requests",json={"property_id":"AN-01"}).status_code,(404,409))
