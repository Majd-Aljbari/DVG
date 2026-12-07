"""Small shared SQLite store for the local REST, gRPC and messaging demo."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DATABASE_PATH = os.getenv("DATABASE_PATH", "data/returns.sqlite3")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = Path(DATABASE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    now = utc_now()
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS returns (
                return_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                marketplace TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL,
                reason_text TEXT NOT NULL,
                requested_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                items_json TEXT NOT NULL,
                customer_json TEXT NOT NULL,
                return_label_url TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_returns_order ON returns(order_id);
            CREATE INDEX IF NOT EXISTS idx_returns_status ON returns(status);
            CREATE INDEX IF NOT EXISTS idx_returns_marketplace ON returns(marketplace);
            CREATE TABLE IF NOT EXISTS status_events (
                event_id TEXT PRIMARY KEY,
                return_id TEXT NOT NULL,
                previous_status TEXT NOT NULL,
                new_status TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                marketplace TEXT NOT NULL,
                delivered_at TEXT NOT NULL,
                items_json TEXT NOT NULL,
                customer_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS condition_checks (
                return_id TEXT NOT NULL,
                sku TEXT NOT NULL,
                decision TEXT NOT NULL,
                confidence_score REAL NOT NULL,
                reason TEXT NOT NULL,
                requires_manual_review INTEGER NOT NULL,
                checked_at TEXT NOT NULL,
                PRIMARY KEY(return_id, sku)
            );
            """
        )
        if db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0:
            _seed_orders(db)
        if db.execute("SELECT COUNT(*) FROM returns").fetchone()[0] == 0:
            samples = [
                (
                    "RET-2026-00457", "ORD-2026-118932", "ZALANDO", "NEW",
                    "SIZE_TOO_SMALL", "Passt leider nicht, eine Nummer kleiner bitte.",
                    "2026-09-18T09:14:00Z", now,
                    [{"sku": "SH-BLZ-042-M", "productName": "Blazer Slim Fit", "quantity": 1, "unitPrice": 89.9, "currency": "EUR"}],
                    {"customerId": "CUST-88213", "email": "j.mueller@example.com"}, None,
                ),
                (
                    "RET-2026-00458", "ORD-2026-118933", "AMAZON", "REGISTERED",
                    "DAMAGED", "Artikel weist einen Fleck auf.",
                    "2026-09-19T11:20:00Z", now,
                    [{"sku": "SH-KNT-011-L", "productName": "Strickpullover", "quantity": 1, "unitPrice": 59.9, "currency": "EUR"}],
                    {"customerId": "CUST-88214", "email": "a.schmidt@example.com"}, "https://example.invalid/returns/RET-2026-00458/label",
                ),
                (
                    "RET-2026-00459", "ORD-2026-118934", "WEBSHOP", "IN_TRANSIT",
                    "WRONG_ITEM", "Falsche Größe geliefert.",
                    "2026-09-20T15:05:00Z", now,
                    [{"sku": "SH-SHO-008-38", "productName": "Sneaker Classic", "quantity": 1, "unitPrice": 74.5, "currency": "EUR"}],
                    {"customerId": "CUST-88215", "email": "l.weber@example.com"}, "https://example.invalid/returns/RET-2026-00459/label",
                ),
            ]
            db.executemany(
                """INSERT INTO returns
                   (return_id, order_id, marketplace, status, reason, reason_text,
                    requested_at, updated_at, items_json, customer_json, return_label_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (*row[:8], json.dumps(row[8]), json.dumps(row[9]), row[10])
                    for row in samples
                ],
            )


RETURN_WINDOW_DAYS = int(os.getenv("RETURN_WINDOW_DAYS", "30"))


def _seed_orders(db: sqlite3.Connection) -> None:
    """Demo-Bestellungen (Zustelldatum relativ zu heute, damit die Rückgabefrist stimmt)."""
    from datetime import timedelta

    def delivered(days_ago: int) -> str:
        moment = datetime.now(timezone.utc) - timedelta(days=days_ago)
        return moment.isoformat(timespec="seconds").replace("+00:00", "Z")

    blazer = [{"sku": "SH-BLZ-042-M", "productName": "Blazer Slim Fit", "quantity": 1, "unitPrice": 89.9, "currency": "EUR"}]
    pullover = [{"sku": "SH-KNT-011-L", "productName": "Strickpullover", "quantity": 1, "unitPrice": 59.9, "currency": "EUR"}]
    sneaker = [{"sku": "SH-SHO-008-38", "productName": "Sneaker Classic", "quantity": 1, "unitPrice": 74.5, "currency": "EUR"}]
    mantel = [{"sku": "SH-COA-077-L", "productName": "Wintermantel", "quantity": 1, "unitPrice": 149.0, "currency": "EUR"}]
    rows = [
        ("ORD-2026-118932", "ZALANDO", delivered(8), blazer, {"customerId": "CUST-88213", "email": "j.mueller@example.com"}),
        ("ORD-2026-118933", "AMAZON", delivered(12), pullover, {"customerId": "CUST-88214", "email": "a.schmidt@example.com"}),
        ("ORD-2026-118934", "WEBSHOP", delivered(5), sneaker, {"customerId": "CUST-88215", "email": "l.weber@example.com"}),
        ("ORD-2026-118000", "WEBSHOP", delivered(75), mantel, {"customerId": "CUST-77001", "email": "k.fischer@example.com"}),
    ]
    db.executemany(
        "INSERT INTO orders (order_id, marketplace, delivered_at, items_json, customer_json) VALUES (?, ?, ?, ?, ?)",
        [(o, m, d, json.dumps(i), json.dumps(c)) for o, m, d, i, c in rows],
    )


def get_order_master(order_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["items"] = json.loads(result.pop("items_json"))
    result["customer"] = json.loads(result.pop("customer_json"))
    return result


def check_eligibility(order_id: str) -> dict[str, Any]:
    """Prüft, ob zur Bestellung eine Retoure angenommen werden kann (Rückgabefrist ab Zustellung)."""
    order = get_order_master(order_id.strip().upper())
    if order is None:
        return {"orderId": order_id, "orderKnown": False, "eligible": False,
                "reason": "Die Bestellung ist uns nicht bekannt.", "daysSinceDelivery": None,
                "windowDays": RETURN_WINDOW_DAYS}
    delivered = datetime.fromisoformat(order["delivered_at"].replace("Z", "+00:00"))
    days = (datetime.now(timezone.utc) - delivered).days
    eligible = days <= RETURN_WINDOW_DAYS
    reason = ("Rückgabe innerhalb der Frist möglich." if eligible
              else f"Die Rückgabefrist von {RETURN_WINDOW_DAYS} Tagen ist abgelaufen (Zustellung vor {days} Tagen).")
    return {"orderId": order["order_id"], "orderKnown": True, "eligible": eligible, "reason": reason,
            "daysSinceDelivery": days, "windowDays": RETURN_WINDOW_DAYS}


def create_return(order_id: str, reason_text: str, customer_email: str | None,
                  reason: str = "CUSTOMER_MAIL") -> dict[str, Any]:
    order = get_order_master(order_id.strip().upper())
    if order is None:
        raise KeyError(f"Bestellung nicht gefunden: {order_id}")
    now = utc_now()
    customer = dict(order["customer"])
    if customer_email:
        customer["email"] = customer_email
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute(
            "SELECT MAX(CAST(SUBSTR(return_id, 10) AS INTEGER)) FROM returns WHERE return_id LIKE 'RET-2026-%'"
        ).fetchone()[0] or 0
        return_id = f"RET-2026-{last + 1:05d}"
        db.execute(
            """INSERT INTO returns
               (return_id, order_id, marketplace, status, reason, reason_text,
                requested_at, updated_at, items_json, customer_json, return_label_url)
               VALUES (?, ?, ?, 'NEW', ?, ?, ?, ?, ?, ?, NULL)""",
            (return_id, order["order_id"], order["marketplace"], reason, reason_text, now, now,
             json.dumps(order["items"]), json.dumps(customer)),
        )
    record = get_return(return_id)
    assert record is not None
    return record


def _return_from_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    result = dict(row)
    result["items"] = json.loads(result.pop("items_json"))
    result["customer"] = json.loads(result.pop("customer_json"))
    return result


def to_api_return(record: dict[str, Any]) -> dict[str, Any]:
    """Serialize the internal database row using the camelCase REST contract."""
    return {
        "returnId": record["return_id"],
        "orderId": record["order_id"],
        "marketplace": record["marketplace"],
        "status": record["status"],
        "reason": record["reason"],
        "reasonText": record["reason_text"],
        "requestedAt": record["requested_at"],
        "updatedAt": record["updated_at"],
        "items": record["items"],
        "customer": record["customer"],
        "returnLabelUrl": record["return_label_url"],
    }


def get_return(return_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM returns WHERE return_id = ?", (return_id,)).fetchone()
    return _return_from_row(row)


def list_returns(status: str | None = None, marketplace: str | None = None) -> list[dict[str, Any]]:
    conditions: list[str] = []
    values: list[str] = []
    if status:
        conditions.append("status = ?")
        values.append(status.upper())
    if marketplace:
        conditions.append("marketplace = ?")
        values.append(marketplace.upper())
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    with connect() as db:
        rows = db.execute(f"SELECT * FROM returns{where} ORDER BY requested_at DESC", values).fetchall()
    return [_return_from_row(row) for row in rows if row is not None]


def get_order(order_id: str) -> dict[str, Any] | None:
    with connect() as db:
        rows = db.execute("SELECT * FROM returns WHERE order_id = ? ORDER BY requested_at", (order_id,)).fetchall()
    if not rows:
        return None
    returns = [_return_from_row(row) for row in rows]
    return {"orderId": order_id, "returns": [to_api_return(record) for record in returns if record]}


def save_condition_check(
    return_id: str,
    sku: str,
    decision: str,
    confidence_score: float,
    reason: str,
    requires_manual_review: bool,
    checked_at: str,
) -> None:
    with connect() as db:
        db.execute(
            """INSERT INTO condition_checks
               (return_id, sku, decision, confidence_score, reason, requires_manual_review, checked_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(return_id, sku) DO UPDATE SET
                 decision=excluded.decision,
                 confidence_score=excluded.confidence_score,
                 reason=excluded.reason,
                 requires_manual_review=excluded.requires_manual_review,
                 checked_at=excluded.checked_at""",
            (return_id, sku, decision, confidence_score, reason, int(requires_manual_review), checked_at),
        )


def get_condition_check(return_id: str, sku: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            "SELECT * FROM condition_checks WHERE return_id = ? AND sku = ?", (return_id, sku)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["requires_manual_review"] = bool(result["requires_manual_review"])
    return result


class InvalidStatusTransition(ValueError):
    pass


STATUS_TRANSITIONS: dict[str, set[str]] = {
    "NEW": {"REGISTERED"},
    "REGISTERED": {"LABEL_CREATED"},
    "LABEL_CREATED": {"IN_TRANSIT"},
    "IN_TRANSIT": {"RECEIVED"},
    "RECEIVED": {"CONDITION_CHECKED"},
    "CONDITION_CHECKED": {"ACCEPTED", "REJECTED", "MANUAL_REVIEW"},
    "MANUAL_REVIEW": {"ACCEPTED", "REJECTED"},
    "ACCEPTED": {"REFUND_PENDING"},
    "REFUND_PENDING": {"REFUNDED"},
    "REJECTED": set(),
    "REFUNDED": set(),
}


def can_transition(previous_status: str, new_status: str) -> bool:
    if not isinstance(previous_status, str) or not isinstance(new_status, str):
        return False
    return new_status.upper() in STATUS_TRANSITIONS.get(previous_status.upper(), set())


def apply_status_event(event: dict[str, Any]) -> str:
    """Atomically apply an event; return APPLIED or DUPLICATE, or raise on bad input/state."""
    if not isinstance(event, dict):
        raise ValueError("Statusereignis muss ein JSON-Objekt sein")
    required = {"eventId", "returnId", "previousStatus", "status", "occurredAt"}
    if not required.issubset(event):
        raise ValueError(f"Statusereignis benötigt die Felder: {', '.join(sorted(required))}")
    if any(not isinstance(event[field], str) or not event[field].strip() for field in required):
        raise ValueError("Pflichtfelder des Statusereignisses müssen nicht-leere Zeichenketten sein")
    try:
        datetime.fromisoformat(event["occurredAt"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("occurredAt muss ein ISO-8601-Zeitstempel sein") from exc
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM status_events WHERE event_id = ?", (event["eventId"],)).fetchone():
            return "DUPLICATE"
        row = db.execute(
            "SELECT status FROM returns WHERE return_id = ?", (event["returnId"],)
        ).fetchone()
        if row is None:
            raise ValueError(f"Retouren-ID nicht gefunden: {event['returnId']}")
        actual = row["status"]
        if actual != event["previousStatus"]:
            raise InvalidStatusTransition(
                f"Statuskonflikt: Ereignis erwartet {event['previousStatus']}, aktuell ist {actual}"
            )
        if not can_transition(actual, event["status"]):
            raise InvalidStatusTransition(f"Ungültiger Statusübergang: {actual} -> {event['status']}")
        db.execute(
            "UPDATE returns SET status = ?, updated_at = ? WHERE return_id = ?",
            (event["status"], event["occurredAt"], event["returnId"]),
        )
        db.execute(
            """INSERT INTO status_events
               (event_id, return_id, previous_status, new_status, occurred_at, payload_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (event["eventId"], event["returnId"], actual, event["status"], event["occurredAt"], json.dumps(event)),
        )
    return "APPLIED"
