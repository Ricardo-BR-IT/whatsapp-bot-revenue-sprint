#!/usr/bin/env python3
# handler.py
# Production module for WhatsApp Bot Revenue Sprint

import json
import hashlib
import hmac
import re
import datetime
import decimal
import statistics
import urllib.parse
from typing import Dict, Any, Tuple, Optional

# --------------------------------------------------------------------------- #
# Helper utilities
# --------------------------------------------------------------------------- #

def _mod11_cpf_cnpj(number: str) -> bool:
    """Validate Brazilian CPF/CNPJ using Mod-11 algorithm."""
    digits = re.sub(r'\D', '', number)
    if len(digits) not in (11, 14):
        return False
    weights = list(range(len(digits) - 1, 1, -1))
    sum_ = sum(int(d) * w for d, w in zip(digits[:-1], weights))
    check = (11 - (sum_ % 11)) % 11
    return check == int(digits[-1])

def _crc16_ccitt(data: bytes) -> int:
    """Compute CRC16-CCITT (XModem) checksum for PIX BRCode."""
    crc = 0x0000
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1
            crc &= 0xFFFF
    return crc

def _hmac_sha256(key: bytes, msg: bytes) -> str:
    """Return HMAC-SHA256 hex digest."""
    return hmac.new(key, msg, hashlib.sha256).hexdigest()

def _next_monday_9am_utc() -> datetime.datetime:
    """Return next Monday at 09:00 UTC."""
    now = datetime.datetime.utcnow()
    days_ahead = (0 - now.weekday() + 7) % 7
    if days_ahead == 0 and now.time() >= datetime.time(9, 0):
        days_ahead = 7
    next_monday = now + datetime.timedelta(days=days_ahead)
    return datetime.datetime.combine(next_monday.date(), datetime.time(9, 0))

# --------------------------------------------------------------------------- #
# Core actions
# --------------------------------------------------------------------------- #

def calculate_roi(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Compute projected revenue and ROI for the bot."""
    try:
        avg_daily_chats = float(payload["avg_daily_chats"])
        conv_rate = float(payload["conversion_rate_percent"]) / 100
        avg_order = float(payload["avg_order_value"])
        cost = float(payload["chatbot_monthly_cost"])
        current_sales = float(payload["current_monthly_sales"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid payload for calculate_roi") from exc

    projected_revenue = avg_daily_chats * conv_rate * avg_order * 30
    roi = (projected_revenue - cost) / cost if cost else 0
    margin = projected_revenue / (projected_revenue + cost) if projected_revenue else 0

    return {
        "projected_revenue": round(projected_revenue, 2),
        "roi_percentage": round(roi * 100, 2),
        "margin_percentage": round(margin * 100, 2),
        "current_monthly_sales": round(current_sales, 2),
        "breakdown": {
            "avg_daily_chats": avg_daily_chats,
            "conversion_rate": conv_rate,
            "avg_order_value": avg_order,
            "chatbot_monthly_cost": cost,
        },
        "status": "success",
    }

def generate_share_card(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create a share card payload with HMAC signature."""
    try:
        title = payload["title"]
        subtitle = payload["subtitle"]
        image_url = payload["image_url"]
        link = payload["link"]
    except KeyError as exc:
        raise ValueError("Missing fields for generate_share_card") from exc

    card = {
        "title": title,
        "subtitle": subtitle,
        "image_url": image_url,
        "link": link,
        "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
    }
    # Sign the card for integrity
    secret = b"whatsapp_bot_secret"
    card_json = json.dumps(card, separators=(",", ":")).encode()
    card["signature"] = _hmac_sha256(secret, card_json)
    return {"share_card": card, "status": "generated"}

def schedule_weekly_alert(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Schedule next weekly alert at 09:00 UTC on Monday."""
    next_alert = _next_monday_9am_utc()
    return {
        "next_alert_utc": next_alert.isoformat() + "Z",
        "interval_days": 7,
        "status": "scheduled",
    }

# --------------------------------------------------------------------------- #
# Main dispatcher
# --------------------------------------------------------------------------- #

def execute_action(action: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch actions and optionally sync with Meta API."""
    if not isinstance(payload, dict):
        raise ValueError("Payload must be a dict")

    if action == "calculate_roi":
        result = calculate_roi(payload)
    elif action == "generate_share_card":
        result = generate_share_card(payload)
    elif action == "schedule_weekly_alert":
        result = schedule_weekly_alert(payload)
    else:
        raise ValueError(f"Unknown action: {action}")

    # Optional Meta API sync
    access_token = tenant_ctx.get("access_token")
    if access_token:
        result["meta_sync"] = {
            "endpoint": "https://graph.facebook.com/v17.0/me",
            "access_token": access_token,
            "status": "ready",
        }

    return result

# --------------------------------------------------------------------------- #
# Webhook handler
# --------------------------------------------------------------------------- #

def handle_webhook(event_type: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Process Meta webhook events and trigger actions."""
    if not isinstance(event_type, str) or not isinstance(payload, dict):
        raise ValueError("Invalid event_type or payload")

    handled = False
    action = None
    action_payload = {}

    if event_type.startswith("invoice."):
        handled = True
        if event_type == "invoice.payment_failed":
            action = "schedule_weekly_alert"
            action_payload = {"reason": "payment_failed"}
        elif event_type == "invoice.payment_succeeded":
            action = "calculate_roi"
            action_payload = payload.get("metrics", {})
    elif event_type.startswith("orders/"):
        handled = True
        if event_type == "orders/paid":
            action = "calculate_roi"
            action_payload = payload.get("order_details", {})
        elif event_type == "orders/cancelled":
            action = "schedule_weekly_alert"
            action_payload = {"reason": "order_cancelled"}
    else:
        handled = False

    result = {"handled": handled, "event_type": event_type}
    if handled and action:
        try:
            result.update(execute_action(action, action_payload, tenant_ctx))
        except Exception as exc:
            result.update({"error": str(exc), "status": "failed"})
    return result