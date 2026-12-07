# Dokumentation der KI-Nutzung – Sprint 2

Für Entwurf und Überarbeitung des Sprint-2-Prototyps wurde OpenAI Codex als KI-Assistent verwendet.

## KI-unterstützte Inhalte

- REST-API und REST-Client: `app/rest_api.py`, `app/rest_client.py`.
- Artikelzustandsservice und gRPC-Client: `app/condition_server.py`, `app/condition_client.py`.
- Statusereignisse und RabbitMQ-Verarbeitung: `app/status_messaging.py`, `app/status_producer.py`, `app/status_consumer.py` sowie Statusspeicherung in `app/storage.py`.
- Container- und Startkonfiguration: `Dockerfile`, `docker-compose.yml` und `README.md`.

Die KI half beim Entwurf und bei Änderungen an Code, Statusregeln, Fehlerbehandlung und Dokumentation. Sie läuft nicht als Bestandteil der Anwendung; die Artikelentscheidungen werden im Prototyp durch feste Regeln berechnet.

## Vom Kurs bereitgestellte Inhalte

Der Servicevertrag `article_condition_serviceproto.sec` wurde mit der Aufgabenstellung bereitgestellt. Die Datei `proto/article_condition_service.proto` ist die für die Codegenerierung verwendete Kopie dieses Vertrags und wurde nicht als eigener Servicevertrag erfunden.

## Prüfung durch die Gruppe

Die KI-Vorschläge ersetzen keine fachliche Prüfung. Vor der Abgabe muss die Gruppe die Statusübergänge, Entscheidungskriterien, Schnittstellen und Fehlerbehandlung anhand der Sprint-2-Aufgabe prüfen und die relevanten Codepfade erklären können. Eine bereits erfolgte Teamprüfung wird hier nicht behauptet.
