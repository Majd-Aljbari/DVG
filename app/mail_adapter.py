"""Mail-Adapter: nimmt E-Mails entgegen und startet damit den Camunda-Prozess.

Zwei Eingänge (parallel nutzbar):
  1. IMAP-Postfach (z. B. Gmail): wird alle IMAP_POLL_SECONDS Sekunden auf neue Mails abgefragt.
     Aktiv, sobald IMAP_USER und IMAP_PASSWORD gesetzt sind. Funktioniert von überall.
  2. Lokaler SMTP-Empfänger (Port 2525) für Tests im selben Netzwerk.

Ablauf: Kunde/Prof schickt eine Mail ->
Bestellnummer wird aus Betreff/Text gelesen -> Prozessinstanz "retourenprozess" wird
in Camunda gestartet (Variablen: orderId, senderEmail, mailSubject, mailBody).
Alles Weitere (Zulässigkeit, Anlage der Retoure, Prüfung ...) entscheidet der Prozess.
"""

from __future__ import annotations

import asyncio
import imaplib
import logging
import os
import re
import threading
from email import message_from_bytes, policy
from email.utils import parseaddr

from aiosmtpd.controller import Controller
from pyzeebe import ZeebeClient, create_insecure_channel

ZEEBE_ADDRESS = os.getenv("ZEEBE_ADDRESS", "host.docker.internal:26500")
SMTP_PORT = int(os.getenv("SMTP_PORT", "2525"))
IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_USER = os.getenv("IMAP_USER", "")
IMAP_PASSWORD = os.getenv("IMAP_PASSWORD", "")
IMAP_POLL_SECONDS = int(os.getenv("IMAP_POLL_SECONDS", "10"))
PROCESS_ID = os.getenv("PROCESS_ID", "retourenprozess")
ORDER_PATTERN = re.compile(r"ORD-\d{4}-\d{3,}", re.IGNORECASE)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mail-adapter")


def parse_mail(raw: bytes) -> dict[str, str]:
    """Liest Absender, Betreff, Text und Bestellnummer aus einer rohen E-Mail."""
    message = message_from_bytes(raw, policy=policy.default)
    body_part = message.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content().strip() if body_part is not None else ""
    subject = str(message.get("Subject", "")).strip()
    sender = parseaddr(str(message.get("From", "")))[1]
    match = ORDER_PATTERN.search(f"{subject}\n{body}")
    return {
        "orderId": match.group(0).upper() if match else "UNBEKANNT",
        "senderEmail": sender,
        "mailSubject": subject,
        "mailBody": body[:500],
    }


class MailHandler:
    def __init__(self) -> None:
        self._client: ZeebeClient | None = None

    def _zeebe(self) -> ZeebeClient:
        if self._client is None:
            self._client = ZeebeClient(create_insecure_channel(grpc_address=ZEEBE_ADDRESS))
        return self._client

    async def start_process(self, variables: dict[str, str]) -> None:
        response = await self._zeebe().run_process(PROCESS_ID, variables)
        log.info("Prozess gestartet (Instanz %s) für Bestellung %s",
                 response.process_instance_key, variables["orderId"])

    async def handle_DATA(self, server, session, envelope):  # noqa: N802 (aiosmtpd-Konvention)
        try:
            variables = parse_mail(envelope.content)
            if not variables["senderEmail"]:
                variables["senderEmail"] = envelope.mail_from or ""
            log.info("Mail von %s, Betreff '%s', Bestellnummer %s",
                     variables["senderEmail"], variables["mailSubject"], variables["orderId"])
            await self.start_process(variables)
        except Exception:  # Mail nicht verlieren: Fehler an den Absender melden
            log.exception("Prozess konnte nicht gestartet werden")
            return "451 Verarbeitung momentan nicht möglich, bitte später erneut senden"
        return "250 Mail angenommen, Retourenprozess gestartet"


def is_return_request(variables: dict[str, str]) -> bool:
    """Nur Mails, die nach Retoure aussehen (Bestellnummer oder 'Retoure' im Betreff), starten den Prozess."""
    return variables["orderId"] != "UNBEKANNT" or "retoure" in variables["mailSubject"].lower()


def _imap_fetch_unseen() -> list[tuple[bytes, bytes]]:
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(IMAP_USER, IMAP_PASSWORD)
        imap.select("INBOX")
        _, data = imap.uid("SEARCH", None, "UNSEEN")
        mails = []
        for uid in data[0].split():
            _, parts = imap.uid("FETCH", uid, "(BODY.PEEK[])")  # PEEK: noch nicht als gelesen markieren
            mails.append((uid, parts[0][1]))
        return mails
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def _imap_mark_seen(uid: bytes) -> None:
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(IMAP_USER, IMAP_PASSWORD)
        imap.select("INBOX")
        imap.uid("STORE", uid, "+FLAGS", "(\\Seen)")
    finally:
        try:
            imap.logout()
        except Exception:
            pass


async def poll_once(handler: MailHandler) -> None:
    for uid, raw in await asyncio.to_thread(_imap_fetch_unseen):
        variables = parse_mail(raw)
        if variables["senderEmail"].lower() == IMAP_USER.lower() or not is_return_request(variables):
            log.info("Mail von %s ('%s') ist keine Retourenanfrage, wird übersprungen",
                     variables["senderEmail"], variables["mailSubject"])
        else:
            log.info("Neue Mail von %s, Betreff '%s', Bestellnummer %s",
                     variables["senderEmail"], variables["mailSubject"], variables["orderId"])
            await handler.start_process(variables)  # bei Fehler bleibt die Mail ungelesen -> nächster Versuch
        await asyncio.to_thread(_imap_mark_seen, uid)


async def imap_loop() -> None:
    handler = MailHandler()
    log.info("IMAP-Abruf aktiv: %s @ %s, alle %s Sekunden", IMAP_USER, IMAP_HOST, IMAP_POLL_SECONDS)
    while True:
        try:
            await poll_once(handler)
        except Exception:
            log.exception("IMAP-Abruf fehlgeschlagen (nächster Versuch folgt)")
        await asyncio.sleep(IMAP_POLL_SECONDS)


def main() -> None:
    controller = Controller(MailHandler(), hostname="0.0.0.0", port=SMTP_PORT)
    controller.start()
    log.info("SMTP-Empfänger läuft auf Port %s (Zeebe: %s)", SMTP_PORT, ZEEBE_ADDRESS)
    try:
        if IMAP_USER and IMAP_PASSWORD:
            asyncio.run(imap_loop())
        else:
            log.info("Kein IMAP_USER/IMAP_PASSWORD gesetzt: nur SMTP-Empfänger aktiv")
            threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()


if __name__ == "__main__":
    main()
