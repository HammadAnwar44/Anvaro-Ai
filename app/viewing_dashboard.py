
"""
ESTATE AI — AGENCY VIEWING DASHBOARD

Generates a local HTML dashboard or CSV export
from existing customer viewing requests.

No public API or additional dependencies.

Usage:
    python -m app.viewing_dashboard
    python -m app.viewing_dashboard --format csv

Run inside the backend Docker container to use
the same SQLite database as FastAPI.
"""

import argparse
import csv
import html
import io
import sqlite3
import sys

from collections import Counter
from datetime import datetime, timezone

from app import conversation_store as store


TABLE_NAME = "browser_viewing_requests"


def get_viewing_requests(agency_id=None):
    """
    Read existing requests without changing
    booking statuses or creating records.
    """

    conn = store.get_connection()

    try:
        table_exists = conn.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
              AND name = ?
            """,
            (TABLE_NAME,),
        ).fetchone()

        if table_exists is None:
            return [], False

        query = """
            SELECT
                request_id,
                agency_id,
                customer_id,
                property_id,
                status,
                created_at
            FROM browser_viewing_requests
        """

        params = []

        if agency_id:
            query += " WHERE agency_id = ?"
            params.append(agency_id)

        query += """
            ORDER BY created_at DESC, request_id DESC
        """

        rows = conn.execute(
            query,
            params,
        ).fetchall()

        columns = [
            "request_id",
            "agency_id",
            "customer_id",
            "property_id",
            "status",
            "created_at",
        ]

        results = []

        for row in rows:
            results.append(
                dict(zip(columns, row))
            )

        return results, True

    finally:
        conn.close()


def readable_date(timestamp):
    try:
        return datetime.fromtimestamp(
            int(timestamp),
            tz=timezone.utc,
        ).strftime("%d %b %Y, %H:%M UTC")
    except (TypeError, ValueError, OverflowError):
        return "Unknown"


def safe(value):
    if value is None:
        return "—"

    return html.escape(
        str(value),
        quote=True,
    )


def render_html(requests, table_exists):

    counts = Counter(
        str(item["status"]).lower()
        for item in requests
    )

    total = len(requests)
    requested = counts.get("requested", 0)
    confirmed = counts.get("confirmed", 0)

    remaining = total - requested - confirmed

    rows = []

    for item in requests:

        status = str(
            item["status"]
        ).lower()

        css_status = (
            "requested"
            if status == "requested"
            else "confirmed"
            if status == "confirmed"
            else "other"
        )

        rows.append(
            f"""
            <tr>
                <td>{safe(item["request_id"])}</td>
                <td>{safe(item["property_id"])}</td>
                <td>{safe(item["customer_id"])}</td>
                <td>{safe(item["agency_id"])}</td>
                <td>
                    <span class="status {css_status}">
                        {safe(status.title())}
                    </span>
                </td>
                <td>
                    {safe(readable_date(item["created_at"]))}
                </td>
            </tr>
            """
        )

    if not rows:
        rows.append(
            """
            <tr>
                <td colspan="6" class="empty">
                    No viewing requests have been recorded yet.
                </td>
            </tr>
            """
        )

    warning = ""

    if not table_exists:
        warning = """
        <div class="warning">
            The viewing-request table has not been
            created in this database.
            Submit a test request through Estate AI
            before relying on this report.
        </div>
        """

    generated_at = datetime.now(
        timezone.utc
    ).strftime("%d %b %Y, %H:%M UTC")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport"
      content="width=device-width, initial-scale=1">

<title>Estate AI — Viewing Dashboard</title>

<style>
* {{
    box-sizing: border-box;
}}

body {{
    margin: 0;
    background: #f5f7fb;
    color: #17233b;
    font-family: Arial, Helvetica, sans-serif;
}}

header {{
    background: white;
    padding: 26px 6%;
    border-bottom: 1px solid #e5eaf2;
}}

.brand {{
    font-size: 25px;
    font-weight: 800;
    color: #234d9b;
}}

.subtitle {{
    color: #78849a;
    font-size: 13px;
    margin-top: 7px;
}}

main {{
    max-width: 1250px;
    margin: 40px auto;
    padding: 0 24px;
}}

h1 {{
    margin-bottom: 8px;
    font-size: 30px;
}}

.description {{
    color: #69768d;
    font-size: 14px;
    margin-bottom: 30px;
}}

.stats {{
    display: grid;
    grid-template-columns:
        repeat(auto-fit, minmax(180px, 1fr));
    gap: 16px;
    margin-bottom: 30px;
}}

.stat {{
    padding: 25px;
    border: 1px solid #e5eaf2;
    border-radius: 14px;
    background: white;
}}

.stat strong {{
    display: block;
    font-size: 34px;
    color: #234d9b;
    margin-bottom: 10px;
}}

.stat span {{
    color: #69768d;
    font-size: 13px;
}}

.panel {{
    background: white;
    border: 1px solid #e5eaf2;
    border-radius: 15px;
    overflow: hidden;
}}

.panel-heading {{
    padding: 22px;
    border-bottom: 1px solid #e5eaf2;
    font-weight: 750;
}}

.table-wrap {{
    overflow-x: auto;
}}

table {{
    border-collapse: collapse;
    width: 100%;
    min-width: 850px;
}}

th {{
    text-align: left;
    color: #77849a;
    background: #f8faff;
    font-size: 12px;
    padding: 16px;
}}

td {{
    border-top: 1px solid #eef1f6;
    padding: 16px;
    font-size: 12px;
}}

.status {{
    display: inline-block;
    padding: 7px 12px;
    border-radius: 20px;
    font-weight: 700;
}}

.requested {{
    background: #fff4d9;
    color: #996400;
}}

.confirmed {{
    background: #e2f7eb;
    color: #146b45;
}}

.other {{
    background: #e9edf4;
    color: #56647a;
}}

.empty {{
    padding: 40px;
    text-align: center;
    color: #8591a3;
}}

.warning {{
    padding: 16px;
    background: #fff2dc;
    border-radius: 10px;
    margin-bottom: 22px;
    color: #895b00;
}}

footer {{
    text-align: center;
    color: #8792a3;
    font-size: 12px;
    padding: 30px;
}}

@media (max-width: 650px) {{
    h1 {{
        font-size: 24px;
    }}

    main {{
        margin: 25px auto;
        padding: 0 14px;
    }}
}}
</style>
</head>

<body>

<header>
    <div class="brand">⌂ Estate AI</div>
    <div class="subtitle">
        Estate Agency Management
    </div>
</header>

<main>

    <h1>Viewing Requests</h1>

    <p class="description">
        Customer viewing enquiries awaiting
        estate agency action.
        Generated {safe(generated_at)}.
    </p>

    {warning}

    <section class="stats">
        <div class="stat">
            <strong>{total}</strong>
            <span>Total requests</span>
        </div>

        <div class="stat">
            <strong>{requested}</strong>
            <span>Awaiting confirmation</span>
        </div>

        <div class="stat">
            <strong>{confirmed}</strong>
            <span>Confirmed</span>
        </div>

        <div class="stat">
            <strong>{remaining}</strong>
            <span>Other statuses</span>
        </div>
    </section>

    <div class="panel">

        <div class="panel-heading">
            Recent Viewing Requests
        </div>

        <div class="table-wrap">

            <table>
                <thead>
                    <tr>
                        <th>Request ID</th>
                        <th>Property</th>
                        <th>Customer</th>
                        <th>Agency</th>
                        <th>Status</th>
                        <th>Requested at</th>
                    </tr>
                </thead>

                <tbody>
                    {''.join(rows)}
                </tbody>
            </table>

        </div>
    </div>

</main>

<footer>
    Estate AI Development Dashboard —
    Fictional demo data only.
    This is a locally generated report,
    not a live agency booking calendar.
</footer>

</body>
</html>
"""


def render_csv(requests):

    output = io.StringIO()

    fields = [
        "request_id",
        "agency_id",
        "customer_id",
        "property_id",
        "status",
        "created_at",
    ]

    writer = csv.DictWriter(
        output,
        fieldnames=fields,
    )

    writer.writeheader()
    writer.writerows(requests)

    return output.getvalue()


def main():

    parser = argparse.ArgumentParser(
        description="Generate Estate AI viewing reports"
    )

    parser.add_argument(
        "--format",
        choices=["html", "csv"],
        default="html",
    )

    parser.add_argument(
        "--agency",
        default=None,
        help="Optional agency ID filter",
    )

    args = parser.parse_args()

    try:
        requests, table_exists = (
            get_viewing_requests(args.agency)
        )
    except sqlite3.Error as exc:
        print(
            f"Database error: {exc}",
            file=sys.stderr,
        )
        return 1

    if args.format == "csv":
        sys.stdout.write(
            render_csv(requests)
        )
    else:
        sys.stdout.write(
            render_html(requests, table_exists)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
