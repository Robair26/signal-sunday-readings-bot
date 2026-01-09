# Signal Sunday Readings Bot

Public demo of an automated church readings and service assignment system.

This project demonstrates how to design and operate a real-world automation workflow that assigns weekly church readings, manages rosters and schedules using structured data, and sends reminders and notifications via messaging services. The system is designed to run from the command line and supports webhook-based triggering for remote or scheduled execution.

IMPORTANT: This repository is a sanitized public demo. All real phone numbers, credentials, tokens, and production databases have been intentionally removed to protect privacy and security.

WHY THIS PROJECT MATTERS
This project showcases practical backend and automation engineering skills, including Python-based scheduling logic, CSV-driven configuration, modular messaging architecture (Signal / WhatsApp stubs), webhook listeners for event-based execution, and a CLI-first design suitable for servers, cron jobs, or systemd services. It reflects how a real internal automation tool would be designed, deployed, and maintained.

FEATURES
- Automated weekly assignment scheduling
- CSV-based roster and reading configuration
- Reminder and follow-up notifications
- Command-line execution
- Webhook integration for remote triggering
- Clean separation between business logic, messaging, and data

PROJECT STRUCTURE
scheduler.py handles the core assignment logic.
send_readings_from_csv.py dispatches assignments using CSV data.
send_readings_reminder.py sends reminder notifications.
send_inside.py manages service or inside assignments.
signal_client.py provides a messaging client abstraction.
send_whatsapp.py acts as a WhatsApp messaging stub.
webhook.py processes webhook requests.
webhook_server.py runs the webhook server.
roster.csv contains a sanitized sample roster.
readers.csv contains a sanitized sample readers list.
reading_schedule.cleaned.csv contains sanitized schedule data.
requirements.txt lists Python dependencies.

RUNNING THE DEMO
First install dependencies using:
pip install -r requirements.txt

Run the scheduler with:
python scheduler.py

Send assignments from CSV with:
python send_readings_from_csv.py

Run the webhook server (optional) with:
python webhook_server.py

CUSTOMIZATION
You can replace the sample CSV files with your own sanitized data, extend the messaging clients for additional platforms, integrate the scripts with cron or systemd for scheduled execution, and connect real messaging APIs in a private deployment.

DISCLAIMER
This repository is provided strictly for demonstration and portfolio purposes. Production deployments use private credentials, secure environment variables, live databases, and real phone numbers and messaging endpoints. Those components are intentionally excluded from this public version.

AUTHOR
Robair Farag
Automation, Backend Systems, and Real-World Tooling
