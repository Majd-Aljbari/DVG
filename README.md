# Sprint 2 – Integrationsbausteine für ShopEasy

Diese Dokumentation ordnet den Prototyp den drei Arbeitspaketen der Sprint-2-Aufgabe zu: REST, gRPC und nachrichtenbasierte Statusänderungen. Die Bausteine sind für eine spätere Integration gedacht; dieser Sprint implementiert noch keinen vollständigen Camunda-Prozess.

## 1. REST: Mock-API für Retouren

Die FastAPI-Anwendung stellt Demo-Retouren bereit und bildet Retourenmeldungen aus Webshop und Marktplätzen ab. Der eigenständige REST-Client liegt in `app/rest_client.py`.

| Aufgabe | REST-Aufruf |
| --- | --- |
| Retouren auflisten, optional nach Status und Marktplatz gefiltert | `GET /returns?status=NEW&marketplace=ZALANDO` |
| Retoure über die Return-ID abrufen | `GET /returns/{returnId}` |
| Retouren einer Bestellung über die Order-ID abrufen | `GET /orders/{orderId}` |
| Statusänderung anfordern | `PATCH /returns/{returnId}/status` |

Beispiele mit laufendem Docker-Stack:

```bash
docker compose exec rest-api python -m app.rest_client list --status NEW --marketplace ZALANDO
docker compose exec rest-api python -m app.rest_client get-return RET-2026-00457
docker compose exec rest-api python -m app.rest_client get-order ORD-2026-118932
docker compose exec rest-api python -m app.rest_client set-status RET-2026-00457 REGISTERED \
  --reason "Meldung aus dem Marktplatz übernommen"
```

Die interaktive API-Dokumentation ist unter <http://localhost:8000/docs> erreichbar.

## 2. gRPC: Artikelzustand prüfen

Der Service verwendet den bereitgestellten Vertrag `article_condition_serviceproto.sec`. Die identische `.proto`-Datei für die Codegenerierung liegt unter `proto/article_condition_service.proto`.

Der gRPC-Service und der Client bilden diese Aufrufe ab:

- `CheckCondition`: einen Artikel prüfen.
- `CheckConditionBatch`: mehrere Artikel prüfen.
- `GetCheckResult`: ein gespeichertes Prüfergebnis erneut abrufen.

Die fachlichen Prüfergebnisse sind `ACCEPT`, `REJECT` und `MANUAL_REVIEW`. Der Client verwendet Beispielbefunde wie `AS_NEW`, `DAMAGED` und `MISSING_TAGS`.

Beispiele mit laufendem Docker-Stack:

```bash
docker compose exec condition-service python -m app.condition_client check \
  --return-id RET-2026-00457 --sku SH-BLZ-042-M --condition AS_NEW
docker compose exec condition-service python -m app.condition_client batch
docker compose exec condition-service python -m app.condition_client get \
  --return-id RET-2026-00457 --sku SH-BLZ-042-M
```

Die Batch-Anfrage enthält Beispielbefunde für Annahme, Ablehnung und manuelle Prüfung. Einzelne Fälle lassen sich auch separat aufrufen:

```bash
docker compose exec condition-service python -m app.condition_client check \
  --return-id RET-2026-00457 --sku SH-BLZ-042-M --condition DAMAGED
docker compose exec condition-service python -m app.condition_client check \
  --return-id RET-2026-00457 --sku SH-BLZ-042-M --condition MISSING_TAGS
```

Für Fehlerfälle kann der Client eine ungültige Bild-URL senden oder ein nicht vorhandenes Prüfergebnis abrufen:

```bash
docker compose exec condition-service python -m app.condition_client check \
  --return-id RET-2026-00457 --sku SH-BLZ-042-M --condition AS_NEW --image-url ungültig
docker compose exec condition-service python -m app.condition_client get \
  --return-id RET-UNKNOWN --sku SKU-UNKNOWN
```

Der Service antwortet bei ungültigen Eingaben mit `INVALID_ARGUMENT` und bei einem unbekannten Prüfergebnis mit `NOT_FOUND`.

## 3. Messaging: Statusänderungen über RabbitMQ

Eine Statusänderung über `PATCH /returns/{returnId}/status` erzeugt ein Ereignis. Die REST-API veröffentlicht es an den RabbitMQ-Exchange `returns.events`; der Routing Key lautet `return.status.updated`.

Der Consumer `app/status_consumer.py` liest aus der Queue `returns.status.consumer` und übernimmt die Statusänderung in SQLite. Nicht verarbeitbare Nachrichten werden über die Dead-Letter-Queue `returns.status.dlq` behandelt. Der zusätzliche `app/status_producer.py` kann Statusereignisse unabhängig von der REST-API für einen manuellen Aufruf veröffentlichen.

Eine Statusänderung lässt sich mit dem REST-Client anfordern. Der Consumer übernimmt sie danach asynchron:

```bash
docker compose exec rest-api python -m app.rest_client set-status RET-2026-00457 REGISTERED
docker compose logs -f status-consumer
docker compose exec rest-api python -m app.rest_client get-return RET-2026-00457
```

Bei einem frischen Demo-Datensatz ist `NEW → REGISTERED` ein gültiger Übergang. Ein unzulässiger Übergang wie `NEW → REFUNDED` wird mit HTTP `409` abgewiesen. Wenn RabbitMQ nicht erreichbar ist, meldet die API HTTP `503`.

Auf einem frischen Datensatz lassen sich ungültiger Übergang und unbekannte Return-ID so aufrufen:

```bash
docker compose exec rest-api python -m app.rest_client set-status RET-2026-00457 REFUNDED
docker compose exec rest-api python -m app.rest_client get-return RET-UNKNOWN
```

Für die Demo ist eine Statusfolge mit gültigen Übergängen definiert, zum Beispiel `NEW → REGISTERED → LABEL_CREATED → IN_TRANSIT → RECEIVED → CONDITION_CHECKED`. Nach der Zustandsprüfung führen `ACCEPT`, `REJECT` oder `MANUAL_REVIEW` zu den jeweils passenden Folgestatus.

Die RabbitMQ-Verwaltungsoberfläche ist unter <http://localhost:15672> erreichbar. Zugangsdaten für die lokale Demo: `shopeasy` / `shopeasy_demo_password`.

## Starten

Docker ist für die Aufgabe optional. Zum Start des lokalen Prototyps mit Docker Desktop:

```bash
docker compose up --build
```

Die Dienste verwenden folgende lokalen Ports:

- REST-API: `8000`
- RabbitMQ-Verwaltung: `15672`
- gRPC-Service: `50051`

Zum Beenden: `docker compose down`.

### Ohne Docker

Für diesen Weg brauchst du Python 3.12 und einen erreichbaren RabbitMQ-Broker. Im Ordner `Sprint 2`:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m grpc_tools.protoc -Iproto --python_out=app/generated \
  --grpc_python_out=app/generated proto/article_condition_service.proto
```

Starte danach jeden Dienst in einem eigenen Terminal:

```bash
# Terminal 1: REST-API
PYTHONPATH=app/generated:. uvicorn app.rest_api:app --host 0.0.0.0 --port 8000
# Terminal 2: gRPC-Service
PYTHONPATH=app/generated:. python -m app.condition_server
# Terminal 3: RabbitMQ-Consumer
PYTHONPATH=app/generated:. python -m app.status_consumer
```

In einem weiteren Terminal kannst du die Clients aufrufen:

```bash
python -m app.rest_client list --status NEW --marketplace ZALANDO
PYTHONPATH=app/generated:. python -m app.condition_client check \
  --return-id RET-2026-00457 --sku SH-BLZ-042-M --condition AS_NEW
```

## Daten und Abgrenzung

Der Prototyp verwendet Beispieldaten in SQLite. Er verbindet keine echten Amazon-/Zalando-Systeme und ersetzt weder ERP noch WMS. Die gRPC-Prüfung speichert ihr Ergebnis; sie ändert den Retourenstatus nicht selbst. Die Statusänderung wird separat über den REST-Aufruf und RabbitMQ verarbeitet.

Die verwendete KI-Unterstützung für diesen Prototyp ist in [KI-Nutzung.md](./KI-Nutzung.md) dokumentiert.

## Sprint 4: Eingang über den REST-Service (Abfrage-Prozess)

Retouren kommen über zwei Eingänge in den Prozess `retourenprozess`:

| Eingang | Wie | Start der Bearbeitungsinstanz |
| --- | --- | --- |
| E-Mail | `mail-adapter` liest das Postfach (IMAP) bzw. nimmt Mails auf Port 2525 an | `run_process("retourenprozess")` mit `orderId`, `senderEmail`, `mailSubject`, `mailBody` |
| REST-Service (Webshop/Marktplätze) | Prozess `retouren-abfrage` fragt dauerhaft `GET /returns?status=NEW` ab | Job `start-retourenprozess` im `camunda-worker`, je Retoure eine eigene Instanz mit `kanal = "REST"` |

Der Abfrage-Prozess (`workflow/retouren-abfrage.bpmn`) läuft als **eine dauerhafte Instanz**:
abfragen → bereits gestartete und per Mail angelegte Retouren (`reason = CUSTOMER_MAIL`) herausfiltern →
für jede neue Retoure eine Bearbeitungsinstanz starten (Multi-Instance) → gestartete Return-IDs merken →
30 Sekunden warten → erneut abfragen. Ist der REST-Service nicht erreichbar, fängt ein Fehler-Ereignis
das ab und die Abfrage läuft nach der Wartezeit weiter. Beenden: Variable `abfrageBeenden = true` in Operate setzen.

Im Hauptprozess entscheidet das Gateway „Eingangskanal?“: Mail-Retouren werden per `POST /returns`
angelegt, REST-Retouren existieren bereits und gehen direkt zu „Status auf Registriert setzen“.

### Einrichten

1. `docker compose up --build` (Worker und REST-API wurden geändert, daher `--build`).
2. Im Camunda Modeler `retourenprozess7.bpmn`, `retouren-abfrage.bpmn` und die Formulare deployen.
3. `retouren-abfrage` **einmal** starten (Modeler: Play-Button „Start instance“). Optional mit Variablen
   `{"abfrageIntervall": "PT1M"}`.

### Testfälle REST-Eingang

| Testfall | Aktion | Erwartung |
| --- | --- | --- |
| REST, akzeptiert | Abfrage starten (Demo-Retoure RET-2026-00457 steht auf NEW); im Wareneingang „AS_NEW“ | eigene Instanz für RET-2026-00457, gRPC: ACCEPT, Erstattung |
| REST, weitere Retoure | `python tools/neue_rest_retoure.py ORD-2026-118934` | nach ≤ 30 s neue Instanz; im Wareneingang „DAMAGED“ → abgelehnt bzw. „MISSING_TAGS“ → manuelle Prüfung |
| REST, Frist abgelaufen | `python tools/neue_rest_retoure.py ORD-2026-118000` | Zulässigkeit „nein“ → Angaben nachfordern / Absage |
| Keine Doppelstarts | mehrere Abfragerunden abwarten | pro Retoure genau eine Instanz in Operate |
| REST-Service nicht erreichbar | `docker compose stop rest-api`, Abfrage beobachten, dann `docker compose start rest-api` | Abfrage-Instanz läuft über „REST-Service nicht erreichbar“ weiter und nimmt danach neue Retouren auf |

Für `tools/neue_rest_retoure.py` reicht Python 3 ohne Zusatzpakete.
