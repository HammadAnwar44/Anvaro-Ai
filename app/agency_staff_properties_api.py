"""Staff listing and price routes. Register with the host app's staff checks.

The staff_access dependency must authenticate an active staff session, derive
the agency from that session, and map the existing staff permissions. The
browser_write dependency must run the app's browser write checks and return
True only on success. Both may instead raise HTTPException on denial.
get_connection must return a fresh SQLite connection owned by the caller.
"""

import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from contextlib import closing
from dataclasses import dataclass
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, StrictStr, StrictBool, conint

from app.agency_import import validate_property
from app.agency_property_store import change_price, list_listings


_MAX_INT = (1 << 63) - 1


@dataclass(frozen=True)
class StaffPropertyAccess:
    agency_id: str
    can_change_price: bool = False


class PriceChange(BaseModel):
    expected_price: conint(strict=True, ge=0, le=_MAX_INT)
    new_price: conint(strict=True, gt=0, le=_MAX_INT)

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


class NewProperty(BaseModel):
    property_id: StrictStr
    listing_type: StrictStr
    area: StrictStr
    postcode: StrictStr
    price: conint(strict=True, gt=0, le=9007199254740991)
    bedrooms: conint(strict=True, ge=0, le=9007199254740991)
    bathrooms: conint(strict=True, ge=0, le=9007199254740991)
    property_type: StrictStr
    furnished: StrictBool
    available_from: StrictStr
    description: StrictStr
    features: StrictStr = ""

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


def _validated_listing(body: NewProperty) -> dict:
    # Convert the typed form to the row shape used by the existing CSV reader.
    fields = body.model_dump() if hasattr(body, "model_dump") else body.dict()
    row = {name: str(value) for name, value in fields.items()}
    try:
        item = validate_property(row, 1)
    except ValueError as exc:
        raise HTTPException(422, str(exc).removeprefix("Row 1: ")) from exc
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", item["property_id"]):
        raise HTTPException(422, "Use a reference of up to 80 letters, digits, dots, underscores or hyphens.")
    if any("\x00" in v for v in row.values()):
        raise HTTPException(422, "Invalid character in property details.")
    return item


def _insert_listing(db, agency, item):
    # Serialise the case-insensitive check and insertion. The database key
    # remains the final guard. Never upsert or replace on a manual create.
    db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT 1 FROM agencies WHERE agency_id=?", (agency,)).fetchone():
        raise HTTPException(409, "Agency setup is incomplete.")
    if db.execute(
        "SELECT 1 FROM agency_properties WHERE agency_id=? AND property_id=? COLLATE NOCASE",
        (agency, item["property_id"]),
    ).fetchone():
        raise HTTPException(409, "This reference is already in use. Choose another.")
    db.execute(
        """INSERT INTO agency_properties
        (agency_id, property_id, listing_type, area, postcode, price, bedrooms,
         bathrooms, property_type, furnished, available_from, description, features, imported_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (agency, item["property_id"], item["listing_type"], item["area"], item["postcode"],
         item["price"], item["bedrooms"], item["bathrooms"], item["property_type"],
         int(item["furnished"]), item["available_from"], item["description"],
         json.dumps(item["features"]), datetime.now(timezone.utc).isoformat()),
    )


class CompleteListing(NewProperty):
    features: StrictStr


class PropertyRevision(BaseModel):
    expected_version: StrictStr
    listing: CompleteListing

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


from app import agency_publication as publication


class PublicationChange(BaseModel):
    expected_version: StrictStr
    action: StrictStr
    share_photos: StrictBool = False

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


class ListingStatusChange(BaseModel):
    expected_version: StrictStr
    status: StrictStr
    available_from: StrictStr | None = None

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


# Status is a staff record. The existing availability date is shared.
_STATUS_TYPES = {
    "rent": {"let_agreed", "let"},
    "sale": {"under_offer", "sold"},
}
_GENERAL = {"unconfirmed", "available", "on_hold", "withdrawn"}


def _staff_states(db, agency, refs):
    if not refs or not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='anvaro_listing_status'"
    ).fetchone():
        return {}
    marks = ",".join("?" for _ in refs)
    return {ref: (state, token) for ref, state, token in db.execute(
        f"""SELECT property_id, state, revision FROM anvaro_listing_status
           WHERE agency_id=? AND property_id IN ({marks})""", (agency, *refs)
    )}


def _set_status(db, agency, ref, body):
    db.execute("BEGIN IMMEDIATE")
    current = _snapshot(db, agency, ref)
    if current["version"] != body.expected_version:
        raise HTTPException(409, "Listing changed. Reopen the property before saving.")
    kind = str(current["listing"]["listing_type"]).strip().lower()
    if body.status not in (_GENERAL | _STATUS_TYPES.get(kind, set())):
        raise HTTPException(422, "Choose a valid status for this listing type.")
    if body.status == "available":
        try:
            day = date.fromisoformat(body.available_from or "")
            if day.isoformat() != body.available_from:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "Choose a valid availability date.") from exc
    elif body.available_from is not None:
        raise HTTPException(422, "Only available listings accept a date in this form.")
    if current["listing_status"] == body.status and (
        body.available_from is None or current["listing"]["available_from"] == body.available_from
    ):
        return current
    publication.hide(db,agency,ref)
    db.execute("""CREATE TABLE IF NOT EXISTS anvaro_listing_status (
        agency_id TEXT NOT NULL, property_id TEXT NOT NULL,
        state TEXT NOT NULL, revision TEXT NOT NULL,
        PRIMARY KEY (agency_id, property_id),
        FOREIGN KEY (agency_id, property_id)
            REFERENCES agency_properties(agency_id, property_id) ON DELETE CASCADE
    )""")
    # Keep imports and edits consistent even for connections without FK checks.
    db.execute("""CREATE TRIGGER IF NOT EXISTS anvaro_status_delete
        AFTER DELETE ON agency_properties BEGIN
        DELETE FROM anvaro_listing_status
        WHERE agency_id=OLD.agency_id AND property_id=OLD.property_id;
        END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS anvaro_status_type_change
        AFTER UPDATE OF listing_type ON agency_properties
        WHEN LOWER(OLD.listing_type) IS NOT LOWER(NEW.listing_type) BEGIN
        DELETE FROM anvaro_listing_status
        WHERE agency_id=OLD.agency_id AND property_id=OLD.property_id;
        END""")
    if body.available_from is not None and body.available_from != current["listing"]["available_from"]:
        db.execute("""UPDATE agency_properties SET available_from=?
                   WHERE agency_id=? AND property_id=?""", (body.available_from, agency, ref))
    db.execute("""INSERT INTO anvaro_listing_status (agency_id,property_id,state,revision)
        VALUES(?,?,?,?) ON CONFLICT(agency_id,property_id)
        DO UPDATE SET state=excluded.state, revision=excluded.revision""",
        (agency, ref, body.status, secrets.token_hex(16)))
    return _snapshot(db, agency, ref)


def _snapshot(db, agency, ref):
    cur = db.cursor()
    cur.row_factory = sqlite3.Row
    row = cur.execute(
        """SELECT property_id, listing_type, area, postcode, price, bedrooms,
            bathrooms, property_type, furnished, available_from, description,
            features, imported_at FROM agency_properties
            WHERE agency_id=? AND property_id=?""", (agency, ref)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Listing unavailable.")
    item = dict(row)
    state, token = _staff_states(db, agency, [ref]).get(ref, ("unconfirmed", None))
    mode, rev, shared = publication.modes(db,agency,[ref]).get(ref,("draft",None,[]))
    ids=[p["id"] for p in _album(db,(agency,ref))["photos"]]
    version = hashlib.sha256(json.dumps([agency, item, state, token, mode, rev, ids], sort_keys=True).encode()).hexdigest()
    item.pop("imported_at")
    try:
        features = json.loads(item["features"] or "[]")
        if not isinstance(features, list) or not all(isinstance(f, str) and "|" not in f for f in features):
            raise ValueError
    except (TypeError, ValueError):
        raise HTTPException(409, "Check the imported feature list before editing.")
    item["features"] = " | ".join(features)
    item["furnished"] = bool(item["furnished"])
    return {"listing": item, "version": version, "listing_status": state,
            "publication":mode, "gallery_ids":ids,"shared_ids":[pid for pid in ids if pid in shared]}


def _check_access(access: StaffPropertyAccess) -> None:
    if (
        not isinstance(access, StaffPropertyAccess)
        or not isinstance(access.agency_id, str)
        or not access.agency_id.strip()
    ):
        raise HTTPException(status_code=401, detail="A staff session is required.")


# The browser decodes the source and sends a bounded RGB raster. Neither
# original file bytes, user paths nor EXIF fields are served to other users.
import secrets
import struct
import zlib
from starlette.concurrency import run_in_threadpool

_MAX_PHOTOS = 12
_MAX_PIXELS = 1024 * 768
_MAX_UPLOAD = 4 + 3 * _MAX_PIXELS
_PHOTO_TABLE = """
CREATE TABLE IF NOT EXISTS anvaro_property_photos (
    photo_id TEXT PRIMARY KEY,
    agency_id TEXT NOT NULL, property_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
    cover INTEGER NOT NULL DEFAULT 0, image BLOB NOT NULL, thumb BLOB NOT NULL,
    UNIQUE (agency_id, property_id, fingerprint),
    FOREIGN KEY (agency_id, property_id)
        REFERENCES agency_properties(agency_id, property_id) ON DELETE CASCADE
)"""


def _png(w, h, pixels):
    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload)))
    stride = w * 3
    rows = b"".join(b"\x00" + pixels[i:i+stride] for i in range(0, len(pixels), stride))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 2)) + chunk(b"IEND", b""))


def _encode_photo(raw):
    if len(raw) < 4:
        raise HTTPException(422, "Choose a valid photo.")
    w, h = struct.unpack(">HH", raw[:4])
    if not (1 <= w <= 1024 and 1 <= h <= 1024 and w*h <= _MAX_PIXELS
            and len(raw) == 4 + 3*w*h):
        raise HTTPException(422, "Photo dimensions or pixel data are invalid.")
    pixels = bytes(raw[4:])
    step = (max(w, h) + 159) // 160
    small = b"".join(pixels[i:i+3] for y in range(0, h, step)
                     for i in range(3*y*w, 3*(y+1)*w, 3*step))
    thumb = _png((w+step-1)//step, (h+step-1)//step, small)
    return hashlib.sha256(raw).hexdigest(), w, h, _png(w, h, pixels), thumb


def _has_photos(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='anvaro_property_photos'").fetchone() is not None


def _covers(db, agency, rows):
    if not rows or not _has_photos(db):
        return
    indexed = {row["property_id"]: row for row in rows}
    marks = ",".join("?" for _ in indexed)
    for ref, photo in db.execute(
        f"""SELECT property_id, photo_id FROM anvaro_property_photos
            WHERE agency_id=? AND cover=1 AND property_id IN ({marks})""",
        [agency, *indexed],
    ):
        indexed[ref]["cover_id"] = photo


def _album(db, key):
    row = db.execute("SELECT imported_at FROM agency_properties WHERE agency_id=? AND property_id=?", key).fetchone()
    if row is None:
        raise HTTPException(404, "Listing unavailable.")
    photos = []
    if _has_photos(db):
        photos = [dict(id=i, width=w, height=h) for i, w, h in db.execute(
            """SELECT photo_id,width,height FROM anvaro_property_photos
               WHERE agency_id=? AND property_id=? ORDER BY cover DESC, rowid""", key)]
    token = hashlib.sha256(json.dumps([key, row[0], photos]).encode()).hexdigest()
    return {"photos": photos, "version": token, "limit": _MAX_PHOTOS}


def _photo_key(request, access, ref, write=None, queries=()):
    _check_access(access)
    if write is not None:
        if access.can_change_price is not True or write[0] is not True:
            raise HTTPException(403, "Only agency owners can manage photos.")
        queries = ("version",)
    if set(request.query_params) - set(queries) or len(request.query_params.multi_items()) > len(queries):
        raise HTTPException(422, "Unexpected photo parameters.")
    return access.agency_id, ref


def _update_album(connect, key, version, action, photo_id=None, raw=None):
    encoded = _encode_photo(raw) if raw is not None else None
    try:
        with closing(connect()) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            before = _album(db, key)
            if before["version"] != version:
                raise HTTPException(409, "The gallery changed. Reopen Photos and try again.")
            ids = [p["id"] for p in before["photos"]]
            if action == "add":
                if len(ids) >= _MAX_PHOTOS:
                    raise HTTPException(409, "The gallery is full. Remove a photo first.")
                db.execute(_PHOTO_TABLE)
                db.execute("""CREATE TRIGGER IF NOT EXISTS anvaro_drop_listing_photos
                    AFTER DELETE ON agency_properties BEGIN
                    DELETE FROM anvaro_property_photos
                    WHERE agency_id=OLD.agency_id AND property_id=OLD.property_id;
                    END""")
                photo_id = secrets.token_hex(16)
                db.execute("""INSERT INTO anvaro_property_photos
                    (photo_id,agency_id,property_id,cover,fingerprint,width,height,image,thumb)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (photo_id, *key, int(not ids), *encoded))
            elif photo_id not in ids:
                raise HTTPException(404, "Photo unavailable.")
            elif action == "remove":
                db.execute("""DELETE FROM anvaro_property_photos
                           WHERE agency_id=? AND property_id=? AND photo_id=?""", (*key, photo_id))
                if photo_id == ids[0] and len(ids) > 1:
                    db.execute("""UPDATE anvaro_property_photos SET cover=1
                        WHERE agency_id=? AND property_id=? AND photo_id=?""", (*key, ids[1]))
            elif action == "cover":
                db.execute("""UPDATE anvaro_property_photos SET cover=(photo_id=?)
                           WHERE agency_id=? AND property_id=?""", (photo_id, *key))
            return _album(db, key)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Check whether this photo is already in the gallery.") from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "Could not save. Check database access and disk space.") from exc


def create_staff_properties_router(
    *,
    staff_access: Callable,
    browser_write: Callable,
    get_connection: Callable[[], sqlite3.Connection],
) -> APIRouter:
    """Build the router without installing any default staff identity."""
    router = APIRouter(
        prefix="/v1/agency/staff/manage/properties",
        tags=["Staff properties"],
    )

    @router.get("")
    def staff_properties(
        request: Request,
        response: Response,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=_MAX_INT),
        access: StaffPropertyAccess = Depends(staff_access),
    ):
        _check_access(access)
        if set(request.query_params) - {"limit", "offset"}:
            raise HTTPException(422, "Only limit and offset are supported.")
        with closing(get_connection()) as db:
            if not db.in_transaction:
                db.execute("BEGIN")
            rows = list_listings(
                db, agency_id=access.agency_id, limit=limit, offset=offset
            )
            _covers(db, access.agency_id, rows)
            states = _staff_states(db, access.agency_id, [r["property_id"] for r in rows])
            modes=publication.modes(db,access.agency_id,[r["property_id"] for r in rows])
            for row in rows:
                row["publication"]=modes.get(row["property_id"],("draft",))[0]
                row["listing_status"] = states.get(row["property_id"], ("unconfirmed", None))[0]
        response.headers["Cache-Control"] = "no-store"
        return {"properties": rows, "count": len(rows), "limit": limit, "offset": offset}

    @router.post("", status_code=201)
    def staff_create_property(
        body: NewProperty,
        request: Request,
        response: Response,
        access: StaffPropertyAccess = Depends(staff_access),
        write_allowed: bool = Depends(browser_write),
    ):
        _check_access(access)
        if access.can_change_price is not True or write_allowed is not True:
            raise HTTPException(403, "Only an agency owner can add properties.")
        if request.query_params:
            raise HTTPException(422, "Use the listing body only.")
        item = _validated_listing(body)
        try:
            with closing(get_connection()) as db, db:
                _insert_listing(db, access.agency_id, item)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "Listing conflict. Refresh and check the reference.") from exc
        except sqlite3.OperationalError as exc:
            raise HTTPException(503, "Could not save. Check your agency database.") from exc
        response.headers["Cache-Control"] = "no-store"
        return {"status": "created", "property_id": item["property_id"]}

    @router.patch("/{property_id}/price")
    def staff_change_price(
        property_id: str,
        body: PriceChange,
        request: Request,
        response: Response,
        access: StaffPropertyAccess = Depends(staff_access),
        write_allowed: bool = Depends(browser_write),
    ):
        _check_access(access)
        if access.can_change_price is not True or write_allowed is not True:
            raise HTTPException(403, "Price change not authorised.")
        if request.query_params or not property_id.strip():
            raise HTTPException(422, "Use a property ID and a price body only.")

        with closing(get_connection()) as db, db:
            matched = change_price(
                db,
                agency_id=access.agency_id,
                property_id=property_id,
                expected_price=body.expected_price,
                new_price=body.new_price,
            )
            if not matched:
                # Do not reveal whether a different agency owns this ID.
                raise HTTPException(409, "Listing unavailable or price changed. Refresh the list.")
        response.headers["Cache-Control"] = "no-store"
        return {"property_id": property_id, "price": body.new_price}

    @router.get("/{property_id}")
    def property_detail(
        property_id: str, request: Request, response: Response,
        access: StaffPropertyAccess = Depends(staff_access),
    ):
        _check_access(access)
        if request.query_params:
            raise HTTPException(422, "Use a property reference only.")
        response.headers["Cache-Control"] = "no-store"
        with closing(get_connection()) as db:
            if not db.in_transaction:
                db.execute("BEGIN")
            return _snapshot(db, access.agency_id, property_id)

    @router.patch("/{property_id}")
    def revise_property(
        property_id: str, body: PropertyRevision, request: Request, response: Response,
        access: StaffPropertyAccess = Depends(staff_access),
        write_allowed: bool = Depends(browser_write),
    ):
        _check_access(access)
        if access.can_change_price is not True or write_allowed is not True:
            raise HTTPException(403, "Only an agency owner can edit a property.")
        if request.query_params or property_id != body.listing.property_id:
            raise HTTPException(422, "The property reference cannot change.")
        item = _validated_listing(body.listing)
        if item["property_id"] != property_id:
            raise HTTPException(422, "Invalid reference.")
        agency = access.agency_id
        try:
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                current = _snapshot(db, agency, property_id)
                if current["version"] != body.expected_version:
                    raise HTTPException(409, "Listing changed. Reload and review the latest details.")
                db.execute(
                    """UPDATE agency_properties SET listing_type=?, area=?, postcode=?,
                    price=?, bedrooms=?, bathrooms=?, property_type=?, furnished=?,
                    available_from=?, description=?, features=?
                    WHERE agency_id=? AND property_id=?""",
                    (item["listing_type"], item["area"], item["postcode"], item["price"],
                     item["bedrooms"], item["bathrooms"], item["property_type"], int(item["furnished"]),
                     item["available_from"], item["description"], json.dumps(item["features"]),
                     agency, property_id),
                )
                updated = _snapshot(db, agency, property_id)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(422, "Check the property fields.") from exc
        except sqlite3.OperationalError as exc:
            raise HTTPException(503, "Could not save. Refresh to check the listing.") from exc
        response.headers["Cache-Control"] = "no-store"
        return updated

    @router.get("/{property_id}/photos")
    def property_photos(property_id: str, request: Request, response: Response,
                        access: StaffPropertyAccess = Depends(staff_access)):
        key = _photo_key(request, access, property_id)
        response.headers["Cache-Control"] = "private, no-store"
        with closing(get_connection()) as db:
            return _album(db, key)

    @router.get("/{property_id}/photos/{photo_id}", response_class=Response)
    def photo_image(property_id: str, photo_id: str, request: Request, size: str = "full",
                    access: StaffPropertyAccess = Depends(staff_access)):
        key = _photo_key(request, access, property_id, queries=("size",))
        if size not in ("full", "thumb"):
            raise HTTPException(422, "Use full or thumb.")
        field = "thumb" if size == "thumb" else "image"
        with closing(get_connection()) as db:
            row = db.execute(f"""SELECT p.{field} FROM anvaro_property_photos p
                       JOIN agency_properties a USING (agency_id,property_id)
                       WHERE p.agency_id=? AND p.property_id=? AND p.photo_id=?""",
                       (*key, photo_id)).fetchone() if _has_photos(db) else None
        if row is None:
            raise HTTPException(404, "Photo unavailable.")
        return Response(row[0], media_type="image/png", headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @router.post("/{property_id}/photos", status_code=201)
    async def add_photo(property_id: str, request: Request, response: Response, version: str,
                        access: StaffPropertyAccess = Depends(staff_access),
                        allowed: bool = Depends(browser_write)):
        """Receive two big-endian uint16 dimensions and width x height RGB bytes."""
        key = _photo_key(request, access, property_id, (allowed,))
        if request.headers.get("content-type", "").lower() != "application/octet-stream":
            raise HTTPException(415, "Upload from the property photo form.")
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or len(length) > 9 or int(length) > _MAX_UPLOAD:
            raise HTTPException(413, "Photo exceeds the upload limit.")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > _MAX_UPLOAD:
                raise HTTPException(413, "Photo exceeds the upload limit.")
            raw.extend(chunk)
        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(_update_album, get_connection, key, version, "add", raw=raw)

    @router.patch("/{property_id}/photos/{photo_id}")
    def choose_cover(property_id: str, photo_id: str, version: str, request: Request, response: Response,
                     access: StaffPropertyAccess = Depends(staff_access),
                     allowed: bool = Depends(browser_write)):
        key = _photo_key(request, access, property_id, (allowed,))
        response.headers["Cache-Control"] = "no-store"
        return _update_album(get_connection, key, version, "cover", photo_id)

    @router.delete("/{property_id}/photos/{photo_id}")
    def remove_photo(property_id: str, photo_id: str, version: str, request: Request, response: Response,
                     access: StaffPropertyAccess = Depends(staff_access),
                     allowed: bool = Depends(browser_write)):
        key = _photo_key(request, access, property_id, (allowed,))
        response.headers["Cache-Control"] = "no-store"
        return _update_album(get_connection, key, version, "remove", photo_id)

    @router.patch("/{property_id}/status")
    def staff_listing_status(
        property_id: str, body: ListingStatusChange, request: Request, response: Response,
        access: StaffPropertyAccess = Depends(staff_access),
        write_allowed: bool = Depends(browser_write),
    ):
        """Update a private staff status and, when provided, the listing date."""
        _check_access(access)
        if access.can_change_price is not True or write_allowed is not True:
            raise HTTPException(403, "Only agency owners can change listing status.")
        if request.query_params or not property_id.strip():
            raise HTTPException(422, "Use a property reference and status body only.")
        try:
            with closing(get_connection()) as db, db:
                result = _set_status(db, access.agency_id, property_id, body)
        except sqlite3.Error as exc:
            raise HTTPException(503, "Could not save. Refresh and check the listing.") from exc
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.patch("/{property_id}/publication")
    def change_publication(
        property_id: str, body: PublicationChange, request: Request, response: Response,
        access: StaffPropertyAccess = Depends(staff_access),
        write_allowed: bool = Depends(browser_write),
    ):
        _check_access(access)
        if access.can_change_price is not True or write_allowed is not True:
            raise HTTPException(403, "Only an agency owner can change publication.")
        if request.query_params or not property_id.strip():
            raise HTTPException(422, "Use the property reference only.")
        agency=access.agency_id
        try:
            with closing(get_connection()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                current=_snapshot(db,agency,property_id)
                if current["version"]!=body.expected_version:
                    raise HTTPException(409,"The listing or photos changed. Reopen and review them.")
                old=current["publication"]
                target={"publish":"published","unpublish":"draft","archive":"archived","restore":"draft"}.get(body.action)
                actions={"draft":{"publish","archive"},"published":{"unpublish","archive"},
                         "archived":{"restore"}}
                if body.action not in actions[old]:
                    raise HTTPException(422,"Choose a valid publication action.")
                if body.share_photos and body.action!="publish":
                    raise HTTPException(422,"Choose photos only when publishing.")
                if body.action=="publish":
                    if current["listing_status"]!="available":
                        raise HTTPException(409,"Set the status to Available before publishing.")
                    try:
                        day=date.fromisoformat(current["listing"]["available_from"])
                        if day.isoformat()!=current["listing"]["available_from"]:
                            raise ValueError
                    except (TypeError,ValueError) as exc:
                        raise HTTPException(422,"Set a valid availability date.") from exc
                    if body.share_photos and not current["gallery_ids"]:
                        raise HTTPException(422,"No photos to share.")
                publication.write(db,agency,property_id,target,current["gallery_ids"] if body.share_photos else [])
                updated=_snapshot(db,agency,property_id)
        except sqlite3.Error as exc:
            raise HTTPException(503,"Could not save publication settings.") from exc
        response.headers["Cache-Control"]="no-store"
        return updated

    return router
