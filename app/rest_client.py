"""Small command-line client for the ShopEasy mock REST API."""

from __future__ import annotations

import argparse
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


STATUSES = (
    "REGISTERED", "LABEL_CREATED", "IN_TRANSIT", "RECEIVED",
    "CONDITION_CHECKED", "ACCEPTED", "REJECTED", "MANUAL_REVIEW",
    "REFUND_PENDING", "REFUNDED",
)


def request_json(method: str, url: str, payload: dict | None = None) -> tuple[int, object]:
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except HTTPError as exc:
        raw = exc.read()
        try:
            detail = json.loads(raw) if raw else {"detail": str(exc)}
        except json.JSONDecodeError:
            detail = {"detail": raw.decode("utf-8", errors="replace")}
        print(json.dumps({"httpStatus": exc.code, "error": detail}, ensure_ascii=False, indent=2))
        raise SystemExit(1) from exc
    except (URLError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        print(f"REST API nicht erreichbar: {reason}", file=sys.stderr)
        raise SystemExit(1) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Client für die ShopEasy Retouren-REST-API")
    parser.add_argument("--base-url", default="http://localhost:8000", help="Basis-URL der API")
    commands = parser.add_subparsers(dest="command", required=True)

    list_command = commands.add_parser("list", help="Retouren auflisten und optional filtern")
    list_command.add_argument("--status")
    list_command.add_argument("--marketplace")

    get_return = commands.add_parser("get-return", help="Retoure per returnId abrufen")
    get_return.add_argument("return_id")

    get_order = commands.add_parser("get-order", help="Bestell- und Retourendaten per orderId abrufen")
    get_order.add_argument("order_id")

    set_status = commands.add_parser("set-status", help="Statusänderung als Ereignis anfordern")
    set_status.add_argument("return_id")
    set_status.add_argument("status", choices=STATUSES)
    set_status.add_argument("--reason", default="Statusupdate über REST-Client")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    base_url = args.base_url.rstrip("/")
    if args.command == "list":
        query = {key: value for key, value in {
            "status": args.status, "marketplace": args.marketplace,
        }.items() if value is not None}
        suffix = f"?{urlencode(query)}" if query else ""
        method, url, payload = "GET", f"{base_url}/returns{suffix}", None
    elif args.command == "get-return":
        method, url, payload = "GET", f"{base_url}/returns/{args.return_id}", None
    elif args.command == "get-order":
        method, url, payload = "GET", f"{base_url}/orders/{args.order_id}", None
    else:
        method = "PATCH"
        url = f"{base_url}/returns/{args.return_id}/status"
        payload = {"status": args.status, "reason": args.reason}

    status_code, result = request_json(method, url, payload)
    print(f"HTTP {status_code}")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
