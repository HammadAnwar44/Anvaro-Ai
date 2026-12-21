
from datetime import datetime, timezone

import pytest

from app.background_jobs import (
    process_due_followups,
    run_worker,
)
from app.agency_operations import AgencyPermissionError


# ---------------------------------------------
# 1. FAKE FOLLOW-UP SERVICE
# ---------------------------------------------

class FakeFollowUpService:

    def __init__(self, items=None):
        self.agency_id = "AGENCY001"
        self.items = items or []
        self.prepared = []
        self.calls = 0

    def due_followups(self, now=None):
        self.calls += 1

        return [
            {"followup_id": item}
            for item in self.items
            if item not in self.prepared
        ]

    def prepare_draft(self, followup_id):

        if followup_id in self.prepared:
            return {"status": "not_scheduled"}

        self.prepared.append(followup_id)

        return {
            "status": "draft_ready",
            "followup_id": followup_id,
        }


# ---------------------------------------------
# TEST 1: EMPTY QUEUE
# ---------------------------------------------

def test_empty_queue():

    service = FakeFollowUpService()

    result = process_due_followups(
        service,
        verbose=False,
    )

    assert result["checked"] == 0
    assert result["prepared"] == 0
    assert result["failed"] == 0


# ---------------------------------------------
# TEST 2: PREPARE ONE FOLLOW-UP
# ---------------------------------------------

def test_prepare_one():

    service = FakeFollowUpService(
        ["FU001"]
    )

    result = process_due_followups(
        service,
        verbose=False,
    )

    assert result["prepared"] == 1
    assert result["prepared_ids"] == ["FU001"]


# ---------------------------------------------
# TEST 3: PREPARE MULTIPLE FOLLOW-UPS
# ---------------------------------------------

def test_prepare_multiple():

    service = FakeFollowUpService(
        ["FU001", "FU002", "FU003"]
    )

    result = process_due_followups(
        service,
        verbose=False,
    )

    assert result["checked"] == 3
    assert result["prepared"] == 3
    assert len(service.prepared) == 3


# ---------------------------------------------
# TEST 4: DO NOT REPROCESS PREPARED ITEMS
# ---------------------------------------------

def test_idempotent_processing():

    service = FakeFollowUpService(
        ["FU001", "FU002"]
    )

    first = process_due_followups(
        service,
        verbose=False,
    )

    second = process_due_followups(
        service,
        verbose=False,
    )

    assert first["prepared"] == 2
    assert second["prepared"] == 0
    assert len(service.prepared) == 2


# ---------------------------------------------
# TEST 5: RESPECT BATCH LIMIT
# ---------------------------------------------

def test_batch_limit():

    service = FakeFollowUpService(
        ["FU001", "FU002", "FU003"]
    )

    result = process_due_followups(
        service,
        batch_size=2,
        verbose=False,
    )

    assert result["checked"] == 2
    assert result["prepared"] == 2
    assert result["remaining_candidates"] == 1


# ---------------------------------------------
# TEST 6: INVALID BATCH SIZE
# ---------------------------------------------

def test_invalid_batch_size():

    service = FakeFollowUpService(["FU001"])

    with pytest.raises(ValueError):
        process_due_followups(
            service,
            batch_size=0,
            verbose=False,
        )


# ---------------------------------------------
# TEST 7: WORKER REPEATS
# ---------------------------------------------

def test_worker_cycles():

    service = FakeFollowUpService(
        ["FU001"]
    )

    sleeps = []

    cycles = run_worker(
        interval=1,
        max_cycles=3,
        service=service,
        sleep_fn=lambda seconds: sleeps.append(seconds),
    )

    assert cycles == 3
    assert service.calls == 3

    # Worker sleeps between cycles only.
    assert sleeps == [1, 1]

    # The follow-up is still prepared only once.
    assert service.prepared == ["FU001"]


# ---------------------------------------------
# TEST 8: REVOKED KEY STOPS WORK
# ---------------------------------------------

def test_authentication_failure():

    class RevokedService(FakeFollowUpService):

        def due_followups(self, now=None):
            raise AgencyPermissionError(
                "Access revoked."
            )

    service = RevokedService()

    with pytest.raises(AgencyPermissionError):
        process_due_followups(
            service,
            verbose=False,
        )


# ---------------------------------------------
# TEST 9: CONTINUE AFTER SINGLE ITEM FAILURE
# ---------------------------------------------

def test_one_failed_item_does_not_stop_batch():

    class FailingService(FakeFollowUpService):

        def prepare_draft(self, followup_id):

            if followup_id == "FU002":
                raise ValueError(
                    "Fictional invalid record."
                )

            return super().prepare_draft(
                followup_id
            )

    service = FailingService(
        ["FU001", "FU002", "FU003"]
    )

    result = process_due_followups(
        service,
        verbose=False,
    )

    assert result["prepared"] == 2
    assert result["failed"] == 1

    assert result["prepared_ids"] == [
        "FU001",
        "FU003",
    ]


# ---------------------------------------------
# TEST 10: FIXED TIME ACCEPTED
# ---------------------------------------------

def test_fixed_time():

    service = FakeFollowUpService()

    fixed_time = datetime(
        2026, 12, 1, 10, 0,
        tzinfo=timezone.utc,
    )

    result = process_due_followups(
        service,
        now=fixed_time,
        verbose=False,
    )

    assert result["checked"] == 0
    assert result["agency_id"] == "AGENCY001"
