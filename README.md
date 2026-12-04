# Grid Connection Monitor Germany

**Öffentliche Analyse von Netzanschlussaktivität, Netzbetreiberbelastung und Erneuerbare-Energien-Trends in Deutschland**

Ein neutrales Marktbeobachtungsinstrument auf Basis von Streamlit. Einzige Primärquelle ist der
**Gesamtdatenexport des Marktstammdatenregisters** (MaStR): Daraus werden die Prüfdauer der Netzbetreiber
(Registrierung → abgeschlossene Netzbetreiberprüfung) und der Zubau von PV, Wind und Batteriespeichern berechnet. Die App
berechnet transparente Kennzahlen und einen modellierten **Grid Pressure Index**
und erlaubt die gezielte Beobachtung ausgewählter Netzbetreiber.

> **Datenbasis:** In der Seitenleiste umschaltbar zwischen **„Echte Daten“** (MaStR; bis zum ersten Lauf ersatzweise der freigegebene GFK-Stand)
> und **„Demo“** (vollständig synthetische Testdaten, mit denen sich alle Funktionen inkl. Zeitreihen ausprobieren lassen).

---

## Inhalt

1. [Annahmen](#1-annahmen)
2. [Architektur, Projektstruktur und Datenmodell](#2-architektur-projektstruktur-und-datenmodell)
3. [MVP-Abgrenzung](#3-mvp-abgrenzung)
4. [Funktionen je Seite](#4-funktionen-je-seite)
5. [Lokal starten (Windows, ohne Vorkenntnisse)](#5-lokal-starten-windows-ohne-vorkenntnisse)
6. [Tests ausführen](#6-tests-ausführen)
7. [Veröffentlichen auf Streamlit Community Cloud](#7-veröffentlichen-auf-streamlit-community-cloud)
8. [Datenstruktur und Import](#8-datenstruktur-und-import)
9. [Kennzahlen (KPIs)](#9-kennzahlen-kpis)
10. [Grid Pressure Index](#10-grid-pressure-index)
11. [Datenschutz und Nutzungsrechte](#11-datenschutz-und-nutzungsrechte)
12. [Prüfprotokoll](#12-prüfprotokoll)
13. [Spätere Erweiterung](#13-spätere-erweiterung)

---

## 1. Annahmen

- **Nur eine Primärquelle:** Der GFK-Netzanschluss-Monitor wertet selbst das MaStR aus. Um Doppelungen zu vermeiden,
  berechnet `scripts/prepare_mastr.py` die Prüfdauer selbst aus den MaStR-Feldern `Registrierungsdatum`,
  `NetzbetreiberpruefungDatum` und `NetzbetreiberpruefungStatus` (Methodik wie GFK: PV 2–100 kWp, registriert seit
  01.01.2024, in Betrieb, Zuordnung über den Netzanschlusspunkt, mind. 150 geprüfte Anlagen, Q25/Q75, Ungeprüft-Anteil nur
  für Anlagen mit Registrierung ≥ 6 Monate vor Stand; zusätzlich Wind und Batteriespeicher). Ergebnis:
  `data/mastr/mastr_pruefdauer.csv.gz`, je Monat ein Stand.
- **GFK-Stand als Rückfall** (<https://www.gfk-solar.de/netzanschluss-monitor/>): Solange noch keine eigene Auswertung
  vorliegt, zeigt die App den freigegebenen GFK-Stand. Die Seite bietet keine API und keinen
  Download. Die vollständige Tabelle (609 Netzbetreiber) wurde ausgelesen und als `data/gfk/gfk_netzanschluss_monitor_2026-10-01.csv`
  gespeichert. Prüfsumme: Summe der geprüften Anlagen = 1.186.869 wie auf der Seite angegeben. Die Daten zählen **geprüfte
  PV-Anlagen (2–100 kWp, registriert seit 01.01.2024)** und deren **Prüfdauer** (Median, 25-/75-%-Quartil), nicht
  Netzanschlussanfragen. Das Dashboard spricht deshalb neutral von **„Vorgängen“** und zeigt auf jeder Seite, was damit gemeint ist.
- Die GFK-Werte sind **Stichtagsbestände**. Mehrere Stände (je eine Datei) werden zu einer Zeitreihe; dabei wird je
  Netzbetreiber der jüngste Stand verwendet statt summiert (`gfk_aggregation` in `config/settings.yaml`).
- **Marktstammdatenregister:** Der Gesamtdatenexport (ZIP mit XML, mehrere GB) ist aus der Arbeitsumgebung, in der dieses
  Projekt erstellt wurde, nicht erreichbar, und der MaStR-Webdienst liefert nur einzelne Einheiten (allein ≈ 3 Mio. Speicher).
  Deshalb enthält das Projekt **`scripts/prepare_mastr.py`** (lädt den Export über `open-mastr` und verdichtet ihn auf
  Netzbetreiber × Region × Monat × Technologie × Größenklasse, typischerweise wenige MB) und eine **GitHub Action**, die das
  wöchentlich ausführt. Bis zum ersten Lauf bleiben die Register-Auswertungen (Zubau, BESS Monitor) leer und zeigen einen Hinweis.
- Die Zuordnung Einheit → Netzbetreiber erfolgt über den Netzanschlusspunkt der Lokation (MaStR-Tabelle Netzanschlusspunkte).
- Unbekannte Spaltennamen werden über `config/column_mapping.yaml` oder manuell auf der Seite *Daten-Import* zugeordnet.

## 2. Architektur, Projektstruktur und Datenmodell

```
grid-connection-monitor/
├── app.py                         Einstiegspunkt: Navigation, Daten laden, Sidebar-Filter
├── requirements.txt               Abhängigkeiten (Streamlit Cloud installiert diese automatisch)
├── requirements-dev.txt           zusätzlich pytest für Tests
├── pytest.ini
├── README.md
├── .gitignore                     schließt Secrets und private Daten aus
├── pages/
│   ├── 1_Executive_Overview.py    KPIs, Kernaussagen, Top-10, Regionen
│   ├── 2_Network_Operator_Ranking.py
│   ├── 3_Operator_Comparison.py   Vergleich von 1–20 Netzbetreibern
│   ├── 4_Market_Trends.py
│   ├── 5_BESS_Monitor.py
│   ├── 6_Data_Quality.py
│   ├── 7_Methodology.py
│   ├── 8_Operator_Search.py       (zusätzlich) Einzelsuche + Detailansicht
│   └── 9_Data_Import.py           (zusätzlich) Upload, Tabellenblatt, Spaltenzuordnung
├── src/
│   ├── data_loader.py             Dateien lesen (CSV/XLSX/ZIP), Download-Link, Datenmodell
│   ├── data_cleaning.py           Spaltenerkennung, Zahlen/Datum, Bereinigung, Prüfliste
│   ├── name_matching.py           Normalisierung, Alias, Fuzzy Matching, tolerante Suche
│   ├── metrics.py                 Zeitfenster, Kennzahlen, Zeitreihen, Kernaussagen
│   ├── scoring.py                 Grid Pressure Index
│   ├── charts.py                  Plotly-Diagramme (deutsche Zahlenformate)
│   ├── filters.py                 Sidebar, Beobachtungsliste, URL-Parameter
│   ├── exports.py                 CSV-/Excel-Export
│   ├── context.py                 (zusätzlich) gemeinsamer, gecachter Analysekontext
│   ├── ui.py                      (zusätzlich) Kopfbereich, Quellenbox, Tabellen-Styling
│   └── utils.py                   Pfade, Konfiguration, Formate
├── config/
│   ├── settings.yaml              (zusätzlich) Gewichte, Schwellen, Größenklassen
│   ├── sources.yaml               (zusätzlich) Quellenbeschreibung, Lizenz, optionaler Download-Link
│   ├── column_mapping.yaml
│   ├── technology_mapping.yaml
│   └── operator_aliases.csv
├── data/
│   ├── gfk/                       echte Daten: ein CSV je Stand des GFK-Monitors
│   ├── mastr/                     verdichtete MaStR-Datei (entsteht durch prepare_mastr.py / GitHub Action)
│   ├── demo/                      synthetische Beispieldaten (Datenbasis „Demo“)
│   └── README.md
├── scripts/
│   ├── scrape_gfk.py              liest das GFK-Ranking aus (Playwright), speichert neuen Stand nach Prüfsumme
│   ├── prepare_mastr.py           lädt MaStR-Gesamtexport (open-mastr) und verdichtet ihn
│   └── generate_sample_data.py    erzeugt die Demo-Daten
├── .github/workflows/update_data.yml   wöchentliche automatische Aktualisierung
├── tests/test_core.py
└── .streamlit/
    ├── config.toml                Farben, Upload-Limit
    └── secrets.toml.example       Vorlage – echte secrets.toml wird nie hochgeladen
```

**Abweichungen von der vorgeschlagenen Struktur und Gründe:**

- **`st.navigation` statt automatischer `pages/`-Erkennung:** Die Sidebar-Filter werden in `app.py` gerendert.
  Dadurch bleiben Filter und Beobachtungsliste beim Seitenwechsel zuverlässig erhalten, und die Seiten tragen deutsche Titel.
- **Zwei Zusatzseiten** (Suche/Profil, Daten-Import): Die Einzelsuche mit Detailansicht und der manuelle Import
  sind Kernfunktionen und wären auf anderen Seiten überladen.
- **`context.py`, `ui.py`, `settings.yaml`, `sources.yaml`:** vermeiden doppelten Code und machen Gewichte,
  Schwellen und Quellenangaben ohne Codeänderung anpassbar.

**Datenmodell (vereinfacht):**

```
Netzanschlussdaten (Datei)          Marktstammdatenregister (Datei)
  operator_raw, month, requests,      unit_id, technology, capacity_mw,
  capacity_mw, technology, state,     commissioning/registration_date,
  voltage_level, status ...           state, district, operator_raw ...
        │  Namensnormalisierung              │  Zuordnung: ID → Name → Alias → Fuzzy (≥95)
        ▼                                    ▼
             Netzbetreiber-Stammliste (operator, state)
                            │
                            ▼
   Netzbetreiber-Tabelle je Zeitraum: Anfragen (aktuell/Vorperiode/Vorjahr), Leistung,
   PV-/Wind-/BESS-Zubau, Vollständigkeit, Grid Pressure Index (+ Komponenten)
```

## 3. MVP-Abgrenzung

| Innerhalb eines Tages umgesetzt | Spätere Erweiterung |
|---|---|
| Datei-Upload (CSV, Excel mit mehreren Blättern, ZIP) mit Spaltenerkennung und manueller Zuordnung | vollautomatische API-Aktualisierung (MaStR-Webdienste mit API-Schlüssel) |
| synthetische Testdaten | komplexe Netzgebietsgeometrien / echte Karten |
| Netzbetreiber-Ranking | Historisierung in einer Datenbank (z. B. DuckDB) |
| tolerante Suche + Detailansicht | Benutzerkonten |
| Mehrfachauswahl / Beobachtungsliste (inkl. teilbarem Link) | automatische Benachrichtigungen |
| Vergleichsansicht (absolut + Index = 100, Heatmap ab > 10 Betreibern) | rechtlich geprüfte Veröffentlichung externer Rohdaten |
| Trenddiagramme (Monat/Quartal/Jahr, gleitende Ø, Vorjahr, kumuliert, Anteile) | Vorverarbeitung des MaStR-Gesamtdatenexports |
| BESS Monitor, Grid Pressure Index, Datenqualität | |
| CSV- und Excel-Export, PNG-Export über Diagramm-Menü | |
| Streamlit-Deployment | |

## 4. Funktionen je Seite

- **Engpass-Monitor (Startseite):** Welche Netzbetreiber kommen mit der Netzbetreiberprüfung neu registrierter Anlagen
  nicht hinterher, und wo wächst der Rückstau? Status je Netzbetreiber (akuter Rückstau / Rückstau wächst / beobachten /
  unauffällig / sinkt), offene Prüfungen > 60 Tage, Veränderung in 3 Monaten, Abbauzeit, Zu- und Abgänge je Monat,
  Verlauf für ausgewählte Netzbetreiber, Lagebild (Abbauzeit vs. Trend). Alle Technologien zusammen. Datei:
  `data/mastr/mastr_rueckstau.csv.gz` (aus `scripts/prepare_mastr.py`), Demo: `data/demo/sample_rueckstau.csv`.
- **Executive Overview:** KPI-Karten, 3–5 automatisch erzeugte Kernaussagen (nur aus vorhandenen Daten), Top-10,
  Zeitverlauf, Technologieaufteilung, Beobachtungsliste, schematische Bundesland-Kachelkarte mit Rangliste.
- **Netzbetreiber-Suche & Profil:** Suche nach Namensbestandteilen mit Tippfehler-Toleranz („Bayren“ findet „Bayern“),
  Detailansicht mit Anfragevolumen, Veränderungen, Verlauf, Leistung, Zubau im Netzgebiet, Index, Datenstand und -vollständigkeit.
- **Ranking:** sortier- und durchsuchbare Tabelle mit Ampelfarben, Zeilen markieren → zur Beobachtungsliste hinzufügen, Export.
- **Vergleich:** 1–20 Netzbetreiber, synchroner Zeitraum, absolute und normalisierte Trends, Wachstum, Leistung,
  PV-/Wind-/BESS-Zubau, Indexzusammensetzung und -verlauf, Datenvollständigkeit, Export, teilbarer Link.
- **Markttrends:** Anfragen, angefragte Leistung, neue Einheiten und Leistung nach Technologie; Zusatzanalysen.
- **BESS Monitor:** Anzahl, Leistung, kumuliert, Ø/Median, Größenklassen, Top-Bundesländer/-Landkreise/-Netzbetreiber, Vorjahr.
- **Daten-Import:** Upload, Tabellenblattwahl, Rohdatenvorschau, erkannte und manuelle Spaltenzuordnung.
- **Datenqualität:** Importprotokoll, Duplikate, fehlende/ungültige Werte, Zuordnungsstatus (automatisch/Prüfbedarf/
  nicht zugeordnet), Abdeckung je Monat und Netzbetreiber, herunterladbare Prüfliste.
- **Methodik:** Quellen, Lizenz, Verfahren, alle Formeln, Grenzen der Aussagekraft.

**Globale Filter (Sidebar):** Zeitraum, aktueller Vergleichszeitraum (1/3/6/12 Monate), Netzbetreiber-Suche,
Beobachtungsliste (max. 20, „Alle sichtbaren auswählen“, „Auswahl löschen“, sitzungsbezogenes Merken), Bundesland,
Landkreis, Technologie, Netzebene, Status, Leistungsklasse, Top N, Mindestanzahl Anfragen, Mindestleistung,
nur sichere Netzbetreiberzuordnung, absolute/normalisierte Darstellung, Register-Bezugsdatum, geplante Einheiten.
Aktive Filter werden oberhalb jeder Seite angezeigt.

## 5. Lokal starten (Windows, ohne Vorkenntnisse)

1. **Python installieren:** <https://www.python.org/downloads/> → Python **3.11** herunterladen.
   Im Installer unbedingt **„Add python.exe to PATH“** anhaken, dann „Install Now“.
2. **Projekt entpacken**, z. B. nach `C:\Projekte\grid-connection-monitor`.
3. **Eingabeaufforderung öffnen:** Windows-Taste → `cmd` eingeben → Enter.
4. In den Projektordner wechseln:
   ```
   cd C:\Projekte\grid-connection-monitor
   ```
5. Virtuelle Umgebung anlegen und aktivieren (einmalig anlegen, danach nur aktivieren):
   ```
   py -3.11 -m venv .venv
   .venv\Scripts\activate
   ```
   Vor der Zeile steht nun `(.venv)`.
6. Abhängigkeiten installieren (einmalig, dauert 1–3 Minuten):
   ```
   pip install -r requirements.txt
   ```
7. Anwendung starten:
   ```
   streamlit run app.py
   ```
   Der Browser öffnet sich automatisch unter <http://localhost:8501>. Beenden mit **Strg + C** im Fenster.

Bei späteren Starts genügen Schritt 3, 4, `.venv\Scripts\activate` und `streamlit run app.py`.

*macOS/Linux:* `python3.11 -m venv .venv`, `source .venv/bin/activate`, dann wie oben.

## 6. Tests ausführen

```
pip install -r requirements-dev.txt
python -m pytest -q
```

Die Tests prüfen u. a. Zahlen- und Datumsumwandlung, kW→MW, Duplikate, Namensnormalisierung, konservatives
Fuzzy Matching, tolerante Suche, Zeitfenster, Konsistenz der Netzbetreiber-Tabelle, die Grid-Pressure-Index-Formel
(inkl. Extremwerte, unvollständige Komponenten, Mindestanzahl), BESS-Größenklassen und die Kennzeichnung der Beispieldaten.

**Manuelle Testcheckliste nach dem Start:**
1. Seite *Executive Overview* zeigt KPIs und Kernaussagen.
2. In der Sidebar „West“ suchen → 3 Treffer; „Alle sichtbaren auswählen“ → Auswahl erscheint auf allen Seiten.
3. Seite *Vergleich* → Darstellung „Normalisierte Entwicklung“ wählen; Link aus der Adresszeile in neuem Tab öffnen → gleiche Auswahl.
4. Bundesland „Saarland“ + Technologie „Windenergie“ → verständliche Hinweise statt Fehlern.
5. *Datenqualität* → „Prüfbedarf“-Einträge sichtbar; Prüfliste herunterladen.
6. *Daten-Import* → eigene CSV hochladen, Zuordnung prüfen, „Daten übernehmen“.

## 7. Veröffentlichen auf Streamlit Community Cloud

**Vorab prüfen – diese Dateien gehören NICHT in das öffentliche Repository:**
interne Kundenlisten · interne Unternehmensdaten · nicht freigegebene Exporte · Zugangsdaten · API-Schlüssel ·
personenbezogene Daten · interne Ansprechpartner · Account-Informationen · `.streamlit/secrets.toml`.
Die mitgelieferte `.gitignore` schließt typische Fälle aus, ersetzt aber keine eigene Kontrolle vor jedem Upload.
Die enthaltenen GFK-Daten sind zur Veröffentlichung freigegeben (Quellenangabe mit Link wird in der App angezeigt).

1. **GitHub-Konto anlegen:** <https://github.com/signup> → E-Mail bestätigen.
2. **Öffentliches Repository erstellen:** oben rechts „+“ → *New repository* → Name `grid-connection-monitor`,
   Sichtbarkeit **Public**, *Create repository*.
3. **Projektdateien hochladen:** *Add file → Upload files*. Den **Inhalt** des Projektordners per Drag & Drop hineinziehen,
   inklusive der Ordner `pages`, `src`, `config`, `data`, `scripts`, `tests`, `.streamlit`, `.github` und der Datei `.gitignore`.
   *Hinweis macOS:* Versteckte Ordner (`.github`, `.streamlit`) im Finder mit **Cmd + Shift + .** sichtbar machen.
   Falls der Browser-Upload den Ordner `.github` nicht übernimmt: im Repository *Add file → Create new file*, als Namen
   `.github/workflows/update_data.yml` eingeben und den Inhalt der Datei hineinkopieren. Unten *Commit changes* klicken.
4. **Kontrolle:** Im Repository darf **keine** Datei `.streamlit/secrets.toml` und keine interne Datei liegen.
5. **Automatische Datenaktualisierung einschalten:** Repository → *Settings → Actions → General* → unter
   *Workflow permissions* **„Read and write permissions“** wählen → *Save*. Dann *Actions* → „Daten aktualisieren“ →
   *Run workflow*. Der erste Lauf dauert 1–3 Stunden (MaStR-Export) und legt `data/mastr/mastr_aggregiert.csv.gz` an.
   Danach läuft er jeden Montag automatisch. Fehler zeigt GitHub unter *Actions* (rotes Kreuz → Protokoll).
6. **Streamlit Community Cloud öffnen:** <https://share.streamlit.io> → *Continue with GitHub* → Zugriff erlauben.
7. **App anlegen:** *Create app* → *Deploy a public app from GitHub*.
8. **Repository auswählen:** `…/grid-connection-monitor`, Branch `main`, *Main file path* = `app.py`.
9. **Python-Version:** unter *Advanced settings* **3.11** auswählen.
10. **Secrets (nur falls nötig):** unter *Advanced settings → Secrets* nach Vorlage `.streamlit/secrets.toml.example`.
    Für den Normalbetrieb ist nichts nötig.
11. **Deploy** klicken. Der erste Start dauert einige Minuten.
12. **Fehlerprotokolle prüfen:** In der laufenden App unten rechts *Manage app* → Log-Ansicht.
13. **App aktualisieren:** Jede Änderung im Repository (auch die der GitHub Action) lädt die App automatisch neu.
    Bei Problemen *Manage app* → *Reboot app*.
14. **Öffentliche URL teilen:** Adresse aus der Browserzeile (z. B. `https://<name>.streamlit.app`). Eine Vergleichsansicht
    lässt sich inklusive Auswahl teilen (Parameter `nb` im Link enthält nur Netzbetreibernamen).

**Nutzungsrechte:** MaStR-Daten stehen unter *Datenlizenz Deutschland – Namensnennung – Version 2.0* (Quellenangabe
„Marktstammdatenregister, © Bundesnetzagentur“, Änderungen kennzeichnen – beides zeigt die App an). Die GFK-Daten sind
freigegeben; die Quelle verlangt die Angabe „GFK Solar, Auswertung des Marktstammdatenregisters“ mit Link auf die Seite.

## 8. Datenstruktur und Import

**Importwege (Seite Methodik/Datenquellen zeigt den jeweils aktiven Weg, Datenstand, letzten Import, nächste Aktualisierung):**

| Weg | Beschreibung | Status |
|---|---|---|
| A – Manueller Upload | CSV/XLSX/ZIP/GZ auf der Seite *Daten-Import*; nur für die laufende Sitzung | umgesetzt |
| B – Öffentlicher Download | GitHub Action: MaStR-Gesamtdatenexport (`prepare_mastr.py`) wöchentlich, Ergebnis als Datei im Repository; zusätzlich optionaler Download-Link über Secrets (Timeout, Retry, Rate-Limit, Cache 24 h) | umgesetzt |
| C – Offizielle API | nicht umgesetzt (GFK ohne API; MaStR-Webdienste nur mit Registrierung und Schlüssel); keine Endpunkte erfunden | spätere Erweiterung |

**Prüfdauer-Datei (`data/mastr/mastr_pruefdauer.csv.gz`, Rückfall `data/gfk/*.csv`):** Rang; Netzbetreiber MaStR-Nr; Netzbetreiber; Bundesland; Stand; Prüfdauer Median/Q25/Q75 (Tage);
Ungeprüft-Anteil (%); Geprüfte Anlagen; Technologie; Quelle.
**MaStR-Datei (`data/mastr/mastr_aggregiert.csv.gz`):** Netzbetreiber; Netzbetreiber MaStR-Nr; Bundesland; Landkreis;
Inbetriebnahmemonat; Registrierungsmonat; Technologie; Untertyp; Status; Größenklasse; Anzahl Einheiten; Leistung MW.
Größenklassen: unter 30 kW · 30 kW–1 MW · 1–10 MW · 10–50 MW · 50–100 MW · ab 100 MW (daraus leitet die App Leistungs-
und BESS-Klassen ab). Medianwerte je Einheit sind bei verdichteten Daten nicht berechenbar und werden als „–“ gezeigt.

**Standardfelder Netzanschlussdaten:** Netzbetreiber*, Datum/Berichtszeitraum*, Anzahl Anfragen (empfohlen), offene/
abgeschlossene Anfragen, Bearbeitungszeit, Leistung (MW oder kW), Technologie, Bundesland, Region, Netzebene, Status,
Quelle, Veröffentlichungsdatum. (*Pflicht)

**Standardfelder MaStR:** MaStR-Nummer, Energieträger*, Speicher-/Batterietechnologie, Art der Solaranlage, Lage
(Wind an Land/auf See), Brutto-/Nettonennleistung* (kW oder MW), Inbetriebnahme-/Registrierungsdatum*, Betriebsstatus,
Bundesland, Landkreis, Gemeinde, PLZ, Anschlussnetzbetreiber (+ ID). Betreibernamen von Anlagen werden nicht verwendet.

**Leistungsspalte:** PV und Wind = Bruttoleistung, Batteriespeicher = Nettonennleistung (änderbar in
`config/technology_mapping.yaml`). Einheiten mit Status „In Planung“ zählen standardmäßig nicht als Zubau.

**Bereinigung:** Rohdaten bleiben unverändert; Duplikate, fehlende Pflichtwerte, negative/ungültige Zahlen, unbekannte
Technologien werden protokolliert (Seite *Datenqualität*, Prüfliste mit Zeilennummern der Originaldatei).

**Netzbetreiber-Zuordnung:** ID → normalisierter Name → Alias-Tabelle → Fuzzy Matching.
Score ≥ 95 automatisch, 85–94 *Prüfbedarf* (nicht übernommen), < 85 nicht zugeordnet. Bestätigte Fälle in
`config/operator_aliases.csv` eintragen (`alias;canonical;hinweis`).

## 9. Kennzahlen (KPIs)

| Kennzahl | Definition | Art |
|---|---|---|
| Anfragen aktuell | Summe der Anfragen in den letzten N Monaten des Zeitraums (N wählbar, Standard 3) | Datenwert |
| Veränderung Vorperiode | (aktuell − gleich lange Periode davor) / Periode davor | Datenwert |
| Veränderung Vorjahr | ggü. gleichem Zeitraum 12 Monate früher; „–“ wenn nicht vorhanden | Datenwert |
| Angefragte Leistung | Summe der Leistungsangaben (MW) | Datenwert |
| Erfasste Netzbetreiber | Anzahl Netzbetreiber mit Anfragedaten im Zeitraum | Datenwert |
| Höchste Aktivität | Netzbetreiber mit den meisten Anfragen im aktuellen Zeitraum | Datenwert |
| Stärkstes Wachstum | höchste Veränderung ggü. Vorperiode bei ≥ 20 Anfragen in der Vorperiode | Datenwert |
| Marktanteil | Anteil an allen **erfassten** Anfragen der Filterauswahl | Proxy |
| Ø monatliche Veränderung | geometrisches Mittel zwischen Ø der ersten und letzten 3 Monate | Proxy |
| PV-/Wind-/BESS-Zubau | Einheiten/MW im Register, sicher dem Netzbetreiber zugeordnet | Datenwert |
| Datenvollständigkeit | Anteil der Monate mit Anfragedaten | Datenwert |
| BESS-Größenklassen | < 30 kW, 30 kW–1 MW, 1–10 MW, ≥ 10 MW (analytisch, nicht amtlich) | Proxy |
| Grid Pressure Index | siehe unten | Modell |

Zahlenformat: deutsche Tausendertrennzeichen, MW mit einer Nachkommastelle, Prozent mit einer Nachkommastelle.

## 10. Grid Pressure Index

```
Teil-Score          = Perzentilrang unter allen Netzbetreibern der Filterauswahl × 100
Grid Pressure Index = ( 0,45 × Vorgangsvolumen-Score
                      + 0,25 × Wachstums-Score     (nur bei ≥ 10 Vorgängen in der Vorperiode)
                      + 0,20 × BESS-Score          (BESS-Zubau MW, letzte 12 Monate)
                      + 0,10 × Wind/PV-Groß-Score  (Wind + PV ab 1 MW, MW, letzte 12 Monate)
                      + 0,25 × Prüfdauer-Score     (Median der Prüfdauer; länger = höher) )
                      / Summe der Gewichte der verfügbaren Komponenten
```

- Die Prüfdauer-Komponente ist eine Ergänzung zu den vorgegebenen vier Komponenten, weil die öffentlichen Daten
  Bearbeitungsdauern liefern.
- **Keine Doppelzählung:** Kleine PV-Anlagen gehen nur über das Vorgangsvolumen ein; die Komponente „Wind- und
  PV-Großanlagen“ zählt nur PV-Einheiten ab 1 MW. Gewicht 0 in `config/settings.yaml` schaltet sie ab.
- Mit einem Prüfdauer-Stand und ohne Zubaudaten basiert der Index auf Vorgangsvolumen und Prüfdauer und ist als „unvollständig“
  gekennzeichnet; mit mehreren Ständen und MaStR-Daten kommen Wachstum und Zubau hinzu.
- Weniger als 2 Komponenten oder weniger als 5 vergleichbare Netzbetreiber → kein Index (grau).
- Kategorien: 80–100 sehr hohe, 60–<80 hohe, 40–<60 mittlere, 20–<40 geringe, 0–<20 sehr geringe Aktivität.

> Eine hohe Aktivität beziehungsweise ein hoher Grid Pressure Index ist ein analytischer Indikator und kein Nachweis
> einer physikalischen Netzüberlastung oder eines Bearbeitungsstaus.

## 11. Datenschutz und Nutzungsrechte

- Keine internen Kundenlisten, keine Kennzeichnung von Unternehmen als Kunde/Nichtkunde, keine Ansprechpartner,
  keine Zugangsdaten im Code. Secrets nur über `.streamlit/secrets.toml` bzw. die Secrets-Verwaltung der Cloud.
- Die Beobachtungsliste existiert nur in der Browser-Sitzung (und optional im Link). Es werden keine Auswahllisten,
  Gründe oder Nutzerdaten gespeichert oder protokolliert. Gemerkte Auswahlen verschwinden beim Schließen des Tabs.
- Hochgeladene Dateien bleiben nur im Arbeitsspeicher der Sitzung.
- Jede Seite zeigt Quelle, Importweg, Datenstand und Lizenzhinweis; Proxy- und Modellwerte sind gekennzeichnet.
- Beispieldaten sind auf jeder Seite als synthetisch markiert.

## 12. Prüfprotokoll

Vor Auslieferung geprüft (automatisiert mit `pytest` und Streamlit `AppTest` sowie im Browser):

| Prüfpunkt | Ergebnis |
|---|---|
| Anwendung startet (lokal, `streamlit run app.py`) | ✔ |
| Alle Imports vorhanden, alle 9 Seiten laufen ohne Ausnahme | ✔ |
| Dateinamen und Seitenstruktur stimmen mit `st.navigation` überein | ✔ |
| Filter und Suche (inkl. Tippfehler, Umlaute) | ✔ |
| Auswahl bleibt über `st.session_state` beim Seitenwechsel erhalten; Link-Parameter `nb` stellt Auswahl wieder her | ✔ |
| Leere Auswahl, 1, 3 und 14 Netzbetreiber (Heatmap-Umschaltung > 10) | ✔ |
| Leere Filterergebnisse, fehlende Pflichtspalten, leere Datei, ungültige Werte → verständliche Hinweise | ✔ |
| Grid Pressure Index rechnerisch korrekt (Unit-Tests mit Handrechnung) | ✔ |
| Keine realen Unternehmensnamen mit erfundenen Zahlen in Beispieldaten | ✔ |
| GFK-Daten vollständig: 609 Netzbetreiber, Summe 1.186.869 Anlagen = Wert der Quelle (Test) | ✔ |
| MaStR-Verdichtung an Mini-Datenbank im open-mastr-Schema (Test); Lauf gegen den echten Export | ⚠ noch offen (erster Action-Lauf) |
| Prüfdauer aus MaStR (Filter 2–100 kWp, seit 2024, Median/Quartile, Ungeprüft-Anteil) an Mini-Datenbank getestet; Abgleich mit GFK-Werten nach erstem Lauf | ⚠ noch offen (erster Action-Lauf) |
| CSV- und Excel-Exporte erzeugen gültige Dateien mit Datum und Filterkontext im Namen | ✔ |

## 13. Spätere Erweiterung

- Eigene Prüfdauer-Auswertung direkt aus dem MaStR (Felder Netzbetreiberprüfung Status/Datum) für Speicher und Wind.
- Eindeutige Netzbetreiber-ID (MaStR-Nr. des Netzbetreibers) in beiden Quellen nutzen.
- Historisierung mehrerer Datenstände in DuckDB/SQLite für echte Zeitreihen von Veröffentlichungen.
- Netzgebietsgeometrien nur aus öffentlich verfügbaren, lizenzierten Geodaten.
- Benachrichtigungen bei starken Veränderungen in der Beobachtungsliste.

---

Datenquelle für Registerdaten (bei echter Nutzung): Marktstammdatenregister, © Bundesnetzagentur,
Datenlizenz Deutschland – Namensnennung – Version 2.0 (dl-de/by-2-0); eigene Berechnung und Darstellung.
