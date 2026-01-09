#!/usr/bin/env python3
"""
Flask webhook for WhatsApp.

- Verifies webhook (GET /webhook)
- Receives events (POST /webhook)
- When a user replies (text or button), calls process_inbound(phone, text)
"""

import os
import json
from flask import Flask, request

from scripts.process_inbound import process_inbound

app = Flask(__name__)

# Use the same verify token you configured in Meta
VERIFY_TOKEN = os.getenv("WA_VERIFY_TOKEN", "test-token")


@app.route("/", methods=["GET"])
def index():
    return "WhatsApp Reading Bot webhook is running!", 200


@app.route("/webhook", methods=["GET", "POST"])
def webhook():
    """
    - GET: used by Meta to verify the webhook, and by you in the browser.
    - POST: used by WhatsApp to deliver messages.
    """
    # -------------------- GET: VERIFICATION / HEALTH --------------------
    if request.method == "GET":
        mode = request.args.get("hub.mode")
        token = request.args.get("hub.verify_token")
        challenge = request.args.get("hub.challenge")

        # Meta verification call
        if mode == "subscribe" and token == VERIFY_TOKEN and challenge:
            print("[WEBHOOK] Verification successful")
            return challenge, 200

        # Normal browser visit (no hub parameters)
        return "📨 WhatsApp webhook endpoint is online.", 200

    # -------------------- POST: INBOUND MESSAGES ------------------------
    data = request.get_json(force=True, silent=True) or {}
    print("[INBOUND]", json.dumps(data, indent=2))

    # Walk through the structure Meta sends
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})

            # We're only interested in actual messages from users
            for msg in value.get("messages", []):
                from_phone = msg.get("from")
                msg_type = msg.get("type")
                text = ""

                # Regular text messages
                if msg_type == "text":
                    text = msg.get("text", {}).get("body", "")

                # Button replies (template quick-reply buttons YES / NO)
                elif msg_type == "button":
                    btn = msg.get("button", {}) or {}
                    text = btn.get("payload") or btn.get("text", "")

                # Interactive messages (list / interactive buttons)
                elif msg_type == "interactive":
                    interactive = msg.get("interactive", {}) or {}
                    itype = interactive.get("type")
                    if itype == "button_reply":
                        br = interactive.get("button_reply", {}) or {}
                        text = br.get("id") or br.get("title", "")
                    elif itype == "list_reply":
                        lr = interactive.get("list_reply", {}) or {}
                        text = lr.get("id") or lr.get("title", "")

                if not from_phone or not text:
                    continue

                try:
                    # Important call into your business logic
                    process_inbound(from_phone, text)
                except Exception as e:
                    # Don’t let one bad message kill the whole webhook
                    print("[WEBHOOK] Error in process_inbound:", repr(e))

    return "EVENT_RECEIVED", 200


if __name__ == "__main__":
    # Listen on all interfaces, same port 8080 you already use
    app.run(host="0.0.0.0", port=8080)

