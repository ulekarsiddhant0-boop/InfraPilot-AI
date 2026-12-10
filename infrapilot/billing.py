"""Stripe test Checkout integration with verified, replay-safe webhooks."""

import hashlib
import hmac
import json
import os
import time
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from .core import ApiError, PLANS, audit, new_id, now


def _prices():
    return {plan: os.getenv(f"STRIPE_PRICE_{plan.upper()}", "") for plan in PLANS}


def enabled():
    return (os.getenv("STRIPE_SECRET_KEY", "").startswith("sk_test_")
            and os.getenv("STRIPE_WEBHOOK_SECRET", "").startswith("whsec_")
            and all(price.startswith("price_") for price in _prices().values()))


def billing_status(tx, workspace_id):
    return tx.one("SELECT customer_id FROM billing_subscriptions WHERE workspace_id=? AND active=1 LIMIT 1", workspace_id)


def _origin(origin):
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ApiError(503, "Set the application origin to enable Stripe return URLs.")
    return origin


def checkout_session(db, session, data, origin):
    if not enabled():
        raise ApiError(503, "Stripe test billing is unavailable on this server.")
    plan = data.get("plan")
    prices = _prices()
    if not isinstance(plan, str) or plan not in prices:
        raise ApiError(400, "Choose a supported subscription plan.")
    origin = _origin(origin)
    if session["email"].endswith("@sandbox.invalid"):
        raise ApiError(403, "Create an account to try Stripe test Checkout.")
    workspace_id = session["workspace_id"]
    with db.transaction(write=True) as tx:
        workspace = tx.lock_workspace(workspace_id)
        if billing_status(tx, workspace_id):
            raise ApiError(409, "Use Manage test subscription to change or cancel this subscription.")
        if plan == workspace["plan"]:
            raise ApiError(409, "This workspace already uses that plan.")
        current = int(time.time())
        reservation = tx.one("SELECT plan,nonce,expires FROM billing_checkouts WHERE workspace_id=?", workspace_id)
        if reservation and reservation["expires"] > current:
            if reservation["plan"] != plan:
                raise ApiError(409, "A test checkout for another plan is still open. Finish it or let it expire.")
        else:
            reservation = {"plan": plan, "nonce": new_id(), "expires": current + 2700}
            tx.execute("""INSERT INTO billing_checkouts VALUES (?,?,?,?) ON CONFLICT (workspace_id) DO UPDATE SET
                plan=excluded.plan, nonce=excluded.nonce, expires=excluded.expires""", workspace_id, *reservation.values())
    fields = {"mode": "subscription", "line_items[0][price]": prices[plan], "line_items[0][quantity]": 1,
              "customer_email": session["email"], "client_reference_id": workspace_id,
              "expires_at": reservation["expires"],
              "metadata[workspace_id]": workspace_id, "metadata[plan]": plan,
              "subscription_data[metadata][workspace_id]": workspace_id, "subscription_data[metadata][plan]": plan,
              "success_url": origin + "/?billing=complete#billing", "cancel_url": origin + "/#billing"}
    return _stripe_link("checkout/sessions", fields, "checkout.stripe.com", reservation["nonce"])


def portal_session(db, session, origin):
    if not enabled():
        raise ApiError(503, "Stripe test billing is unavailable on this server.")
    origin = _origin(origin)
    with db.transaction() as tx:
        subscription = billing_status(tx, session["workspace_id"])
    if not subscription or not subscription["customer_id"]:
        raise ApiError(409, "A completed test subscription is required to open the billing portal.")
    fields = {"customer": subscription["customer_id"], "return_url": origin + "/#billing"}
    return _stripe_link("billing_portal/sessions", fields, "billing.stripe.com")


def _stripe_link(route, fields, hostname, nonce=None):
    headers = {"Authorization": "Bearer " + os.environ["STRIPE_SECRET_KEY"],
               "Content-Type": "application/x-www-form-urlencoded"}
    if nonce:
        headers["Idempotency-Key"] = "infrapilot-" + nonce
    request = Request("https://api.stripe.com/v1/" + route, data=urlencode(fields).encode(), headers=headers)
    try:
        with urlopen(request, timeout=8) as response:
            result = json.loads(response.read(65_536))
        url = result.get("url", "")
        target = urlsplit(url)
        if target.scheme != "https" or target.netloc != hostname:
            raise ValueError("Unexpected Stripe URL")
        return {"url": url}
    except (ValueError, URLError, OSError) as error:
        raise ApiError(502, "Stripe test billing is temporarily unavailable.") from error


def _verify_signature(raw, header):
    secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    parts = [part.strip().split("=", 1) for part in header.split(",") if "=" in part]
    timestamp = next((value for key, value in parts if key == "t"), "")
    if not secret.startswith("whsec_") or not timestamp.isascii() or not timestamp.isdigit() or len(timestamp) > 12:
        raise ApiError(400, "Missing Stripe webhook verification.")
    if abs(int(time.time()) - int(timestamp)) > 300:
        raise ApiError(400, "The Stripe webhook signature has expired.")
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not any(key == "v1" and value.isascii() and hmac.compare_digest(expected, value) for key, value in parts):
        raise ApiError(400, "The Stripe webhook signature is invalid.")


def webhook(db, raw, header, event):
    _verify_signature(raw, header)
    if event.get("livemode") is not False:
        raise ApiError(400, "Only signed test-mode events are accepted.")
    kind = event.get("type")
    if kind not in ("checkout.session.completed", "customer.subscription.updated", "customer.subscription.deleted"):
        return {"received": True}
    obj = event.get("data", {}).get("object", {})
    metadata = obj.get("metadata", {})
    workspace_id, plan = metadata.get("workspace_id"), metadata.get("plan")
    if kind == "customer.subscription.updated":
        item_prices = {item.get("price", {}).get("id") for item in obj.get("items", {}).get("data", [])}
        plan = next((key for key, price in _prices().items() if price and price in item_prices), plan)
    if not isinstance(workspace_id, str) or not isinstance(plan, str) or plan not in PLANS:
        return {"received": True}
    if kind == "checkout.session.completed":
        if obj.get("payment_status") not in {"paid", "no_payment_required"} or obj.get("mode") != "subscription":
            return {"received": True}
        subscription, active = obj.get("subscription"), True
    else:
        subscription = obj.get("id")
        active = kind != "customer.subscription.deleted" and obj.get("status") in {"active", "trialing"}
    event_id, created = event.get("id"), event.get("created")
    if not isinstance(subscription, str) or not subscription.startswith("sub_") or not isinstance(event_id, str) or type(created) is not int:
        raise ApiError(400, "The Stripe event is incomplete.")
    with db.transaction(write=True) as tx:
        workspace = tx.lock_workspace(workspace_id)
        if not workspace:
            return {"received": True}
        inserted = tx.execute("INSERT INTO billing_events VALUES (?,?,?) ON CONFLICT (id) DO NOTHING", event_id, workspace_id, now())
        if inserted.rowcount:
            customer = obj.get("customer")
            customer = customer if isinstance(customer, str) and customer.startswith("cus_") else None
            tx.execute("""INSERT INTO billing_subscriptions VALUES (?,?,?,?,?,?) ON CONFLICT (subscription_id) DO UPDATE SET
                active=excluded.active, event_created=excluded.event_created, plan=excluded.plan,
                customer_id=coalesce(excluded.customer_id,billing_subscriptions.customer_id)
                WHERE billing_subscriptions.workspace_id=excluded.workspace_id AND
                (billing_subscriptions.event_created<excluded.event_created OR
                 (billing_subscriptions.event_created=excluded.event_created AND excluded.active=0))""",
                subscription, workspace_id, plan, created, int(active), customer)
            newest = tx.one("""SELECT plan FROM billing_subscriptions WHERE workspace_id=? AND active=1
                ORDER BY event_created DESC,subscription_id DESC LIMIT 1""", workspace_id)
            active_plan = newest["plan"] if newest else "starter"
            if active_plan != workspace["plan"]:
                tx.execute("UPDATE workspaces SET plan=? WHERE id=?", active_plan, workspace_id)
                audit(tx, workspace_id, "Stripe test", "billing.plan_changed", f"Workspace plan updated to {active_plan}.")
    return {"received": True}
