# test_handler.py
import json
import datetime
import builtins
import pytest

from handler import (
    execute_action,
    handle_webhook,
    calculate_roi,
    generate_share_card,
    schedule_weekly_alert,
    _hmac_sha256,
)


# --------------------------------------------------------------------------- #
# Helper constants
# --------------------------------------------------------------------------- #

SAMPLE_ROI_PAYLOAD = {
    "avg_daily_chats": 120,
    "conversion_rate_percent": 4.5,
    "avg_order_value": 85.0,
    "chatbot_monthly_cost": 49.9,
    "current_monthly_sales": 12000.0,
}

SHARE_CARD_PAYLOAD = {
    "title": "Boost Your Sales",
    "subtitle": "Join our program",
    "image_url": "https://example.com/img.png",
    "link": "https://example.com",
}


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #

def test_calculate_roi_basic():
    """Validate numeric invariants for a typical ROI calculation."""
    result = execute_action("calculate_roi", SAMPLE_ROI_PAYLOAD, {})
    # Expected calculations
    projected = 120 * (4.5 / 100) * 85.0 * 30  # 13_770.0
    roi = (projected - 49.9) / 49.9
    margin = projected / (projected + 49.9)

    assert result["status"] == "success"
    assert result["projected_revenue"] == round(projected, 2)
    assert result["roi_percentage"] == round(roi * 100, 2)
    assert result["margin_percentage"] == round(margin * 100, 2)
    assert result["current_monthly_sales"] == round(12000.0, 2)
    assert result["breakdown"]["avg_daily_chats"] == 120
    assert result["breakdown"]["conversion_rate"] == 0.045
    assert result["breakdown"]["avg_order_value"] == 85.0
    assert result["breakdown"]["chatbot_monthly_cost"] == 49.9


def test_generate_share_card_and_meta_sync():
    """Check HMAC signature generation and optional Meta sync injection."""
    tenant = {"access_token": "FAKE_TOKEN"}
    result = execute_action("generate_share_card", SHARE_CARD_PAYLOAD, tenant)

    assert result["status"] == "generated"
    card = result["share_card"]
    # Verify required fields
    for key in ("title", "subtitle", "image_url", "link", "timestamp", "signature"):
        assert key in card

    # Re‑compute signature independently
    secret = b"whatsapp_bot_secret"
    card_copy = card.copy()
    signature = card_copy.pop("signature")
    card_json = json.dumps(card_copy, separators=(",", ":")).encode()
    expected_sig = _hmac_sha256(secret, card_json)
    assert signature == expected_sig

    # Meta sync should be present because tenant supplied an access token
    meta = result.get("meta_sync")
    assert meta is not None
    assert meta["access_token"] == "FAKE_TOKEN"
    assert meta["endpoint"].endswith("/me")
    assert meta["status"] == "ready"


def test_handle_webhook_invoice_payment_succeeded():
    """Webhook processing should dispatch calculate_roi and return handled=True."""
    payload = {"metrics": SAMPLE_ROI_PAYLOAD}
    result = handle_webhook("invoice.payment_succeeded", payload, {})
    assert result["handled"] is True
    assert result["event_type"] == "invoice.payment_succeeded"
    # The result should contain ROI fields (status, projected_revenue, etc.)
    for key in ("status", "projected_revenue", "roi_percentage", "margin_percentage"):
        assert key in result
    assert result["status"] == "success"


def test_boundary_and_error_cases(monkeypatch):
    """Cover zero/invalid inputs and ensure proper exception handling."""
    # 1. Non‑dict payload to execute_action
    with pytest.raises(ValueError):
        execute_action("calculate_roi", "not a dict", {})

    # 2. Missing required fields in calculate_roi
    with pytest.raises(ValueError):
        execute_action("calculate_roi", {"avg_daily_chats": 10}, {})

    # 3. Unknown action name
    with pytest.raises(ValueError):
        execute_action("unknown_action", {}, {})

    # 4. handle_webhook with unknown event_type
    unknown = handle_webhook("random.event", {}, {})
    assert unknown["handled"] is False
    assert unknown["event_type"] == "random.event"

    # 5. schedule_weekly_alert deterministic output via monkeypatch
    fixed_now = datetime.datetime(2023, 1, 4, 8, 0, 0)  # Wednesday
    class FixedDatetime(datetime.datetime):
        @classmethod
        def utcnow(cls):
            return fixed_now

    monkeypatch.setattr(datetime, "datetime", FixedDatetime)
    result = schedule_weekly_alert({})
    # Next Monday after 2023‑01‑04 is 2023‑01‑09 09:00 UTC
    expected = datetime.datetime(2023, 1, 9, 9, 0, 0).isoformat() + "Z"
    assert result["next_alert_utc"] == expected
    assert result["interval_days"] == 7
    assert result["status"] == "scheduled"