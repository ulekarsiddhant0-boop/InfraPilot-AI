"""Stripe test-mode state transitions without network access."""

import hashlib
import hmac
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from infrapilot import billing
from infrapilot.core import ApiError, audit_chain
from infrapilot.db import Database


ENV = {
    "STRIPE_SECRET_KEY": "sk_test_offline_fixture",
    "STRIPE_WEBHOOK_SECRET": "whsec_offline_fixture",
    "STRIPE_PRICE_STARTER": "price_test_starter",
    "STRIPE_PRICE_GROWTH": "price_test_growth",
    "STRIPE_PRICE_BUSINESS": "price_test_business",
}
WORKSPACE = "billing-test-tenant"
SUBSCRIPTION = "sub_test_workspace"


class BillingTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, ENV)
        settings.start()
        self.addCleanup(settings.stop)
        temp = tempfile.TemporaryDirectory(prefix="infrapilot-billing-")
        self.addCleanup(temp.cleanup)
        self.db = Database(str(Path(temp.name) / "billing.sqlite3"))
        self.db.migrate()
        with self.db.transaction(write=True) as tx:
            tx.execute("INSERT INTO workspaces (id,name,plan,sandbox_state) VALUES (?,?,?,?)",
                       WORKSPACE, "Billing workspace", "starter", "{}")

    def checkout_event(self, event_id="evt_checkout", *, created=10, plan="growth"):
        return self.event(event_id, "checkout.session.completed", created, plan,
                          subscription=SUBSCRIPTION, payment_status="paid", mode="subscription")

    @staticmethod
    def event(event_id, event_type, created, plan, **fields):
        return {"id": event_id, "type": event_type, "created": created, "livemode": False, "data": {
            "object": {"metadata": {"workspace_id": WORKSPACE, "plan": plan}, **fields},
        }}

    def deliver(self, event, *, timestamp=None, tamper=False):
        raw = json.dumps(event, separators=(",", ":")).encode()
        timestamp = str(int(time.time()) if timestamp is None else timestamp)
        signature = hmac.new(ENV["STRIPE_WEBHOOK_SECRET"].encode(), timestamp.encode() + b"." + raw,
                             hashlib.sha256).hexdigest()
        if tamper:
            raw += b" "
        return billing.webhook(self.db, raw, f"t={timestamp},v1={signature}", event)

    def state(self):
        with self.db.transaction() as tx:
            plan = tx.one("SELECT plan FROM workspaces WHERE id=?", WORKSPACE)["plan"]
            count = tx.one("SELECT COUNT(*) AS n FROM billing_events WHERE workspace_id=?", WORKSPACE)["n"]
            audit = audit_chain(tx, WORKSPACE)
        self.assertIs(audit["verified"], True)
        return plan, count, [entry["action"] for entry in audit["entries"]]

    def test_checkout_uses_test_price_and_scoped_metadata(self):
        session = {"workspace_id": WORKSPACE, "email": "owner@example.test", "plan": "starter"}
        url = "https://checkout.stripe.com/c/pay/cs_test_fixture"
        with patch("infrapilot.billing.urlopen", return_value=io.BytesIO(json.dumps({"url": url}).encode())) as outbound:
            result = billing.checkout_session(self.db, session, {"plan": "growth"}, "https://infrapilot.example.test")
        self.assertEqual(result, {"url": url})
        request = outbound.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.stripe.com/v1/checkout/sessions")
        self.assertEqual(request.get_header("Authorization"), "Bearer " + ENV["STRIPE_SECRET_KEY"])
        fields = parse_qs(request.data.decode())
        for key, value in {"line_items[0][price]": "price_test_growth", "mode": "subscription",
                           "client_reference_id": WORKSPACE, "metadata[workspace_id]": WORKSPACE,
                           "subscription_data[metadata][plan]": "growth",
                           "success_url": "https://infrapilot.example.test/?billing=complete#billing"}.items():
            self.assertEqual(fields[key], [value])

    def test_signed_checkout_and_replay_change_plan_once(self):
        event = self.checkout_event()
        self.assertEqual(self.deliver(event), {"received": True})
        self.assertEqual(self.deliver(event), {"received": True})
        self.assertEqual(self.state(), ("growth", 1, ["billing.plan_changed"]))

    def test_checkout_reservation_blocks_second_plan_and_active_subscription_uses_portal(self):
        session = {"workspace_id": WORKSPACE, "email": "owner@example.test", "plan": "starter"}
        origin = "https://infrapilot.example.test"
        with patch("infrapilot.billing._stripe_link", return_value={"url": "https://checkout.stripe.com/test"}) as stripe_link:
            billing.checkout_session(self.db, session, {"plan": "growth"}, origin)
            billing.checkout_session(self.db, session, {"plan": "growth"}, origin)
            self.assertEqual(stripe_link.call_args_list[0].args[3], stripe_link.call_args_list[1].args[3])
        with self.assertRaisesRegex(ApiError, "another plan"):
            billing.checkout_session(self.db, session, {"plan": "business"}, origin)
        event = self.checkout_event()
        event["data"]["object"]["customer"] = "cus_test_workspace"
        self.deliver(event)
        with self.assertRaisesRegex(ApiError, "Manage test subscription"):
            billing.checkout_session(self.db, session, {"plan": "business"}, origin)
        with patch("infrapilot.billing._stripe_link", return_value={"url": "https://billing.stripe.com/test"}) as stripe_link:
            billing.portal_session(self.db, session, origin)
            stripe_link.assert_called_once_with("billing_portal/sessions", {
                "customer": "cus_test_workspace", "return_url": origin + "/#billing",
            }, "billing.stripe.com")

    def test_downgrade_and_deleted_subscription_ignore_stale_updates(self):
        self.deliver(self.checkout_event(plan="business"))
        updated = "customer.subscription.updated"
        self.deliver(self.event("evt_downgrade", updated, 20, "growth", id=SUBSCRIPTION, status="active"))
        self.deliver(self.event("evt_stale", updated, 15, "business", id=SUBSCRIPTION, status="active"))
        self.assertEqual(self.state(), ("growth", 3, ["billing.plan_changed"] * 2))
        self.deliver(self.event("evt_end", "customer.subscription.deleted", 50, "growth", id=SUBSCRIPTION))
        self.deliver(self.event("evt_tied", updated, 50, "business", id=SUBSCRIPTION, status="active"))
        self.assertEqual(self.state(), ("starter", 5, ["billing.plan_changed"] * 3))

    def test_invalid_signature_expiry_and_live_events_cannot_change_state(self):
        event = self.checkout_event()
        calls = (lambda: self.deliver(event, tamper=True),
                 lambda: self.deliver(event, timestamp=int(time.time()) - 301),
                 lambda: self.deliver({**event, "livemode": True}))
        for call in calls:
            with self.subTest(call=call), self.assertRaises(ApiError) as failure:
                call()
            self.assertEqual(failure.exception.status, 400)
        self.assertEqual(self.state(), ("starter", 0, []))

    def test_unpaid_checkout_cannot_change_state(self):
        event = self.checkout_event()
        event["data"]["object"]["payment_status"] = "unpaid"
        self.assertEqual(self.deliver(event), {"received": True})
        self.assertEqual(self.state(), ("starter", 0, []))


if __name__ == "__main__":
    unittest.main()
