"""gRPC implementation of the ArticleConditionService demo contract."""

from __future__ import annotations

import os
from concurrent import futures
from datetime import datetime, timezone
from urllib.parse import urlparse

import grpc

from app import storage
import article_condition_service_pb2 as pb2
import article_condition_service_pb2_grpc as pb2_grpc


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def evaluate(request: pb2.ConditionCheckRequest) -> tuple[int, float, str, bool]:
    if not request.return_id.strip() or not request.sku.strip():
        raise ValueError("return_id und sku dürfen nicht leer sein")
    if request.observed_condition == pb2.OBSERVED_CONDITION_UNSPECIFIED:
        raise ValueError("observed_condition muss angegeben werden")
    valid_values = {
        pb2.AS_NEW, pb2.MINOR_WEAR, pb2.VISIBLY_WORN,
        pb2.DAMAGED, pb2.MISSING_TAGS, pb2.MISSING_PARTS,
    }
    if request.observed_condition not in valid_values:
        raise ValueError(f"unbekannter observed_condition-Wert: {request.observed_condition}")
    if request.inspected_at:
        try:
            datetime.fromisoformat(request.inspected_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("inspected_at muss ein ISO-8601-Zeitstempel sein") from exc
    for image_url in request.image_urls:
        parsed = urlparse(image_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"Ungültige Bild-URL: {image_url}")

    condition = request.observed_condition
    if condition == pb2.AS_NEW:
        if request.tags_present:
            return pb2.ACCEPT, 0.98, "Neuwertig und Etiketten vorhanden.", False
        return pb2.MANUAL_REVIEW, 0.70, "Neuwertig gemeldet, aber Etiketten fehlen.", True
    if condition == pb2.MINOR_WEAR:
        if request.tags_present and request.original_packaging:
            return pb2.ACCEPT, 0.84, "Leichte Gebrauchsspuren; Etiketten und Originalverpackung vorhanden.", False
        return pb2.MANUAL_REVIEW, 0.64, "Leichte Gebrauchsspuren mit unvollständigen Zusatzkriterien.", True
    if condition == pb2.VISIBLY_WORN:
        return pb2.REJECT, 0.93, "Deutliche Gebrauchsspuren festgestellt.", False
    if condition == pb2.DAMAGED:
        return pb2.REJECT, 0.99, "Beschädigung gemeldet.", False
    if condition == pb2.MISSING_TAGS:
        return pb2.MANUAL_REVIEW, 0.72, "Etiketten fehlen; fachliche Prüfung erforderlich.", True
    return pb2.MANUAL_REVIEW, 0.68, "Zubehör oder Teile fehlen; fachliche Prüfung erforderlich.", True


def response_from_record(record: dict) -> pb2.ConditionCheckResponse:
    decisions = {"ACCEPT": pb2.ACCEPT, "REJECT": pb2.REJECT, "MANUAL_REVIEW": pb2.MANUAL_REVIEW}
    return pb2.ConditionCheckResponse(
        return_id=record["return_id"],
        sku=record["sku"],
        decision=decisions[record["decision"]],
        confidence_score=record["confidence_score"],
        reason=record["reason"],
        requires_manual_review=record["requires_manual_review"],
        checked_at=record["checked_at"],
    )


class ArticleConditionService(pb2_grpc.ArticleConditionServiceServicer):
    def CheckCondition(self, request: pb2.ConditionCheckRequest, context: grpc.ServicerContext):
        try:
            decision, confidence, reason, manual = evaluate(request)
        except ValueError as exc:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        checked_at = utc_now()
        decision_name = pb2.Decision.Name(decision)
        storage.save_condition_check(
            return_id=request.return_id.strip(),
            sku=request.sku.strip(),
            decision=decision_name,
            confidence_score=confidence,
            reason=reason,
            requires_manual_review=manual,
            checked_at=checked_at,
        )
        return pb2.ConditionCheckResponse(
            return_id=request.return_id.strip(), sku=request.sku.strip(), decision=decision,
            confidence_score=confidence, reason=reason,
            requires_manual_review=manual, checked_at=checked_at,
        )

    def CheckConditionBatch(self, request: pb2.ConditionCheckBatchRequest, context: grpc.ServicerContext):
        if not request.items:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "items darf nicht leer sein")
        if len(request.items) > 100:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Batch darf höchstens 100 Artikel enthalten")
        for item in request.items:
            try:
                evaluate(item)
            except ValueError as exc:
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        results = []
        for item in request.items:
            results.append(self.CheckCondition(item, context))
        return pb2.ConditionCheckBatchResponse(results=results)

    def GetCheckResult(self, request: pb2.GetCheckResultRequest, context: grpc.ServicerContext):
        if not request.return_id.strip() or not request.sku.strip():
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "return_id und sku dürfen nicht leer sein")
        result = storage.get_condition_check(request.return_id.strip(), request.sku.strip())
        if result is None:
            context.abort(grpc.StatusCode.NOT_FOUND, "Prüfergebnis nicht gefunden")
        return response_from_record(result)


def serve() -> None:
    storage.initialize_database()
    port = os.getenv("GRPC_PORT", "50051")
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    pb2_grpc.add_ArticleConditionServiceServicer_to_server(ArticleConditionService(), server)
    server.add_insecure_port(f"[::]:{port}")
    server.start()
    print(f"ArticleConditionService läuft auf 0.0.0.0:{port}")
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
