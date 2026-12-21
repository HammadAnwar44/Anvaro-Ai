
import argparse
import os
import sqlite3
import time

from datetime import datetime, timezone

from app.followup_management import (
    FollowUpService,
    initialize_followups,
)
from app.agency_operations import AgencyPermissionError


# =============================================
# STEP 28 - AUTOMATED BACKGROUND JOBS
# =============================================

DEFAULT_INTERVAL = 60
DEFAULT_BATCH_SIZE = 50


# ---------------------------------------------
# 1. CURRENT TIME
# ---------------------------------------------

def utc_now():
    return datetime.now(timezone.utc)


# ---------------------------------------------
# 2. PROCESS DUE FOLLOW-UPS
# ---------------------------------------------

def process_due_followups(
    service,
    now=None,
    batch_size=DEFAULT_BATCH_SIZE,
    verbose=True,
):
    """
    Process due follow-ups for one authenticated
    agency.

    FollowUpService handles:
    - Agency authentication
    - Permission checks
    - Opt-out checks
    - Draft preparation
    - Preventing duplicate state changes

    No email or WhatsApp messages are sent.
    """

    if (
        type(batch_size) is not int
        or batch_size < 1
        or batch_size > 1000
    ):
        raise ValueError(
            "Batch size must be between 1 and 1000."
        )

    checked_at = now or utc_now()

    due = service.due_followups(
        now=checked_at
    )

    batch = due[:batch_size]

    summary = {
        "agency_id": service.agency_id,
        "checked": len(batch),
        "prepared": 0,
        "skipped": 0,
        "failed": 0,
        "remaining_candidates": max(
            0, len(due) - len(batch)
        ),
        "prepared_ids": [],
        "errors": [],
    }

    if verbose:
        print("\n--- AUTOMATED FOLLOW-UP CHECK ---")
        print("Agency:", service.agency_id)
        print("Checked at:", checked_at.isoformat())
        print("Due records:", len(due))

    for item in batch:

        followup_id = item["followup_id"]

        try:
            # This method checks permissions and
            # current status again before writing.
            result = service.prepare_draft(
                followup_id
            )

            status = result.get("status")

            if status == "draft_ready":

                summary["prepared"] += 1

                summary["prepared_ids"].append(
                    followup_id
                )

                if verbose:
                    print(
                        "[PREPARED]",
                        followup_id
                    )

            else:
                summary["skipped"] += 1

                if verbose:
                    print(
                        "[SKIPPED]",
                        followup_id,
                        status,
                    )

        except AgencyPermissionError:
            # Invalid or revoked authentication:
            # stop immediately instead of
            # continuing with another record.
            raise

        except (
            ValueError,
            TypeError,
            KeyError,
            sqlite3.Error,
            OSError,
        ) as error:

            summary["failed"] += 1

            summary["errors"].append({
                "followup_id": followup_id,
                "error_type": type(error).__name__,
            })

            if verbose:
                print(
                    "[FAILED]",
                    followup_id,
                    type(error).__name__,
                )

    if verbose:

        print("\n--- JOB SUMMARY ---")
        print("Checked:", summary["checked"])
        print("Prepared:", summary["prepared"])
        print("Skipped:", summary["skipped"])
        print("Failed:", summary["failed"])
        print(
            "Remaining candidates:",
            summary["remaining_candidates"],
        )

        print(
            "\nDrafts are awaiting approval. "
            "No messages were sent."
        )

    return summary


# ---------------------------------------------
# 3. CREATE AUTHENTICATED SERVICE
# ---------------------------------------------

def create_service():

    api_key = os.getenv(
        "AGENCY_ACCESS_KEY", ""
    ).strip()

    if not api_key:
        raise ValueError(
            "AGENCY_ACCESS_KEY is missing."
        )

    initialize_followups()

    return FollowUpService(api_key)


# ---------------------------------------------
# 4. RUN ONCE
# ---------------------------------------------

def run_once(batch_size=DEFAULT_BATCH_SIZE):

    service = create_service()

    return process_due_followups(
        service,
        batch_size=batch_size,
    )


# ---------------------------------------------
# 5. CONTINUOUS LOCAL WORKER
# ---------------------------------------------

def run_worker(
    interval=DEFAULT_INTERVAL,
    batch_size=DEFAULT_BATCH_SIZE,
    max_cycles=None,
    sleep_fn=time.sleep,
    service=None,
):
    """
    Repeatedly check for due follow-ups.

    Runs in the current terminal.
    Stop using Ctrl+C.

    max_cycles is useful for testing.
    """

    if (
        type(interval) is not int
        or interval < 1
        or interval > 86400
    ):
        raise ValueError(
            "Interval must be 1-86400 seconds."
        )

    if max_cycles is not None and (
        type(max_cycles) is not int
        or max_cycles < 1
    ):
        raise ValueError(
            "max_cycles must be a positive integer."
        )

    if service is None:
        service = create_service()

    print("\n================================")
    print("AI ESTATE AGENT - FOLLOW-UP WORKER")
    print("================================")
    print("Agency:", service.agency_id)
    print("Check interval:", interval, "seconds")
    print("Automatic sending: DISABLED")
    print("Press Ctrl+C to stop.\n")

    cycles = 0

    try:
        while True:

            cycles += 1

            print(f"\n[WORKER] Cycle {cycles}")

            try:
                process_due_followups(
                    service,
                    batch_size=batch_size,
                )

            except AgencyPermissionError:
                print(
                    "[SECURITY] Agency access denied. "
                    "Worker stopped."
                )
                raise

            except (
                sqlite3.Error,
                OSError,
                ValueError,
            ) as error:

                print(
                    "[WORKER ERROR]",
                    type(error).__name__,
                    str(error),
                )

            if (
                max_cycles is not None
                and cycles >= max_cycles
            ):
                break

            sleep_fn(interval)

    except KeyboardInterrupt:
        print("\n[WORKER] Stopped by user.")

    return cycles


# ---------------------------------------------
# 6. TERMINAL APPLICATION
# ---------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Local agency follow-up job runner. "
            "Never sends real messages."
        )
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    once = commands.add_parser(
        "once",
        help="Process currently due follow-ups once.",
    )

    once.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
    )

    worker = commands.add_parser(
        "worker",
        help="Repeatedly check for due follow-ups.",
    )

    worker.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_INTERVAL,
    )

    worker.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
    )

    worker.add_argument(
        "--cycles",
        type=int,
        default=None,
    )

    args = parser.parse_args()

    try:
        if args.command == "once":

            result = run_once(
                batch_size=args.batch_size,
            )

            if result["failed"]:
                parser.exit(
                    1,
                    "Some follow-up jobs failed.\n",
                )

        elif args.command == "worker":

            run_worker(
                interval=args.interval,
                batch_size=args.batch_size,
                max_cycles=args.cycles,
            )

    except (
        AgencyPermissionError,
        ValueError,
        sqlite3.Error,
        OSError,
    ) as error:

        parser.exit(
            1,
            f"Job runner error: {error}\n",
        )


if __name__ == "__main__":
    main()
