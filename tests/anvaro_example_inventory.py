"""Published examples for tests that use a mocked agency property list."""
from contextlib import closing
from pathlib import Path
import sqlite3

from app import agency_publication as publication
from app import agency_staff_properties_api as staff
from app import database
from app.agency_import import initialise_agency_tables


def published_examples(tmp_path, agency, rows):
    """Only create fictional properties in this test's own SQLite database."""
    root = Path(tmp_path).resolve(strict=True)
    path = Path(database.DATABASE_PATH).resolve()
    if root == Path(root.anchor) or root not in path.parents:
        raise RuntimeError("Expected a SQLite database inside the current pytest tmp_path")
    if path.exists() and path.stat().st_nlink != 1:
        raise RuntimeError("Unexpected shared test database file")
    path.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            initialise_agency_tables(db)
            db.execute("INSERT OR IGNORE INTO agencies(agency_id, agency_name) VALUES (?,?)",
                       (agency, "Fictional test agency"))
        for row in rows:
            ref = row["property_id"]
            fields = dict(listing_type="rent", area="Test area", postcode="SE10",
                          price=1500, bedrooms=2, bathrooms=1, property_type="Flat",
                          furnished=False, description="Example listing", features="")
            fields.update(row)
            fields["available_from"] = "2001-01-01"
            if isinstance(fields["features"], list):
                fields["features"] = " | ".join(fields["features"])
            item = staff._validated_listing(staff.NewProperty(**fields))
            with db:
                staff._insert_listing(db, agency, item)
            snapshot = staff._snapshot(db, agency, ref)
            if snapshot["publication"] != "draft" or snapshot["listing_status"] != "unconfirmed":
                raise AssertionError("Expected a new, private fixture")
            with db:
                staff._set_status(db, agency, ref, staff.ListingStatusChange(
                    status="available", available_from=item["available_from"],
                    expected_version=snapshot["version"]))
                if publication.eligible(db, agency, {ref}):
                    raise AssertionError("Draft visible before publication")
                publication.write(db, agency, ref, "published", [])
                if ref not in publication.eligible(db, agency, {ref}):
                    raise AssertionError("Published test property unavailable")
