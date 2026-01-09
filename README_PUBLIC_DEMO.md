# Signal Sunday Readings Bot (Public Demo)

This repository is a **sanitized public demo** of an automation tool that:
- assigns Sunday readings / inside service roles,
- stores state in SQLite,
- sends messages via Signal/WhatsApp integrations (depending on your deployment),
- supports scheduling and webhook/admin flows.

**Privacy note:** all real names, phone numbers, credentials, and production databases have been removed. Replace the sample CSVs and `.env` values with your own for private use.

## Quick start (local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit:
- `roster.csv`
- `readers.csv`
- `reading_schedule.cleaned.csv`

## Run (examples)

Generate/Send assignments using the existing scripts (see `scripts/`):

```bash
python scripts/send_all_assignments.py
```

Webhook server (if used in your setup):

```bash
python webhook_server.py
```

## Production
For production deployments, keep your real DB and contacts in a **private** repo or private server.
