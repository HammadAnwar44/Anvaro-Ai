"""Shared listing checks for the agency portal, browser and chat inventory."""
from contextlib import closing
from datetime import date, datetime, timezone
import json
import re
import secrets
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Response

_FIELDS = ("property_id","listing_type","area","postcode","price","bedrooms","bathrooms",
           "property_type","furnished","available_from","description","features")


def today():
    try:
        return datetime.now(ZoneInfo("Europe/London")).date()
    except ZoneInfoNotFoundError:
        return datetime.now(timezone.utc).date()


def has(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def modes(db, agency, refs):
    if not refs or not has(db,"anvaro_publications"):
        return {}
    marks = ",".join("?" for _ in refs)
    return {ref:(mode,rev,json.loads(ids)) for ref,mode,rev,ids in db.execute(
        f"""SELECT property_id,mode,revision,photos FROM anvaro_publications
        WHERE agency_id=? AND property_id IN ({marks})""",(agency,*refs))}


def write(db, agency, ref, mode, ids):
    db.execute("""CREATE TABLE IF NOT EXISTS anvaro_publications (
        agency_id TEXT NOT NULL, property_id TEXT NOT NULL,
        mode TEXT NOT NULL CHECK(mode IN ('published','draft','archived')),
        revision TEXT NOT NULL, photos TEXT NOT NULL,
        PRIMARY KEY(agency_id,property_id),
        FOREIGN KEY(agency_id,property_id) REFERENCES agency_properties(agency_id,property_id)
        ON DELETE CASCADE)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS anvaro_publication_delete AFTER DELETE ON agency_properties
        BEGIN DELETE FROM anvaro_publications WHERE agency_id=OLD.agency_id AND property_id=OLD.property_id; END""")
    # Require a fresh review of edited details. The dedicated quick price edit
    # remains live. The staff portal warns before confirming this action.
    db.execute("""CREATE TRIGGER IF NOT EXISTS anvaro_publication_review
        AFTER UPDATE OF listing_type, area, postcode, bedrooms, bathrooms, property_type,
            furnished, available_from, description, features, imported_at ON agency_properties
        BEGIN UPDATE anvaro_publications SET mode='draft',photos='[]',revision=lower(hex(randomblob(16)))
        WHERE agency_id=OLD.agency_id AND property_id=OLD.property_id AND mode='published'; END""")
    db.execute("""INSERT INTO anvaro_publications(agency_id,property_id,mode,revision,photos)
        VALUES(?,?,?,?,?) ON CONFLICT(agency_id,property_id) DO UPDATE SET
        mode=excluded.mode, revision=excluded.revision, photos=excluded.photos""",
        (agency,ref,mode,secrets.token_hex(16),json.dumps(ids)))


def hide(db,agency,ref):
    if has(db,"anvaro_publications"):
        db.execute("""UPDATE anvaro_publications SET mode='draft',photos='[]',revision=?
            WHERE agency_id=? AND property_id=? AND mode='published'""",
            (secrets.token_hex(16),agency,ref))


def eligible(db, agency, refs, pictures=False):
    if not refs or not has(db,"anvaro_publications") or not has(db,"anvaro_listing_status"):
        return {}
    out={}
    now=today()
    cur=db.cursor()
    cur.row_factory=sqlite3.Row
    for row in cur.execute("""SELECT a.*,p.photos FROM agency_properties a
        JOIN anvaro_publications p USING(agency_id,property_id)
        JOIN anvaro_listing_status s USING(agency_id,property_id)
        WHERE a.agency_id=? AND p.mode='published' AND s.state='available'""",(agency,)):
        ref=row["property_id"]
        if ref not in refs:
            continue
        try:
            day=date.fromisoformat(row["available_from"])
            if day.isoformat()!=row["available_from"] or day>now:
                continue
            item={k:row[k] for k in _FIELDS}
            item["features"]=json.loads(item["features"] or "[]")
            if not isinstance(item["features"],list):
                continue
            item["furnished"]=bool(item["furnished"])
            if pictures:
                item["photo_ids"]=json.loads(row["photos"])
        except (TypeError,ValueError):
            continue
        out[ref]=item
    if pictures and out:
        allowed={key:set(h["photo_ids"]) for key,h in out.items()}
        for h in out.values():
            h["photo_ids"]=[]
        if any(allowed.values()) and has(db,"anvaro_property_photos"):
            for ref,pid in db.execute("""SELECT property_id,photo_id FROM anvaro_property_photos
                WHERE agency_id=? ORDER BY cover DESC,rowid""",(agency,)):
                if ref in allowed and pid in allowed[ref]:
                    out[ref]["photo_ids"].append(pid)
    return out


def inventory(result, *, pictures=False):
    """Intersect with the existing authenticated result. Never extend access."""
    if not isinstance(result,dict) or result.get("status")!="success":
        return result
    agency=result.get("agency_id")
    rows=result.get("properties") or []
    if not isinstance(agency,str) or not agency.strip() or not isinstance(rows,(list,tuple)):
        raise HTTPException(403,"Invalid agency inventory.")
    refs=dict.fromkeys(str(h["property_id"]) for h in rows if isinstance(h,dict)
                       and h.get("property_id") is not None and h.get("agency_id",agency)==agency)
    from app import database
    try:
        with closing(database.get_connection()) as db:
            if not db.in_transaction:
                db.execute("BEGIN")
            live=eligible(db,agency,refs,pictures)
    except sqlite3.Error as exc:
        raise HTTPException(503,"Cannot check listing availability.") from exc
    items=[live[ref] for ref in refs if ref in live]
    return {**result,"properties":items,"count":len(items)}


def customer_photo(agency, pid, size, permitted):
    from app import database
    missing=HTTPException(404,"Photo unavailable.")
    if not re.fullmatch("[0-9a-f]{32}",pid) or size not in ("thumb","full"):
        raise missing
    with closing(database.get_connection()) as db:
        if not db.in_transaction:
            db.execute("BEGIN")
        if not has(db,"anvaro_property_photos"):
            raise missing
        found=db.execute("SELECT property_id FROM anvaro_property_photos WHERE agency_id=? AND photo_id=?",
                         (agency,pid)).fetchone()
        if not found or found[0] not in permitted:
            raise missing
        ref=found[0]
        item=eligible(db,agency,{ref},True).get(ref)
        if not item or pid not in item["photo_ids"]:
            raise missing
        field="thumb" if size=="thumb" else "image"
        data=db.execute(f"SELECT {field} FROM anvaro_property_photos WHERE agency_id=? AND property_id=? AND photo_id=?",
                        (agency,ref,pid)).fetchone()
        if not data:
            raise missing
        return Response(data[0], media_type="image/png",headers={
            "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})


def check_viewing(db,agency,ref):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if ref not in eligible(db,agency,{ref}):
        raise HTTPException(409,"This home is no longer available. Refresh your search.")
