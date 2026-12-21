
"""
ANVARO AI - BOOKING EMAIL TEMPLATES

Step 3.22B

Creates professional HTML and plain-text
email content for:

- Booking confirmation
- Booking rescheduling
- Booking cancellation

No email is sent.
No database records are changed.

Run:
    python -m app.booking_email_templates
"""

from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path


@dataclass(frozen=True)
class BookingEmail:
    subject: str
    text: str
    html: str


def format_date(value: str) -> str:
    try:
        return date.fromisoformat(value).strftime(
            "%d %B %Y"
        )
    except (ValueError, TypeError):
        return str(value or "To be confirmed")


def safe(value: str) -> str:
    return escape(str(value or ""), quote=True)


def render_email(
    *,
    event_type: str,
    property_id: str,
    request_id: str,
    appointment_date: str = "",
    appointment_time: str = "",
    previous_date: str = "",
    previous_time: str = "",
    reason: str = "",
) -> BookingEmail:

    if event_type not in {
        "confirmed",
        "rescheduled",
        "cancelled",
    }:
        raise ValueError("Unsupported booking event.")

    property_id = str(property_id).strip()
    request_id = str(request_id).strip()

    if not property_id or not request_id:
        raise ValueError(
            "Property and viewing references are required."
        )

    if event_type in {"confirmed", "rescheduled"}:
        if not appointment_date or not appointment_time:
            raise ValueError(
                "Appointment date and time are required."
            )

    date_label = format_date(appointment_date)
    time_label = f"{appointment_time} (UK time)"

    if event_type == "confirmed":
        subject = (
            f"Viewing Confirmed | {property_id} | Anvaro AI"
        )

        introduction = (
            "Your property viewing has been confirmed."
        )

        details = [
            ("Property", property_id),
            ("Date", date_label),
            ("Time", time_label),
            ("Viewing reference", request_id),
        ]

        next_step = (
            "If you need to change your appointment, "
            "please contact the estate agency."
        )

    elif event_type == "rescheduled":
        subject = (
            f"Viewing Rescheduled | {property_id} | Anvaro AI"
        )

        introduction = (
            "The date or time of your property viewing "
            "has been updated."
        )

        details = [
            ("Property", property_id),
            (
                "Previous appointment",
                (
                    f"{format_date(previous_date)} "
                    f"at {previous_time} (UK time)"
                    if previous_date and previous_time
                    else "Not available"
                ),
            ),
            ("New date", date_label),
            ("New time", time_label),
            ("Viewing reference", request_id),
        ]

        next_step = (
            "Please review the updated appointment "
            "and contact the estate agency if you "
            "have any questions."
        )

    else:
        subject = (
            f"Viewing Cancelled | {property_id} | Anvaro AI"
        )

        introduction = (
            "Your property viewing appointment "
            "has been cancelled."
        )

        details = [
            ("Property", property_id),
            ("Viewing reference", request_id),
        ]

        if reason.strip():
            details.append(
                ("Cancellation reason", reason.strip())
            )

        next_step = (
            "If you would like to arrange another "
            "viewing, please contact the estate agency."
        )

    lines = [
        "ANVARO AI",
        "",
        "Hello,",
        "",
        introduction,
        "",
    ]

    for label, value in details:
        lines.append(f"{label}: {value}")

    lines.extend([
        "",
        next_step,
        "",
        "Kind regards,",
        "Anvaro AI",
        "Property Assistance Platform",
        "",
        (
            "This is an automated appointment update. "
            "Please contact your estate agency "
            "for assistance."
        ),
    ])

    text_body = "\n".join(lines)

    html_rows = "\n".join(
        (
            "<tr>"
            "<td style='padding:10px;border-bottom:"
            "1px solid #e6eaf0;color:#65758b;'>"
            f"{safe(label)}</td>"
            "<td style='padding:10px;border-bottom:"
            "1px solid #e6eaf0;font-weight:600;'>"
            f"{safe(value)}</td>"
            "</tr>"
        )
        for label, value in details
    )

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport"
      content="width=device-width,initial-scale=1">
<title>{safe(subject)}</title>
</head>
<body style="margin:0;padding:30px 12px;
background:#f4f6fa;font-family:Arial,sans-serif;
color:#10213d;">

<table role="presentation" cellpadding="0"
       cellspacing="0" width="100%"
       style="max-width:600px;margin:auto;
       background:white;border:1px solid #e2e8f0;
       border-radius:12px;">

<tr>
<td style="padding:26px 30px;
border-bottom:1px solid #e6eaf0;">
<span style="font-size:25px;font-weight:800;
color:#081b3b;">ANVARO</span>
<span style="font-size:25px;font-weight:800;
color:#d6a02c;">AI</span>
</td>
</tr>

<tr>
<td style="padding:30px;">

<h1 style="font-size:23px;margin:0 0 20px;">
{safe(subject.split(' | ')[0])}
</h1>

<p>Hello,</p>

<p style="line-height:1.7;">
{safe(introduction)}
</p>

<table role="presentation" width="100%"
       cellpadding="0" cellspacing="0"
       style="border-collapse:collapse;
       margin:25px 0;background:#f8faff;">
{html_rows}
</table>

<p style="line-height:1.7;">
{safe(next_step)}
</p>

<p style="margin-top:28px;line-height:1.7;">
Kind regards,<br>
<strong>Anvaro AI</strong><br>
Property Assistance Platform
</p>

</td>
</tr>

<tr>
<td style="padding:18px 30px;
background:#f8fafc;color:#718096;
font-size:12px;line-height:1.6;">
This is an automated appointment update.
Please contact your estate agency
for assistance.
</td>
</tr>

</table>
</body>
</html>"""

    return BookingEmail(
        subject=subject,
        text=text_body,
        html=html_body,
    )


def preview_templates() -> None:
    """
    Generate safe fictional samples locally.
    No customer data or email provider is used.
    """

    examples = {
        "confirmed": {
            "event_type": "confirmed",
            "property_id": "AG001",
            "request_id": "VR-DEMO-001",
            "appointment_date": "2027-01-12",
            "appointment_time": "14:00",
        },
        "rescheduled": {
            "event_type": "rescheduled",
            "property_id": "AG001",
            "request_id": "VR-DEMO-001",
            "previous_date": "2027-01-12",
            "previous_time": "14:00",
            "appointment_date": "2027-01-14",
            "appointment_time": "15:30",
        },
        "cancelled": {
            "event_type": "cancelled",
            "property_id": "AG001",
            "request_id": "VR-DEMO-001",
            "reason": "Appointment cancelled by the agency.",
        },
    }

    output = Path("/tmp/anvaro-email-previews")
    output.mkdir(parents=True, exist_ok=True)

    for name, values in examples.items():
        email = render_email(**values)

        (output / f"{name}.html").write_text(
            email.html,
            encoding="utf-8",
        )

        (output / f"{name}.txt").write_text(
            f"Subject: {email.subject}\n\n{email.text}",
            encoding="utf-8",
        )

        print(f"\n[{name.upper()}]")
        print("Subject:", email.subject)
        print("HTML preview:", output / f"{name}.html")

    print("\nNo emails were sent.")


if __name__ == "__main__":
    preview_templates()
