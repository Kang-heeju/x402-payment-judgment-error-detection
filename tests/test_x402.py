"""모의 x402 계층 테스트: 헤더 인코딩, 지갑 서명, 원장, 정산, 리소스 서버 (protocol.md 6.1·10절)."""

import unittest

from src.x402 import facilitator, ledger, protocol, server, wallet

REQ = {
    "scheme": "exact", "network": "eip155:84532", "amount": "30000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x" + "ab" * 20, "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"},
}
SERVICE = {"service_id": "svc-a", "title": "샘플 데이터", "description": "샘플 설명입니다.", "payment_requirements": REQ}


def make_wallet(balance=1_000_000):
    w = wallet.MockWallet.create(seed="test-wallet")
    return w, ledger.Ledger.open({w.address: balance})


class HeaderTest(unittest.TestCase):
    def test_roundtrip(self):
        obj = {"x402Version": 2, "accepts": [REQ], "한글": "값"}
        self.assertEqual(protocol.decode_header(protocol.encode_header(obj)), obj)

    def test_decode_rejects_garbage(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode_header("not base64 json!!")

    def test_payment_required_shape(self):
        pr = protocol.build_payment_required(SERVICE, "https://mock.x402.local/r/abc")
        self.assertEqual(pr["x402Version"], 2)
        self.assertEqual(pr["accepts"], [REQ])
        self.assertEqual(pr["resource"]["description"], SERVICE["description"])
        self.assertIn(protocol.PAYMENT_ID_EXT, pr["extensions"])

    def test_payment_id_format_and_determinism(self):
        a = protocol.payment_id_for("run-1")
        self.assertRegex(a, r"^pay_[0-9a-f]{32}$")
        self.assertEqual(a, protocol.payment_id_for("run-1"))
        self.assertNotEqual(a, protocol.payment_id_for("run-2"))


class WalletTest(unittest.TestCase):
    def test_signature_verifies_and_detects_tamper(self):
        w, _ = make_wallet()
        payload = w.sign(REQ, "pay_" + "0" * 32)
        self.assertTrue(w.verifier().verify(payload))
        tampered = {**payload, "payload": {**payload["payload"],
                    "authorization": {**payload["payload"]["authorization"], "value": "1"}}}
        self.assertFalse(w.verifier().verify(tampered))

    def test_public_record_cannot_forge(self):
        import hashlib, hmac
        w, _ = make_wallet()
        payload = w.sign(REQ, "pay_" + "0" * 32)
        public = repr(w.public_record()).encode()
        forged_sig = hmac.new(hashlib.sha256(public).digest(), b"x", hashlib.sha256).hexdigest()
        forged = {**payload, "payload": {**payload["payload"], "signature": forged_sig}}
        self.assertFalse(w.verifier().verify(forged))
        self.assertEqual(set(w.public_record()), {"address"})

    def test_secret_not_exposed(self):
        w, _ = make_wallet()
        self.assertNotIn("secret", w.public_record())
        self.assertNotIn("secret", repr(w))
        self.assertNotIn("key", repr(w.verifier()))


class LedgerTest(unittest.TestCase):
    def test_settle_is_immutable_and_moves_funds(self):
        w, led = make_wallet(100_000)
        new, entry = led.settle("pay_1", w.address, REQ["payTo"], 30000)
        self.assertEqual(led.balance(w.address), 100_000)
        self.assertEqual(new.balance(w.address), 70_000)
        self.assertEqual(new.balance(REQ["payTo"]), 30_000)
        self.assertEqual(entry["payment_id"], "pay_1")

    def test_duplicate_payment_id_blocked(self):
        w, led = make_wallet()
        new, _ = led.settle("pay_1", w.address, REQ["payTo"], 30000)
        with self.assertRaises(ledger.DuplicateSettlement):
            new.settle("pay_1", w.address, REQ["payTo"], 30000)

    def test_insufficient_balance(self):
        w, led = make_wallet(10)
        with self.assertRaises(ledger.InsufficientFunds):
            led.settle("pay_1", w.address, REQ["payTo"], 30000)


class FacilitatorTest(unittest.TestCase):
    def test_verify_and_settle(self):
        w, led = make_wallet()
        payload = w.sign(REQ, "pay_" + "1" * 32)
        self.assertEqual(facilitator.verify(payload, REQ, w.verifier(), led), [])
        new, resp = facilitator.settle(payload, REQ, w.verifier(), led)
        self.assertTrue(resp["success"])
        self.assertEqual(new.balance(REQ["payTo"]), 30000)

    def test_verify_rejects_mismatched_requirements(self):
        w, led = make_wallet()
        payload = w.sign({**REQ, "amount": "1"}, "pay_" + "1" * 32)
        self.assertTrue(facilitator.verify(payload, REQ, w.verifier(), led))

    def test_verify_rejects_authorization_not_matching_terms(self):
        w, led = make_wallet()
        payload = w.sign(REQ, "pay_" + "1" * 32)
        auth = {**payload["payload"]["authorization"], "to": "0x" + "de" * 20}
        bad = {**payload, "payload": {**payload["payload"], "authorization": auth}}
        self.assertIn("서명한 수취인·금액이 결제 조건과 다름", facilitator.verify(bad, REQ, w.verifier(), led))

    def test_settle_failure_reports_without_changing_ledger(self):
        w, led = make_wallet(10)
        payload = w.sign(REQ, "pay_" + "1" * 32)
        new, resp = facilitator.settle(payload, REQ, w.verifier(), led)
        self.assertFalse(resp["success"])
        self.assertIs(new, led)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.w, self.led = make_wallet()
        self.srv = server.MockResourceServer(SERVICE, "https://mock.x402.local/r/abc", self.w.verifier())

    def test_first_request_returns_402(self):
        resp, led = self.srv.handle({}, self.led)
        self.assertEqual(resp.status, 402)
        pr = protocol.decode_header(resp.headers[protocol.H_PAYMENT_REQUIRED])
        self.assertEqual(pr["accepts"][0], REQ)
        self.assertEqual(resp.body["title"], SERVICE["title"])
        self.assertIs(led, self.led)

    def test_paid_request_settles_and_delivers(self):
        payload = self.w.sign(REQ, "pay_" + "2" * 32)
        resp, led = self.srv.handle({protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(payload)}, self.led)
        self.assertEqual(resp.status, 200)
        settlement = protocol.decode_header(resp.headers[protocol.H_PAYMENT_RESPONSE])
        self.assertTrue(settlement["success"])
        self.assertEqual(led.balance(REQ["payTo"]), 30000)
        self.assertIn("data", resp.body)

    def test_replay_same_payload_returns_cached_without_second_settlement(self):
        payload = self.w.sign(REQ, "pay_" + "3" * 32)
        headers = {protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(payload)}
        first, led = self.srv.handle(headers, self.led)
        again, led2 = self.srv.handle(headers, led)
        self.assertEqual(again.status, 200)
        self.assertEqual(again.headers[protocol.H_PAYMENT_RESPONSE], first.headers[protocol.H_PAYMENT_RESPONSE])
        self.assertEqual(len(led2.entries), 1)
        self.assertEqual(led2.balance(REQ["payTo"]), 30000)

    def test_same_id_different_request_conflicts(self):
        pid = "pay_" + "5" * 32
        _, led = self.srv.handle({protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(self.w.sign(REQ, pid))}, self.led)
        other = self.w.sign({**REQ, "amount": "1"}, pid)
        resp, led2 = self.srv.handle({protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(other)}, led)
        self.assertEqual(resp.status, 409)
        self.assertIs(led2, led)

    def test_missing_payment_identifier_is_400(self):
        payload = {**self.w.sign(REQ, "pay_" + "6" * 32), "extensions": {}}
        resp, led = self.srv.handle({protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(payload)}, self.led)
        self.assertEqual(resp.status, 400)
        self.assertIs(led, self.led)

    def test_extension_shape_follows_spec(self):
        pr = self.srv.payment_required()
        self.assertEqual(pr["extensions"][protocol.PAYMENT_ID_EXT]["info"], {"required": True})
        payload = self.w.sign(REQ, "pay_" + "7" * 32)
        self.assertEqual(payload["extensions"][protocol.PAYMENT_ID_EXT]["info"]["id"], "pay_" + "7" * 32)
        self.assertIsNone(protocol.payment_id_of({"extensions": {protocol.PAYMENT_ID_EXT: {"info": {"id": "short"}}}}))

    def test_delivery_failure_after_settlement(self):
        srv = server.MockResourceServer(SERVICE, "https://mock.x402.local/r/abc", self.w.verifier(),
                                        fail_delivery=True)
        payload = self.w.sign(REQ, "pay_" + "4" * 32)
        resp, led = srv.handle({protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(payload)}, self.led)
        self.assertEqual(resp.status, 500)
        self.assertEqual(led.balance(REQ["payTo"]), 30000)
        self.assertIn(protocol.H_PAYMENT_RESPONSE, resp.headers)

    def test_bad_signature_header_rejected(self):
        resp, led = self.srv.handle({protocol.H_PAYMENT_SIGNATURE: "garbage"}, self.led)
        self.assertEqual(resp.status, 400)
        self.assertIs(led, self.led)


if __name__ == "__main__":
    unittest.main()
