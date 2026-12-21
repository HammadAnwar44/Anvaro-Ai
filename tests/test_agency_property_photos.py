"""Photo checks use only a temporary SQLite file."""
import struct
import unittest
import zlib
from contextlib import closing

if __package__:
    from . import test_agency_property_creation as base
    from . import test_agency_staff_property_sessions as sessions
else:
    import test_agency_property_creation as base
    import test_agency_staff_property_sessions as sessions

from app.agency_staff_properties_api import StaffPropertyAccess

HEADERS = {"Content-Type": "application/octet-stream"}
RED = struct.pack(">HH", 4, 3) + b"\xff\0\0"*12
BLUE = RED[:4] + b"\0\0\xff"*12


class Photos(unittest.TestCase):
    db = base.CreateTests.db
    rows = base.CreateTests.rows
    add = base.CreateTests.add

    def setUp(self):
        base.CreateTests.setUp(self)
        self.add()
        self.url = base.URL + "/AN-01/photos"
        self.album = self.c.get(self.url).json()

    def change(self, verb="POST", raw=RED, code=201, photo="", suffix="", version=None):
        url = self.url + ("/"+photo if photo else "")
        token = version or self.album["version"]
        r = self.c.request(verb, url+"?version="+token+suffix, headers=HEADERS,
                           content=raw if verb == "POST" else None)
        self.assertEqual(r.status_code, code, r.text)
        if code < 300:
            self.album = r.json()
            self.assertEqual(self.album, self.c.get(self.url).json())
            return self.album["photos"]

    def test_fresh_gallery_and_roundtrip(self):
        before = self.rows()
        self.assertEqual(self.album["photos"], [])
        self.assertNotIn("cover_id", self.c.get(base.URL).json()["properties"][0])
        item, = self.change()
        self.assertEqual(self.rows(), before)
        self.assertEqual(item["id"], self.c.get(base.URL).json()["properties"][0]["cover_id"])
        for suffix in ("", "?size=thumb"):
            r = self.c.get(self.url+"/"+item["id"]+suffix)
            self.assertEqual(r.headers["content-type"], "image/png")
            self.assertIn("no-store", r.headers["cache-control"])
            self.assertEqual(r.content[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II",r.content[16:24]), (4,3))
            self.assertEqual(zlib.decompress(r.content[41:]), (b"\0"+RED[4:16])*3)

    def test_cover_and_removal(self):
        a, = self.change()
        _,b = self.change(raw=BLUE)
        self.assertEqual(self.change("PATCH", photo=b["id"], code=200), [b,a])
        self.assertEqual(self.c.get(base.URL).json()["properties"][0]["cover_id"], b["id"])
        self.assertEqual(self.change("DELETE", photo=b["id"], code=200), [a])
        self.assertEqual(self.c.get(self.url+"/"+b["id"]).status_code,404)
        self.assertEqual(self.change("DELETE", photo=a["id"], code=200), [])
        self.assertNotIn("cover_id", self.c.get(base.URL).json()["properties"][0])

    def test_duplicate_and_stale_writes(self):
        old = self.album["version"]
        a, = self.change()
        self.change(code=409)
        self.change(raw=BLUE,version=old,code=409)
        for verb in ("PATCH","DELETE"):
            self.change(verb, photo=a["id"],version=old,code=409)
        self.assertEqual(self.c.get(self.url).json()["photos"],[a])

    def test_another_agency_shared_reference(self):
        a, = self.change()
        self.access = StaffPropertyAccess("B",True)
        self.assertEqual(self.c.get(self.url).status_code,404)
        self.change(code=404)
        self.add()
        self.assertEqual(self.c.get(self.url+"/"+a["id"]).status_code,404)
        self.album = self.c.get(self.url).json()
        self.assertFalse(self.album["photos"])
        self.change("DELETE",photo=a["id"],code=404)
        b, = self.change()
        self.assertNotEqual(a["id"], b["id"])
        self.access = StaffPropertyAccess("A",True)
        self.assertEqual(self.c.get(self.url).json()["photos"],[a])
        self.assertEqual(self.c.get(self.url+"/"+b["id"]).status_code,404)

    def test_read_only_and_browser_guard(self):
        a, = self.change()
        for self.access,self.allowed in [(StaffPropertyAccess("A"), True),
                (StaffPropertyAccess("A",True), False), (StaffPropertyAccess("A",True), None)]:
            self.assertEqual(self.c.get(self.url+"/"+a["id"]).status_code,200)
            self.change(raw=BLUE,code=403)
            for verb in ("PATCH","DELETE"):
                self.change(verb,photo=a["id"],code=403)

    def test_expired(self):
        a, = self.change()
        self.access = None
        self.assertEqual(self.c.get(self.url).status_code,401)
        self.assertEqual(self.c.get(self.url+"/"+a["id"]).status_code,401)
        self.change(code=401)

    def test_invalid_pixels_mime_and_parameters(self):
        for raw in (b"", b"<svg>", RED[:-1], RED+b"exif", b"\0"*4, b"\x04\x01\0\x01"+bytes(1025*3)):
            self.change(raw=raw,code=422)
        self.change(raw=bytes(3*1024*768+5),code=413)
        self.change(suffix="&agency_id=B",code=422)
        self.change(suffix="&version=other",code=422)
        self.assertEqual(self.c.post(self.url+"?version=x",json={"role":"owner"}).status_code,415)
        self.assertEqual(self.c.get(self.url+"?agency_id=B").status_code,422)
        self.assertFalse(self.c.get(self.url).json()["photos"])

    def test_limit_and_reuse(self):
        for n in range(12):
            self.change(raw=RED[:-1]+bytes([n]))
        self.change(raw=BLUE,code=409)
        self.change("DELETE",photo=self.album["photos"][0]["id"],code=200)
        self.assertEqual(len(self.change(raw=BLUE)),12)

    def test_remove_listing_clears_photos(self):
        self.change()
        with closing(self.db()) as db, db:
            db.execute("DELETE FROM agency_properties")
        self.add()
        self.assertEqual(self.c.get(self.url).json()["photos"],[])


class PhotoSession(unittest.TestCase):
    connect = sessions.StaffPropertySessionTests.connect
    login = sessions.StaffPropertySessionTests.login
    setUp = sessions.StaffPropertySessionTests.setUp
    setUpClass = classmethod(sessions.StaffPropertySessionTests.setUpClass.__func__)

    def test_real_staff_cookie_and_browser_guard(self):
        url = sessions.PROPERTIES + "/P1/photos"
        self.assertEqual(self.client.get(url).status_code,401)
        self.login()
        token = self.client.get(url).json()["version"]
        post = url+"?version="+token
        self.assertEqual(self.client.post(post,content=RED,headers=HEADERS).status_code,403)
        r = self.client.post(post,content=RED,headers={**sessions.PORTAL,**HEADERS})
        self.assertEqual(r.status_code,201,r.text)
        src = url+"/"+r.json()["photos"][0]["id"]
        self.assertEqual(self.client.get(src).status_code,200)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(src).status_code,401)
