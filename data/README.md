# Ordner `data/`

| Ordner/Datei | Inhalt | Herkunft |
|---|---|---|
| `gfk/gfk_netzanschluss_monitor_<Stand>.csv` | Prüfdauer der Netzbetreiberprüfung je Verteilnetzbetreiber (609 Netzbetreiber, Stand 01.10.2026) | GFK Solar, Auswertung des Marktstammdatenregisters – <https://www.gfk-solar.de/netzanschluss-monitor/> (zur Veröffentlichung freigegeben) |
| `mastr/mastr_aggregiert.csv.gz` | verdichtete MaStR-Daten (Netzbetreiber × Region × Monat × Technologie × Größenklasse) | entsteht durch `scripts/prepare_mastr.py` bzw. die GitHub Action; Marktstammdatenregister, © Bundesnetzagentur, dl-de/by-2-0 |
| `mastr/mastr_meta.json` | Datum der Aufbereitung, Zeitraum, Anzahl Einheiten | wie oben |
| `demo/sample_*.csv` | **synthetische, fiktive** Testdaten für die Datenbasis „Demo“ | `scripts/generate_sample_data.py` |

Jeder neue GFK-Stand wird als **weitere Datei** abgelegt (nicht überschrieben). Die App liest alle Dateien im Ordner und
bildet daraus eine Zeitreihe. Der Abruf speichert nur, wenn Anzahl der Netzbetreiber und Summe der Anlagen mit den
Kennzahlen der Quelle übereinstimmen.

Die Demo-Daten enthalten nur erfundene Netzbetreiber („Netzbetreiber Nord A GmbH“ …) und absichtlich eingebaute Fehler
(fehlende Werte, Duplikate, negative Leistungen, unbekannte Technologien) zum Testen der Fehlerbehandlung.

## Was gehört NICHT in diesen Ordner (öffentliches Repository!)

interne Kundenlisten · interne Unternehmensdaten · nicht freigegebene Exporte · Zugangsdaten · API-Schlüssel ·
personenbezogene Daten · interne Ansprechpartner · Account-Informationen.
Für lokale, nicht öffentliche Dateien den Ordner `data/private/` verwenden (per `.gitignore` ausgeschlossen).
