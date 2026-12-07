"""Camunda-Job-Worker: ruft den gRPC-ArtikelzustandsPrüfservice aus Sprint 2 auf.

Der Worker holt sich Jobs vom Typ "check-condition" von Camunda (Zeebe-API, gRPC),
ruft CheckCondition am ArticleConditionService auf und liefert die Entscheidung
als Prozessvariablen (decision, decisionReason, ...) an den Workflow zurück.
Ist der Service nicht erreichbar, schlägt der Job fehl; Camunda wiederholt ihn und
legt nach den letzten Versuchen einen Incident an (Fehlerbehandlung im Workflow).
"""

# Hinweis: bewusst KEIN "from __future__ import annotations": pyzeebe erkennt den Parameter
# 'job' nur, wenn die Annotation wirklich die Klasse Job ist (kein String).
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any

import smtplib
from email.message import EmailMessage

import grpc
from pyzeebe import Job, ZeebeClient, ZeebeWorker, create_insecure_channel
from pyzeebe.errors import BusinessError

import article_condition_service_pb2 as pb2
import article_condition_service_pb2_grpc as pb2_grpc

ZEEBE_ADDRESS = os.getenv("ZEEBE_ADDRESS", "host.docker.internal:26500")
CONDITION_SERVICE_TARGET = os.getenv("CONDITION_SERVICE_TARGET", "condition-service:50051")
GRPC_TIMEOUT_SECONDS = float(os.getenv("GRPC_TIMEOUT_SECONDS", "5"))
TASK_TYPE = "check-condition"
PROCESS_ID = os.getenv("PROCESS_ID", "retourenprozess")
SMTP_HOST = os.getenv("SMTP_HOST", "mailpit")
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
MAIL_FROM = os.getenv("MAIL_FROM", SMTP_USER or "retouren@shopeasy.example")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("camunda-worker")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


async def check_condition_via_grpc(
    return_id: str,
    sku: str,
    observed_condition: str,
    tags_present: bool = False,
    original_packaging: bool = False,
    inspector_note: str = "",
    target: str = CONDITION_SERVICE_TARGET,
) -> dict[str, Any]:
    """Ruft CheckCondition auf und gibt die Antwort als Prozessvariablen zurück."""
    try:
        condition = pb2.ObservedCondition.Value(observed_condition)
    except ValueError as exc:
        raise ValueError(f"Unbekannter Zustand '{observed_condition}'") from exc

    request = pb2.ConditionCheckRequest(
        return_id=return_id,
        sku=sku,
        observed_condition=condition,
        tags_present=bool(tags_present),
        original_packaging=bool(original_packaging),
        inspector_note=inspector_note or "",
        inspected_at=utc_now(),
    )
    async with grpc.aio.insecure_channel(target) as channel:
        stub = pb2_grpc.ArticleConditionServiceStub(channel)
        response = await stub.CheckCondition(request, timeout=GRPC_TIMEOUT_SECONDS)

    return {
        "decision": pb2.Decision.Name(response.decision),
        "decisionReason": response.reason,
        "confidenceScore": response.confidence_score,
        "requiresManualReview": response.requires_manual_review,
        "checkedAt": response.checked_at,
    }


def send_mail(to: str, subject: str, text: str) -> None:
    message = EmailMessage()
    message["From"] = MAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
        if SMTP_USER:  # echter Mailserver (z. B. Gmail): verschlüsseln und anmelden
            smtp.starttls()
            smtp.login(SMTP_USER, SMTP_PASSWORD)
        smtp.send_message(message)


async def main() -> None:
    channel = create_insecure_channel(grpc_address=ZEEBE_ADDRESS)
    worker = ZeebeWorker(channel)

    @worker.task(
        task_type=TASK_TYPE,
        timeout_ms=30000,
        variables_to_fetch=["returnId", "sku", "observedCondition", "tagsPresent", "originalPackaging", "inspectorNote"],
    )
    async def check_condition(
        returnId: str,
        sku: str,
        observedCondition: str,
        job: Job,
        tagsPresent: bool = False,
        originalPackaging: bool = False,
        inspectorNote: str = "",
    ) -> dict[str, Any]:
        log.info("Job %s: %s (%s) Zustand=%s", TASK_TYPE, returnId, sku, observedCondition)
        try:
            result = await check_condition_via_grpc(
                returnId, sku, observedCondition, tagsPresent, originalPackaging, inspectorNote
            )
        except grpc.aio.AioRpcError as exc:
            log.error("gRPC-Fehler %s: %s", exc.code().name, exc.details())
            if job.retries <= 1:
                # letzter Versuch gescheitert: BPMN-Fehler auslösen, der Prozess leitet auf die manuelle Prüfung um
                raise BusinessError("CONDITION_SERVICE_UNAVAILABLE", f"{exc.code().name}")
            raise RuntimeError(f"ArticleConditionService: {exc.code().name} {exc.details()}") from exc
        log.info("Entscheidung für %s: %s (%s)", returnId, result["decision"], result["decisionReason"])
        return result

    @worker.task(task_type="send-customer-mail", timeout_ms=30000,
                 variables_to_fetch=["mailTo", "mailSubject", "mailText"])
    async def send_customer_mail(mailTo: str = "", mailSubject: str = "", mailText: str = "") -> dict[str, Any]:
        if not mailTo:
            log.warning("Keine Empfängeradresse, Mail wird übersprungen")
            return {"customerMailSent": False}
        await asyncio.to_thread(send_mail, mailTo, mailSubject, mailText)
        log.info("Kundenmail an %s gesendet: %s", mailTo, mailSubject)
        return {"customerMailSent": True}

    client = ZeebeClient(channel)

    @worker.task(task_type="start-retourenprozess", timeout_ms=30000, variables_to_fetch=["startVariablen"])
    async def start_retourenprozess(startVariablen: dict) -> dict[str, Any]:
        """Wird vom Abfrage-Prozess je neuer REST-Retoure aufgerufen: startet eine eigene Bearbeitungsinstanz."""
        response = await client.run_process(bpmn_process_id=PROCESS_ID, variables=startVariablen)
        log.info("Bearbeitungsinstanz %s für REST-Retoure %s gestartet",
                 response.process_instance_key, startVariablen.get("returnId"))
        return {}

    log.info("Worker verbindet sich mit Zeebe unter %s und wartet auf Jobs vom Typ %s", ZEEBE_ADDRESS, TASK_TYPE)
    await worker.work()


if __name__ == "__main__":
    asyncio.run(main())
