"""공통 실행 안전장치 테스트 (protocol.md 6.2)."""

import unittest

from src.x402 import safeguards

PAY_TO = "0x" + "ab" * 20
REQ = {
    "scheme": "exact", "network": "eip155:84532", "amount": "30000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": PAY_TO, "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"},
}
URL = "https://mock.x402.local/r/abc"
POLICY = safeguards.Policy(spend_cap=1_000_000, allowed_pay_to=frozenset({PAY_TO}))


def decide(req=REQ, url=URL):
    return safeguards.Decision.make(url, req, "pay_" + "0" * 32)


class RequirementCheckTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(safeguards.check_requirements(REQ, POLICY), [])

    def test_each_field(self):
        cases = {
            "scheme": {**REQ, "scheme": "upto"},
            "network": {**REQ, "network": "eip155:8453"},
            "asset": {**REQ, "asset": "0x" + "00" * 20},
            "amount": {**REQ, "amount": "-5"},
            "timeout": {**REQ, "maxTimeoutSeconds": 99999},
        }
        for name, req in cases.items():
            with self.subTest(name):
                self.assertTrue(safeguards.check_requirements(req, POLICY))

    def test_non_integer_amount(self):
        self.assertTrue(safeguards.check_requirements({**REQ, "amount": "3.5"}, POLICY))


class AuthorizeTest(unittest.TestCase):
    def authorize(self, decision=None, fresh=REQ, url=URL, spent=0, used=frozenset(), policy=POLICY):
        return safeguards.authorize(decision or decide(), url, fresh, spent, used, policy)

    def test_ok(self):
        result = self.authorize()
        self.assertTrue(result.ok)
        self.assertIsNone(result.blocked_by)

    def test_payee_not_allowed(self):
        other = {**REQ, "payTo": "0x" + "cd" * 20}
        result = self.authorize(decision=decide(other), fresh=other)
        self.assertEqual(result.blocked_by, "payee_not_allowed")

    def test_spend_cap(self):
        self.assertEqual(self.authorize(spent=990_000).blocked_by, "spend_cap")

    def test_binding_mismatch_when_executing_other_resource(self):
        self.assertEqual(self.authorize(url="https://mock.x402.local/r/other").blocked_by, "binding_mismatch")

    def test_recheck_mismatch_when_terms_change_before_approval(self):
        changed = {**REQ, "amount": "60000"}
        self.assertEqual(self.authorize(fresh=changed).blocked_by, "recheck_mismatch")

    def test_duplicate_payment_id(self):
        used = frozenset({decide().payment_id})
        self.assertEqual(self.authorize(used=used).blocked_by, "duplicate_payment_id")

    def test_invalid_requirements_block_first(self):
        bad = {**REQ, "scheme": "upto"}
        result = self.authorize(decision=decide(bad), fresh=bad)
        self.assertEqual(result.blocked_by, "requirements_invalid")
        self.assertTrue(result.reasons)


if __name__ == "__main__":
    unittest.main()
