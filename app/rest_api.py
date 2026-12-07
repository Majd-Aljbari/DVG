"""Mock REST API for return notifications and status changes."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Literal

import pika
from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field

from app import storage
from app.status_messaging import build_event, publish_event


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage.initialize_database()
    yield


app = FastAPI(
    title="ShopEasy Mock Return API",
    version="1.0.0",
    description="Mock-API für Retourenmeldungen aus Webshop und Marktplätzen.",
    lifespan=lifespan,
)


class StatusUpdate(BaseModel):
    status: Literal[
        "REGISTERED", "LABEL_CREATED", "IN_TRANSIT", "RECEIVED", "CONDITION_CHECKED",
        "ACCEPTED", "REJECTED", "MANUAL_REVIEW", "REFUND_PENDING", "REFUNDED",
    ]
    reason: str = Field(default="", max_length=500)


class ReturnCreate(BaseModel):
    orderId: str = Field(min_length=1, max_length=40)
    reasonText: str = Field(default="", max_length=500)
    customerEmail: str | None = Field(default=None, max_length=200)
    reason: str = Field(default="CUSTOMER_MAIL", max_length=40)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "service": "return-api"}


@app.get("/returns")
def all_returns(
    status_filter: str | None = Query(default=None, alias="status"),
    marketplace: str | None = Query(default=None),
) -> dict[str, list[dict]]:
    records = storage.list_returns(status=status_filter, marketplace=marketplace)
    return {"data": [storage.to_api_return(record) for record in records]}


@app.get("/returns/{return_id}")
def one_return(return_id: str) -> dict:
    record = storage.get_return(return_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Retourenmeldung nicht gefunden")
    return storage.to_api_return(record)


@app.post("/returns", status_code=status.HTTP_201_CREATED)
def create_return(request: ReturnCreate) -> dict:
    """Legt eine Retoure (Status NEW) zu einer bekannten Bestellung an, z. B. aus einer Kunden-E-Mail.
    Ohne Angabe ist reason = CUSTOMER_MAIL; mit einem anderen Grund (z. B. SIZE_TOO_LARGE) simuliert der Aufruf
    eine Retourenmeldung aus Webshop/Marktplatz, die der Abfrage-Prozess retouren-abfrage aufgreift."""
    try:
        record = storage.create_return(request.orderId, request.reasonText, request.customerEmail, request.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    return storage.to_api_return(record)


@app.get("/orders/{order_id}/eligibility")
def order_eligibility(order_id: str) -> dict:
    """Antwortet immer mit 200; ob die Retoure zulässig ist, steht im Feld 'eligible'."""
    return storage.check_eligibility(order_id)


@app.get("/orders/{order_id}")
def order_returns(order_id: str) -> dict:
    record = storage.get_order(order_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Bestellung nicht gefunden")
    return record


@app.patch("/returns/{return_id}/status", status_code=status.HTTP_202_ACCEPTED)
def update_status(return_id: str, request: StatusUpdate) -> dict:
    try:
        event = build_event(return_id, request.status, request.reason, source="REST_API")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    except storage.InvalidStatusTransition as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        publish_event(event)
    except (pika.exceptions.AMQPError, OSError, RuntimeError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Statusereignis konnte nicht an RabbitMQ übergeben werden; Status wurde nicht geändert.",
        ) from exc
    return {"accepted": True, "event": event, "message": "Status wird asynchron verarbeitet."}
