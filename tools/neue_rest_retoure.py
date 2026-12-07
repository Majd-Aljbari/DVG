"""Legt eine neue Retourenmeldung im REST-Service an, so als käme sie aus Webshop/Marktplatz.
Der Abfrage-Prozess "retouren-abfrage" findet sie bei der nächsten Abfrage und startet dafür
eine eigene Bearbeitungsinstanz von "retourenprozess".

Beispiele:
  python tools/neue_rest_retoure.py ORD-2026-118933            # Frist ok (Amazon, Strickpullover)
  python tools/neue_rest_retoure.py ORD-2026-118934            # Frist ok (Webshop, Sneaker)
  python tools/neue_rest_retoure.py ORD-2026-118000            # Rückgabefrist abgelaufen
Optional: --grund SIZE_TOO_LARGE --text "Zu groß" --api http://localhost:8000
"""
import argparse
import json
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("order")
ap.add_argument("--grund", default="SIZE_TOO_LARGE")
ap.add_argument("--text", default="Artikel passt nicht")
ap.add_argument("--api", default="http://localhost:8000")
a = ap.parse_args()

body = json.dumps({"orderId": a.order, "reasonText": a.text, "reason": a.grund}).encode()
req = urllib.request.Request(f"{a.api}/returns", data=body, method="POST", headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req) as res:
    data = json.load(res)
print(f"Neue Retoure {data['returnId']} ({data['marketplace']}, Status {data['status']}) angelegt.")
print("Der Abfrage-Prozess startet sie bei der nächsten Abfrage (spätestens nach 30 Sekunden).")
