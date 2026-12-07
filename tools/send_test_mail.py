"""Schickt eine Test-E-Mail an den SMTP-Empfänger des Mail-Adapters.

Beispiele:
  python tools/send_test_mail.py ORD-2026-118932            # zulässige Bestellung
  python tools/send_test_mail.py ORD-2026-118000            # Rückgabefrist abgelaufen
  python tools/send_test_mail.py ORD-9999-0001              # unbekannte Bestellung
Optional: --host localhost --port 2525 --from ich@example.com
"""
import argparse
import smtplib
from email.message import EmailMessage

ap = argparse.ArgumentParser()
ap.add_argument("order")
ap.add_argument("--host", default="localhost")
ap.add_argument("--port", type=int, default=2525)
ap.add_argument("--from", dest="sender", default="kunde@example.com")
a = ap.parse_args()

msg = EmailMessage()
msg["From"] = a.sender
msg["To"] = "retouren@shopeasy.example"
msg["Subject"] = f"Retoure zu Bestellung {a.order}"
msg.set_content(f"Guten Tag, ich möchte den Artikel aus Bestellung {a.order} zurückgeben. Er passt nicht.")
with smtplib.SMTP(a.host, a.port) as smtp:
    print(smtp.send_message(msg) or "Mail gesendet")
