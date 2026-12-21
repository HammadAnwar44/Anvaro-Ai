"""
ANVARO AI - EMAIL RECIPIENT SECURITY TESTS

Tests:
- Correct agency and customer
- Unverified customer
- Trusted mailbox verification
- Wrong agency
- Revoked customer
- Invalid email
- Future verification timestamp
- Legacy verification rejection
- Demo verification rejection
- Missing verification method rejection

Uses temporary in-memory SQLite.
Does not change real customer data.
Does not send emails.
"""

import sqlite3
import time
import unittest

from app.email_recipient_resolver import resolve_recipient


class RecipientSecurityTests(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row

        self.conn.executescript("""
            CREATE TABLE customer_password_accounts (
                customer_id TEXT PRIMARY KEY,
                agency_id TEXT NOT NULL,
                email_normalized TEXT NOT NULL
            );

            CREATE TABLE agency_demo_customers (
                customer_id TEXT PRIMARY KEY,
                agency_id TEXT NOT NULL,
                revoked_at INTEGER
            );

            CREATE TABLE customer_email_verifications (
                customer_id TEXT PRIMARY KEY,
                verified_at INTEGER NOT NULL,
                verification_method TEXT NOT NULL
            );

            INSERT INTO customer_password_accounts
            VALUES (
                'CUST-TEST001',
                'AGENCY001',
                'test@example.com'
            );

            INSERT INTO agency_demo_customers
            VALUES (
                'CUST-TEST001',
                'AGENCY001',
                NULL
            );
        """)

    def tearDown(self):
        self.conn.close()

    def resolve(self, agency="AGENCY001"):
        return resolve_recipient(
            self.conn,
            agency,
            "CUST-TEST001"
        )

    def test_valid_customer_is_found(self):
        result = self.resolve()
        self.assertTrue(result.found)

    def test_unverified_customer_is_not_verified(self):
        result = self.resolve()
        self.assertFalse(
            result.verification_record_present
        )

    def test_verified_timestamp_is_accepted(self):
        self.conn.execute("""
            INSERT INTO customer_email_verifications
            VALUES (?, ?, ?)
        """, (
            "CUST-TEST001",
            int(time.time()) - 60,
            "mailbox_verified"
        ))

        result = self.resolve()

        self.assertTrue(result.found)
        self.assertTrue(
            result.verification_record_present
        )
        self.assertEqual(
            result.reason,
            "trusted_mailbox_verification"
        )

    def test_wrong_agency_is_rejected(self):
        result = self.resolve("AGENCY999")
        self.assertFalse(result.found)

    def test_revoked_customer_is_rejected(self):
        self.conn.execute("""
            UPDATE agency_demo_customers
            SET revoked_at = ?
            WHERE customer_id = ?
        """, (
            int(time.time()),
            "CUST-TEST001"
        ))

        result = self.resolve()
        self.assertFalse(result.found)

    def test_invalid_email_is_rejected(self):
        self.conn.execute("""
            UPDATE customer_password_accounts
            SET email_normalized = ?
            WHERE customer_id = ?
        """, (
            "invalid-email",
            "CUST-TEST001"
        ))

        result = self.resolve()
        self.assertFalse(result.found)

    def test_future_verification_is_rejected(self):
        self.conn.execute("""
            INSERT INTO customer_email_verifications
            VALUES (?, ?, ?)
        """, (
            "CUST-TEST001",
            int(time.time()) + 86400,
            "mailbox_verified"
        ))

        result = self.resolve()

        self.assertFalse(
            result.verification_record_present
        )
        self.assertEqual(
            result.reason,
            "invalid_verification_timestamp"
        )

    def test_legacy_verification_is_rejected(self):
        self.conn.execute("""
            INSERT INTO customer_email_verifications
            VALUES (?, ?, ?)
        """, (
            "CUST-TEST001",
            int(time.time()) - 60,
            "legacy"
        ))

        result = self.resolve()

        self.assertTrue(result.found)
        self.assertFalse(
            result.verification_record_present
        )
        self.assertEqual(
            result.reason,
            "untrusted_verification_method"
        )

    def test_demo_verification_is_rejected(self):
        self.conn.execute("""
            INSERT INTO customer_email_verifications
            VALUES (?, ?, ?)
        """, (
            "CUST-TEST001",
            int(time.time()) - 60,
            "demo"
        ))

        result = self.resolve()

        self.assertTrue(result.found)
        self.assertFalse(
            result.verification_record_present
        )
        self.assertEqual(
            result.reason,
            "untrusted_verification_method"
        )

    def test_missing_verification_method_is_rejected(self):
        self.conn.executescript("""
            DROP TABLE customer_email_verifications;

            CREATE TABLE customer_email_verifications (
                customer_id TEXT PRIMARY KEY,
                verified_at INTEGER NOT NULL
            );
        """)

        self.conn.execute("""
            INSERT INTO customer_email_verifications
            VALUES (?, ?)
        """, (
            "CUST-TEST001",
            int(time.time()) - 60
        ))

        result = self.resolve()

        self.assertTrue(result.found)
        self.assertFalse(
            result.verification_record_present
        )
        self.assertEqual(
            result.reason,
            "verification_method_missing"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)