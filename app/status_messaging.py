"""RabbitMQ publisher/consumer topology for return-status events."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import pika

from app import storage

AMQP_URL = os.getenv("AMQP_URL", "amqp://guest:guest@localhost:5672/%2F")
EXCHANGE = "returns.events"
ROUTING_KEY = "return.status.updated"
QUEUE = "returns.status.consumer"
DLX_EXCHANGE = "returns.dead-letter"
DLQ = "returns.status.dlq"
DLQ_ROUTING_KEY = "return.status.failed"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def connect() -> pika.BlockingConnection:
    params = pika.URLParameters(AMQP_URL)
    params.heartbeat = 30
    params.blocked_connection_timeout = 5
    params.connection_attempts = 3
    params.retry_delay = 1
    return pika.BlockingConnection(params)


def declare_topology(channel: pika.adapters.blocking_connection.BlockingChannel) -> None:
    channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    channel.exchange_declare(exchange=DLX_EXCHANGE, exchange_type="direct", durable=True)
    channel.queue_declare(
        queue=QUEUE,
        durable=True,
        arguments={"x-dead-letter-exchange": DLX_EXCHANGE, "x-dead-letter-routing-key": DLQ_ROUTING_KEY},
    )
    channel.queue_bind(exchange=EXCHANGE, queue=QUEUE, routing_key=ROUTING_KEY)
    channel.queue_declare(queue=DLQ, durable=True)
    channel.queue_bind(exchange=DLX_EXCHANGE, queue=DLQ, routing_key=DLQ_ROUTING_KEY)


def build_event(return_id: str, new_status: str, reason: str, source: str) -> dict[str, Any]:
    record = storage.get_return(return_id)
    if record is None:
        raise KeyError(f"Retouren-ID nicht gefunden: {return_id}")
    previous_status = record["status"]
    new_status = new_status.upper()
    if not storage.can_transition(previous_status, new_status):
        raise storage.InvalidStatusTransition(f"Ungültiger Statusübergang: {previous_status} -> {new_status}")
    return {
        "eventId": str(uuid4()),
        "eventType": "ReturnStatusUpdated",
        "returnId": return_id,
        "orderId": record["order_id"],
        "previousStatus": previous_status,
        "status": new_status,
        "reason": reason,
        "source": source,
        "occurredAt": utc_now(),
    }


def publish_event(event: dict[str, Any]) -> None:
    connection = connect()
    try:
        channel = connection.channel()
        declare_topology(channel)
        channel.confirm_delivery()
        channel.basic_publish(
            exchange=EXCHANGE,
            routing_key=ROUTING_KEY,
            body=json.dumps(event, ensure_ascii=False).encode("utf-8"),
            properties=pika.BasicProperties(
                content_type="application/json",
                delivery_mode=2,  # AMQP persistent delivery mode
                message_id=event["eventId"],
                type=event["eventType"],
                timestamp=int(datetime.now(timezone.utc).timestamp()),
            ),
            mandatory=True,
        )
    finally:
        if connection.is_open:
            connection.close()
