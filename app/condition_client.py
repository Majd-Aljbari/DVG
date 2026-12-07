"""Command-line client for single, batch and result-lookup gRPC calls."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

import grpc

import article_condition_service_pb2 as pb2
import article_condition_service_pb2_grpc as pb2_grpc


CONDITIONS = {
    "AS_NEW": pb2.AS_NEW,
    "MINOR_WEAR": pb2.MINOR_WEAR,
    "VISIBLY_WORN": pb2.VISIBLY_WORN,
    "DAMAGED": pb2.DAMAGED,
    "MISSING_TAGS": pb2.MISSING_TAGS,
    "MISSING_PARTS": pb2.MISSING_PARTS,
}


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def print_result(result: pb2.ConditionCheckResponse) -> None:
    print(json.dumps({
        "returnId": result.return_id,
        "sku": result.sku,
        "decision": pb2.Decision.Name(result.decision),
        "confidenceScore": round(result.confidence_score, 2),
        "reason": result.reason,
        "requiresManualReview": result.requires_manual_review,
        "checkedAt": result.checked_at,
    }, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Client für den Artikelzustandsprüfservice")
    parser.add_argument("--target", default=os.getenv("GRPC_TARGET", "localhost:50051"))
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check", help="einen Artikel prüfen")
    check.add_argument("--return-id", required=True)
    check.add_argument("--sku", required=True)
    check.add_argument("--condition", required=True, choices=CONDITIONS)
    check.add_argument("--no-tags", action="store_true")
    check.add_argument("--no-packaging", action="store_true")
    check.add_argument("--note", default="")
    check.add_argument("--image-url", action="append", default=[])
    batch = subparsers.add_parser("batch", help="drei Beispielartikel im Batch prüfen")
    batch.add_argument("--return-id", default="RET-2026-00457")
    get = subparsers.add_parser("get", help="vorhandenes Ergebnis abrufen")
    get.add_argument("--return-id", required=True)
    get.add_argument("--sku", required=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    with grpc.insecure_channel(args.target) as channel:
        stub = pb2_grpc.ArticleConditionServiceStub(channel)
        if args.command == "check":
            request = pb2.ConditionCheckRequest(
                return_id=args.return_id,
                sku=args.sku,
                observed_condition=CONDITIONS[args.condition],
                image_urls=args.image_url,
                tags_present=not args.no_tags,
                original_packaging=not args.no_packaging,
                inspector_note=args.note,
                inspected_at=iso_now(),
            )
            print_result(stub.CheckCondition(request, timeout=5))
        elif args.command == "batch":
            conditions = [pb2.AS_NEW, pb2.DAMAGED, pb2.MISSING_TAGS]
            items = [
                pb2.ConditionCheckRequest(
                    return_id=args.return_id,
                    sku=f"SKU-DEMO-{index + 1}",
                    observed_condition=value,
                    tags_present=value != pb2.MISSING_TAGS,
                    original_packaging=True,
                    inspected_at=iso_now(),
                )
                for index, value in enumerate(conditions)
            ]
            result = stub.CheckConditionBatch(pb2.ConditionCheckBatchRequest(items=items), timeout=10)
            for item in result.results:
                print_result(item)
        else:
            result = stub.GetCheckResult(
                pb2.GetCheckResultRequest(return_id=args.return_id, sku=args.sku), timeout=5
            )
            print_result(result)


if __name__ == "__main__":
    try:
        main()
    except grpc.RpcError as error:
        print(f"gRPC-Fehler {error.code().name}: {error.details()}")
        raise SystemExit(1)
