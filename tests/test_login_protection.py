
"""
STEP 36 - LOGIN PROTECTION TESTS

Temporary SQLite database.
No real credentials or OpenAI API calls.
"""

import pytest

from app import database
from app import login_protection as protection
from app import customer_accounts as accounts
from app import account_recovery as recovery
from app import conversation_store as store


AGENCY = "AGENCY001"
EMAIL = "test@example.com"
PASSWORD = "Strong-Fictional-Password-2026!"


@pytest.fixture
def environment(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        tmp_path / "login_protection_test.db",
    )

    monkeypatch.delenv(
        "REQUIRE_VERIFIED_EMAIL",
        raising=False,
    )

    protection.initialize_login_protection()
    recovery.initialize_account_recovery()

    return monkeypatch


# TEST 1 - NEW ACCOUNT IS NOT BLOCKED

def test_initial_login_allowed(environment):

    assert protection.login_allowed(
        AGENCY, EMAIL
    ) is True


# TEST 2 - FIRST FAILED ATTEMPT

def test_first_failure(environment):

    protection.record_login_failure(
        AGENCY, EMAIL
    )

    status = protection.login_status(
        AGENCY, EMAIL
    )

    assert status["failures"] == 1
    assert status["blocked"] is False


# TEST 3 - FIVE FAILURES CAUSE BLOCK

def test_five_failures(environment):

    for _ in range(5):
        protection.record_login_failure(
            AGENCY, EMAIL
        )

    assert protection.login_allowed(
        AGENCY, EMAIL
    ) is False


# TEST 4 - SUCCESS CLEARS ATTEMPTS

def test_clear_failures(environment):

    for _ in range(3):
        protection.record_login_failure(
            AGENCY, EMAIL
        )

    protection.clear_login_failures(
        AGENCY, EMAIL
    )

    status = protection.login_status(
        AGENCY, EMAIL
    )

    assert status["failures"] == 0
    assert status["blocked"] is False


# TEST 5 - AGENCIES ARE SEPARATE

def test_agency_isolation(environment):

    for _ in range(5):
        protection.record_login_failure(
            AGENCY, EMAIL
        )

    assert protection.login_allowed(
        AGENCY, EMAIL
    ) is False

    assert protection.login_allowed(
        "AGENCY002", EMAIL
    ) is True


# TEST 6 - EMAIL NORMALISATION

def test_email_normalisation(environment):

    protection.record_login_failure(
        AGENCY, " TEST@EXAMPLE.COM "
    )

    status = protection.login_status(
        AGENCY, "test@example.com"
    )

    assert status["failures"] == 1


# TEST 7 - UNVERIFIED LOGIN REJECTED

def test_unverified_email_rejected(environment):

    accounts.register_customer(
        AGENCY, EMAIL, PASSWORD
    )

    environment.setenv(
        "REQUIRE_VERIFIED_EMAIL", "1"
    )

    with pytest.raises(accounts.InvalidCredentials):
        accounts.login_customer(
            AGENCY, EMAIL, PASSWORD
        )


# TEST 8 - VERIFIED LOGIN ACCEPTED

def test_verified_email_login(environment):

    customer = accounts.register_customer(
        AGENCY, EMAIL, PASSWORD
    )

    conn = store.get_connection()

    try:
        with conn:
            conn.execute("""
                INSERT INTO
                customer_email_verifications (
                    customer_id,
                    verified_at
                )
                VALUES (?, ?)
            """, (
                customer["customer_id"],
                store.now_seconds(),
            ))
    finally:
        conn.close()

    environment.setenv(
        "REQUIRE_VERIFIED_EMAIL", "1"
    )

    result = accounts.login_customer(
        AGENCY, EMAIL, PASSWORD
    )

    assert result["status"] == "authenticated"
    assert result["customer_token"]


# TEST 9 - FAILURE WINDOW RESETS

def test_failure_window_resets(environment):

    protection.record_login_failure(
        AGENCY, EMAIL
    )

    conn = store.get_connection()

    try:
        with conn:
            conn.execute("""
                UPDATE customer_login_attempts
                SET window_started = ?
                WHERE agency_id = ?
            """, (
                store.now_seconds()
                - protection.WINDOW_SECONDS - 1,
                AGENCY,
            ))
    finally:
        conn.close()

    protection.record_login_failure(
        AGENCY, EMAIL
    )

    status = protection.login_status(
        AGENCY, EMAIL
    )

    assert status["failures"] == 1
