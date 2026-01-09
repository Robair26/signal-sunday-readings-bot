import os, requests

API_BASE = os.environ.get("SIGNAL_API_BASE", "http://localhost:8081")
SENDER = os.environ.get("SIGNAL_SENDER", "").strip()

def send_text(to_number: str, message: str):
    assert SENDER, "Set SIGNAL_SENDER env var to your linked or bot number"
    url = f"{API_BASE}/v2/send"
    payload = {"number": SENDER, "recipients": [to_number], "message": message}
    r = requests.post(url, json=payload, timeout=20)
    return r.status_code, r.text

def receive_once(timeout_ms=1000):
    """Poll once for inbound messages (if you didn't set a webhook)."""
    assert SENDER, "Set SIGNAL_SENDER env var to your linked or bot number"
    url = f"{API_BASE}/v1/receive/{SENDER}?timeout={timeout_ms}"
    r = requests.get(url, timeout=30)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, r.text
