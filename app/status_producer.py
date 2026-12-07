"""CLI producer for return-status update events."""

from __future__ import annotations

import argparse
import json
import sys

import pika

from app import storage
from app.status_messaging import build_event, publish_event


def main() -> None:
    parser = argparse.ArgumentParser(description="Statusereignis für eine Retoure veröffentlichen")
    parser.add_argument("--return-id", required=True)
    parser.add_argument(
        "--status", required=True,
        choices=[
            "REGISTERED", "LABEL_CREATED", "IN_TRANSIT", "RECEIVED", "CONDITION_CHECKED",
            "ACCEPTED", "REJECTED", "MANUAL_REVIEW", "REFUND_PENDING", "REFUNDED",
        ],
    )
    parser.add_argument("--reason", default="Demo-Statusupdate")
    args = parser.parse_args()
    storage.initialize_database()
    event = build_event(args.return_id, args.status, args.reason, source="CLI_PRODUCER")
    publish_event(event)
    print(json.dumps(event, ensure_ascii=False, indent=2))
    print("Ereignis vom Broker bestätigt; die Statusänderung wird asynchron verarbeitet.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, storage.InvalidStatusTransition, pika.exceptions.AMQPError, OSError, RuntimeError) as exc:
        print(f"Fehler beim Veröffentlichen: {exc}", file=sys.stderr)
        raise SystemExit(1)
