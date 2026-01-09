# whatsapp.py
import os, requests
from dotenv import load_dotenv
load_dotenv()

GRAPH = "https://graph.facebook.com/v21.0"
PHONE_ID = os.getenv("WA_PHONE_ID")
TOKEN    = os.getenv("EAAT") or os.getenv("WA_TOKEN")  # support either name

def send_template(to_e164: str, template: str, lang="en", components=None):
    """Send a WhatsApp template message. `to_e164` must include country code, e.g. +13105551234."""
    url = f"{GRAPH}/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {TOKEN}"}
    payload = {
        "messaging_product": "whatsapp",
        "to": to_e164,
        "type": "template",
        "template": {
            "name": template,
            "language": {"code": lang},
        },
    }
    if components:
        payload["template"]["components"] = components

    r = requests.post(url, json=payload, headers=headers, timeout=30)
    r.raise_for_status()
    return r.json()

