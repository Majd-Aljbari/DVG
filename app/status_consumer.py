"""Durable RabbitMQ consumer that applies return status events to SQLite."""

from __future__ import annotations

import json
import sqlite3
import time

import pika

from app import storage
from app.status_messaging import QUEUE, connect, declare_topology


def consume() -> None:
    storage.initialize_database()
    while True:
        connection = None
        try:
            connection = connect()
            channel = connection.channel()
            declare_topology(channel)
            channel.basic_qos(prefetch_count=10)

            def handle_message(ch, method, properties, body: bytes) -> None:
                try:
                    event = json.loads(body.decode("utf-8"))
                    result = storage.apply_status_event(event)
                except (ValueError, UnicodeDecodeError, TypeError) as exc:
                    print(f"Ungültiges Ereignis; wird in die DLQ verschoben: {exc}")
                    ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
                except sqlite3.Error as exc:
                    print(f"Datenbankfehler; Nachricht bleibt zur Wiederholung in der Queue: {exc}")
                    ch.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
                else:
                    ch.basic_ack(delivery_tag=method.delivery_tag)
                    print(f"{result}: {event.get('returnId')} -> {event.get('status')}")

            channel.basic_consume(queue=QUEUE, on_message_callback=handle_message, auto_ack=False)
            print(f"Status Consumer wartet auf {QUEUE}")
            channel.start_consuming()
        except KeyboardInterrupt:
            print("Status Consumer wird beendet.")
            return
        except (pika.exceptions.AMQPError, OSError) as exc:
            print(f"RabbitMQ nicht erreichbar; neuer Versuch in 3 Sekunden: {exc}")
            time.sleep(3)
        finally:
            if connection is not None and connection.is_open:
                connection.close()


if __name__ == "__main__":
    consume()
