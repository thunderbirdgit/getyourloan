import os
import unittest
from decimal import Decimal

os.environ.setdefault("DATABASE_URL", "sqlite:///./loan-validation-test.db")
os.environ.setdefault("JWT_SECRET", "test-only-secret-that-is-at-least-32-characters")

from pydantic import ValidationError

from app.loan_service.main import CURRENCIES, LoanApplicationInput


class LoanApplicationInputTests(unittest.TestCase):
    def valid_payload(self, **overrides):
        return {
            "region": "us",
            "full_name": "Jordan Lee",
            "phone": "+1 555 123 4567",
            "amount": "2500.00",
            "purpose": "home_improvement",
            **overrides,
        }

    def test_accepts_maximum_request(self):
        data = LoanApplicationInput(**self.valid_payload(amount="10000.00"))

        self.assertEqual(data.amount, Decimal("10000.00"))

    def test_rejects_amount_over_maximum(self):
        with self.assertRaises(ValidationError):
            LoanApplicationInput(**self.valid_payload(amount="10000.01"))

    def test_rejects_amount_below_minimum(self):
        with self.assertRaises(ValidationError):
            LoanApplicationInput(**self.valid_payload(amount="0.99"))

    def test_rejects_unsupported_country(self):
        with self.assertRaises(ValidationError):
            LoanApplicationInput(**self.valid_payload(region="ca"))

    def test_rejects_invalid_contact_details(self):
        with self.assertRaises(ValidationError):
            LoanApplicationInput(**self.valid_payload(phone="not-a-phone"))

    def test_uses_local_currency_for_each_country(self):
        self.assertEqual(CURRENCIES, {"in": "INR", "us": "USD", "uk": "GBP"})


if __name__ == "__main__":
    unittest.main()
