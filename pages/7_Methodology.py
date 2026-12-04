"""Seite 7: Methodik - Datenquellen, Berechnungen, Grenzen der Aussagekraft."""
import pandas as pd
import streamlit as st

from src.context import get_context
from src.scoring import formula_text, gpi_config
from src.ui import GPI_DISCLAIMER, page_header, source_box
from src.utils import fmt_date, fmt_number, load_yaml, settings

ctx = get_context()
cfg = settings()
page_header("Methodik", "Datenquellen, Berechnungen und Grenzen der Aussagekraft")

st.header("1. Datenquellen")
for key, src in load_yaml("sources.yaml").items():
    meta = ctx.ds.meta.get(key, {})
    st.markdown(f"**{src.get('name')}**")
    st.markdown(src.get("description", ""))
    st.markdown(
        f"- Lizenz / Nutzung: {src.get('license')}\n"
        f"- Veröffentlichungsfähig (Einschätzung, vor Nutzung prüfen): {'ja, mit Quellenangabe' if src.get('publishable') else 'nicht eindeutig geklärt – nicht als veröffentlichungsfähig behandeln'}\n"
        f"- Importwege: {', '.join({'upload': 'manueller Upload', 'download': 'öffentlicher Download-Link (optional)'}.get(p, p) for p in src.get('import_paths', []))}\n"
        f"- Aktualisierungsrhythmus: {src.get('update_rhythm')}\n"
        f"- Aktuell geladen: {meta.get('import_path')} ({meta.get('origin')}), Datenstand {fmt_date(meta.get('data_stand'))}"
        + (f"\n- Weitere Informationen: {src.get('info_url')}" if src.get("info_url") else "")
    )
st.markdown(
    "**Importwege:** Einzige Primärquelle ist der MaStR-Gesamtdatenexport der Bundesnetzagentur. Eine GitHub Action "
    "(`.github/workflows/update_data.yml`) lädt ihn wöchentlich; `scripts/prepare_mastr.py` berechnet daraus zwei "
    "kleine Dateien in `data/mastr/`: die Prüfdauer der Netzbetreiber (`mastr_pruefdauer.csv.gz`) und den Zubau "
    "(`mastr_aggregiert.csv.gz`). Solange noch keine eigene Prüfdauer-Datei vorliegt, wird ersatzweise der zur "
    "Veröffentlichung freigegebene Stand des GFK-Netzanschluss-Monitors (`data/gfk/`) angezeigt – er beruht auf "
    "denselben Registerdaten. Zusätzlich ist ein manueller Upload möglich. Eine API-Anbindung gibt es nicht: Die "
    "MaStR-Webdienste erfordern Registrierung und API-Schlüssel."
)

st.header("2. Importverfahren und Datenbereinigung")
st.markdown("""
- **Formate:** CSV (Trennzeichen und Zeichenkodierung werden erkannt), Excel (.xlsx, mehrere Tabellenblätter), ZIP mit CSV/Excel.
- **Spaltenerkennung:** Bekannte Bezeichnungen werden automatisch zugeordnet (`config/column_mapping.yaml`); bei Bedarf manuell auf der Seite *Daten-Import*.
- **Rohdaten bleiben unverändert:** Die Bereinigung arbeitet auf einer Kopie im Arbeitsspeicher.
- **Zahlen:** Deutsche und englische Formate („1.234,5“ / „1234.5“) werden erkannt; ungültige Werte werden als fehlend behandelt.
- **Leistung:** Einheitlich in MW (1 MW = 1.000 kW). Negative Leistungswerte gelten als ungültig.
- **Datumswerte:** Unterschiedliche Formate (z. B. 2025-03, 01.03.2025, Q1 2025, Excel-Seriennummern) werden vereinheitlicht und dem Monatsanfang zugeordnet.
- **Duplikate:** Identische Zeilen und doppelte MaStR-Nummern werden entfernt und protokolliert.
- **Unbekannte Technologien:** werden als „Sonstige“ geführt und auf der Seite *Datenqualität* ausgewiesen.
""")

st.header("3. Namensnormalisierung und Verknüpfung der Quellen")
nm = cfg.get("name_matching", {})
st.markdown(f"""
Verbindungsschlüssel (in dieser Reihenfolge): eindeutige Netzbetreiber-ID (falls in beiden Quellen vorhanden) →
normalisierter Netzbetreibername → Alias-Tabelle (`config/operator_aliases.csv`) → Fuzzy Matching (RapidFuzz).

Normalisierung: Kleinbuchstaben, Umlaute (ä → ae, ß → ss), Entfernen von Rechtsformen (GmbH, AG, SE, GmbH & Co. KG, eG …),
Satzzeichen und überzähligen Leerzeichen.

Fuzzy Matching ist bewusst konservativ: Bewertet wird das Minimum aus dem Vergleich der vollständigen Namen und dem Vergleich
der unterscheidenden Namensbestandteile (ohne allgemeine Begriffe wie „Netz“ oder „Stadtwerke“).

| Score | Behandlung |
|---|---|
| ab {nm.get('auto_threshold', 95)} | automatische Zuordnung |
| {nm.get('review_threshold', 85)} bis {nm.get('auto_threshold', 95) - 1} | Prüfbedarf – **keine** automatische Übernahme |
| unter {nm.get('review_threshold', 85)} | nicht zugeordnet |

Netzgebiet/Region dient nur als sekundäre Information, das Bundesland nur als grober Fallback für regionale Auswertungen.
""")

st.header("4. Kennzahlen")
a = cfg.get("analysis", {})
st.markdown(f"""
| Kennzahl | Berechnung | Art |
|---|---|---|
| Vorgänge aktuell | Summe der Vorgänge in den letzten N Monaten des gewählten Zeitraums; bei Stichtagsdaten (Prüfdauer-Auswertung) der jüngste Stand | Datenwert |
| Prüfdauer (Median) | Tage von der MaStR-Registrierung bis zur abgeschlossenen Netzbetreiberprüfung, Median je Netzbetreiber (Quelle: MaStR, eigene Berechnung) | Datenwert |
| Spanne 25–75 % | 25-%- und 75-%-Quartil der Prüfdauer je Netzbetreiber (Quelle: MaStR, eigene Berechnung) | Datenwert |
| Ungeprüft-Anteil | Anteil ungeprüfter Anlagen mit Registrierung vor mind. sechs Monaten (Quelle: MaStR, eigene Berechnung) | Datenwert |
| Prüfdauer (Median der Netzbetreiber) | Median über die Netzbetreiber-Mediane der Auswahl – ungewichtet, daher nicht identisch mit dem anlagengewichteten Bundeswert der Quelle | Proxy |
| Veränderung Vorperiode | (aktuell − gleich lange Periode davor) / Periode davor | Datenwert |
| Veränderung Vorjahr | (aktuell − gleicher Zeitraum 12 Monate früher) / Vorjahreszeitraum; „–“ wenn keine Vorjahresdaten | Datenwert |
| Angefragte Leistung | Summe der angegebenen Leistung (MW), sofern in den Netzanschlussdaten vorhanden | Datenwert |
| Marktanteil | Anteil an allen erfassten Vorgängen der aktuellen Filterauswahl (nicht am Gesamtmarkt) | Proxy |
| Ø monatliche Veränderung | geometrisches Mittel zwischen Ø der ersten 3 und Ø der letzten 3 Monate (mind. 6 Monate) | Proxy |
| Stärkstes Wachstum | höchste Veränderung ggü. Vorperiode, nur bei mind. {a.get('min_requests_for_growth_ranking', 20)} Vorgängen in der Vorperiode | Datenwert |
| PV-/Wind-/BESS-Zubau | Einheiten bzw. Leistung im Register mit Bezugsdatum im Zeitraum, die dem Netzbetreiber sicher zugeordnet sind | Datenwert |
| Datenvollständigkeit | Anteil der Monate des Zeitraums, für die Vorgangsdaten vorliegen | Datenwert |
| Grid Pressure Index | siehe Abschnitt 5 | Modellierter Index |

**Leistungsspalte im Register:** Photovoltaik und Wind = Bruttoleistung (bei PV installierte Modulleistung), Batteriespeicher =
Nettonennleistung (Wechselrichterleistung); bei fehlendem Wert wird die jeweils andere Spalte verwendet.
**Installiert vs. geplant:** Standardmäßig werden Einheiten mit Status „In Planung“ nicht als Zubau gezählt.
""")

st.header("5. Engpass-Monitor (Startseite)")
st.markdown(f"""
Der Engpass-Monitor zeigt, bei welchen Netzbetreibern sich **offene Netzbetreiberprüfungen** stauen und ob der
Rückstau wächst. Grundlage ist der MaStR-Gesamtdatenexport: Für jede Einheit (PV ab 2 kW, Wind, Batteriespeicher;
ohne Anlagen in Planung, registriert seit 01.01.2023) sind Registrierungsdatum und – falls abgeschlossen – das Datum der
Netzbetreiberprüfung bekannt. Daraus wird für jedes Monatsende ab Januar 2024 rekonstruiert, wie viele Einheiten
registriert, aber noch nicht geprüft waren.

| Kennzahl | Definition | Kennzeichnung |
|---|---|---|
| Offen > 60 Tage | registriert vor mehr als 60 Tagen, Prüfung zum Stichtag nicht abgeschlossen | Datenwert |
| Veränderung | Offen > 60 Tage zum Datenstand ggü. dem Monatsende vor drei Monaten | Datenwert |
| Abbauzeit | Offen > 60 Tage ÷ Ø abgeschlossene Prüfungen je Monat (letzte drei vollständige Monate) | Berechnung |
| Prüfdauer zuletzt | Median der Prüfdauer der in den letzten drei Monaten abgeschlossenen Prüfungen (gewichtet) | Datenwert |
| Status | regelbasiert (akut / wächst / beobachten / unauffällig / sinkt), Schwellen in `config/settings.yaml` | Modell |
| Engpass-Indikator | Mittelwert der Perzentilränge aus Abbauzeit, Veränderung und Anteil offener Prüfungen | Modellierter Index |

Rekonstruierte Vergangenheitswerte beruhen auf dem aktuellen Registerstand; später gelöschte oder geänderte Einträge
fehlen. Offene Prüfungen belegen keinen physikalischen Netzengpass.
""")

st.header("6. Grid Pressure Index")
g = gpi_config()
st.markdown("Der Grid Pressure Index ist ein **modellierter, neutraler Aktivitätsindikator** zwischen 0 und 100.")
st.code(formula_text(g) + "\n\nTeil-Score = Perzentilrang des Netzbetreibers unter allen Netzbetreibern der Filterauswahl × 100", language=None)
w = g["weights"]
st.markdown(f"""
| Komponente | Gewicht | Grundlage |
|---|---|---|
| Vorgangsvolumen | {fmt_number(w.get('requests', 0) * 100)} % | Vorgänge im aktuellen Zeitraum |
| Wachstum | {fmt_number(w.get('growth', 0) * 100)} % | Veränderung ggü. Vorperiode (nur ab {a.get('min_base_requests_for_growth', 10)} Vorgängen in der Vorperiode) |
| BESS-Zubau | {fmt_number(w.get('bess', 0) * 100)} % | Batteriespeicher-Zubau (MW) im zugeordneten Gebiet, letzte {a.get('zubau_window_months', 12)} Monate |
| Wind- und PV-Großanlagen | {fmt_number(w.get('renewables', 0) * 100)} % | Zubau Wind und PV ab 1 MW je Einheit (MW) im zugeordneten Gebiet, letzte {a.get('zubau_window_months', 12)} Monate |
| Prüfdauer | {fmt_number(w.get('processing', 0) * 100)} % | Median der Prüfdauer (Tage); längere Prüfdauer = höherer Score |

Die Prüfdauer-Komponente ergänzt die vorgegebenen vier Komponenten, weil öffentliche Daten Bearbeitungsdauern statt
Anfragezahlen liefern. **Keine Doppelzählung:** Alle Komponenten stammen aus dem Marktstammdatenregister. Kleine
PV-Anlagen (2–100 kWp) gehen nur über das Vorgangsvolumen ein; die Komponente „Wind- und PV-Großanlagen“ zählt deshalb
nur PV-Einheiten ab 1 MW. Alle Gewichte werden durch die Summe der Gewichte der verfügbaren Komponenten geteilt, der Index
bleibt also zwischen 0 und 100. Mit nur einem Prüfdauer-Stand und ohne Zubaudaten stützt sich der Index auf
Vorgangsvolumen und Prüfdauer und wird als „unvollständig“ gekennzeichnet.

- Perzentilränge sind robust gegenüber Extremwerten: Nur die Rangfolge zählt, nicht der Abstand.
- Fehlen Komponenten, werden die verbleibenden Gewichte neu skaliert; die Berechnung wird als „unvollständig“ gekennzeichnet.
- Bei weniger als {g['min_components']} verfügbaren Komponenten wird kein Index berechnet (grau: unzureichende Datengrundlage).
- Eine Komponente wird erst ab {g['min_operators']} vergleichbaren Netzbetreibern berechnet.
- Gewichte und Schwellen sind in `config/settings.yaml` änderbar.
""")
st.dataframe(pd.DataFrame([{"Bereich": f"ab {lo}", "Kategorie": lbl} for lo, lbl, _ in g["categories"]]), hide_index=True)
st.warning(GPI_DISCLAIMER)

st.header("7. Grenzen der Aussagekraft und bekannte Datenlücken")
st.markdown("""
- **Anschlussanfrage ≠ registrierte Anlage ≠ Inbetriebnahme.** Eine Anschlussanfrage ist ein früher Prozessschritt; viele Vorgänge
  führen nie zu einer Anlage. Registrierung im MaStR und tatsächliche Inbetriebnahme sind spätere, unterschiedliche Zeitpunkte.
- **Hohe Anschlussaktivität ≠ physikalischer Netzengpass.** Viele Vorgänge können auch auf ein großes Netzgebiet, gute
  Standortbedingungen oder effiziente Bearbeitung hindeuten. Netzauslastung und Kapazitäten sind nicht Teil der Daten.
- Die Prüfdauer-Daten zählen **geprüfte Anlagen (registriert seit 01.01.2024; PV nur 2–100 kWp)**, keine Netzanschlussbegehren.
  Die Methodik folgt dem GFK-Netzanschluss-Monitor; Abweichungen zu dessen Werten sind durch Datenstand und
  Detailregeln möglich.
  Die Prüfdauer misst die Registerprüfung, nicht die Gesamtdauer bis zum Zählertausch. Bei erneuter Prüfung (z. B. nach
  Datenänderung) wird das Prüfdatum überschrieben. Netzbetreiber mit weniger als 150 geprüften Anlagen fehlen im Ranking.
- Die Prüfdauer-Werte sind Stichtagsbestände (ein Stand je Monat). Über mehrere Stände wird je Netzbetreiber der jüngste Stand verwendet, nicht summiert;
  Veränderungen zwischen Ständen zeigen den Zuwachs geprüfter Anlagen.
- Nachmeldungen im Register: Die jüngsten Monate sind häufig noch unvollständig und werden nachträglich ergänzt.
- Die Zuordnung zu Netzbetreibern hängt von der Namensqualität ab; unsichere Zuordnungen werden nicht verwendet.
- Die Bundesland-Karte zeigt ungefähre Landesmittelpunkte, keine Netzgebiete. Netzgebietsgrenzen werden nicht erfunden.
""")

st.header("8. Aktualisierung")
st.markdown(f"""
- Marktstammdatenregister: wöchentlich per GitHub Action (Gesamtdatenexport → `data/mastr/mastr_pruefdauer.csv.gz`
  und `data/mastr/mastr_aggregiert.csv.gz`). Je Monat bleibt ein Prüfdauer-Stand erhalten, so entsteht eine Zeitreihe.
- GFK-Netzanschluss-Monitor (Stand 01.10.2026): nur Ersatzanzeige, bis die erste eigene Auswertung vorliegt.
  Optional ein öffentlicher Download-Link (Secrets), der nach {fmt_number(cfg.get('download_cache_ttl_seconds', 86400) / 3600)} Stunden neu abgerufen wird.
- Verarbeitete Daten werden {fmt_number(cfg.get('cache_ttl_seconds', 21600) / 3600)} Stunden zwischengespeichert.
""")

st.header("9. Datenschutz und Feedback")
st.markdown(f"""
- Ausgewählte Netzbetreiber (Beobachtungsliste) werden nur in der laufenden Sitzung gehalten und optional im Link übertragen.
  Es werden keine Auswahllisten, Gründe oder Nutzerdaten gespeichert.
- Hochgeladene Dateien bleiben nur für die laufende Sitzung im Arbeitsspeicher. Bitte keine vertraulichen oder
  personenbezogenen Daten in die öffentliche Anwendung hochladen.
- {cfg.get('app', {}).get('feedback_hint', '')}
""")
source_box(ctx)
