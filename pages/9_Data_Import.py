"""Seite 9: Daten-Import - manueller Upload, Tabellenblattwahl, Spaltenzuordnung."""
from datetime import datetime

import pandas as pd
import streamlit as st

from src.context import get_context
from src.data_cleaning import detect_mapping, field_labels, mapping_config, missing_required
from src.data_loader import DataSourceError, configured_download_url, list_sheets, read_table
from src.ui import page_header, source_box
from src.utils import fmt_datetime

ctx = get_context()
page_header("Daten-Import", "Aktuelle Netzanschluss- und Registerdaten hochladen (CSV, Excel oder ZIP)")

st.warning(
    "**Datenschutz:** Diese Anwendung ist öffentlich. Hochgeladene Dateien werden nur für die laufende Sitzung im "
    "Arbeitsspeicher verarbeitet und nicht dauerhaft gespeichert. Laden Sie trotzdem **keine** vertraulichen, internen "
    "oder personenbezogenen Daten hoch – nur öffentlich zugängliche bzw. zur Veröffentlichung freigegebene Daten.",
    icon="🔒",
)

HINTS = {
    "gfk": "Neuer Stand des GFK-Netzanschluss-Monitors (Spalten wie in data/gfk/) oder eine vergleichbare Quelle. Pflicht: Netzbetreiber und Datum/Berichtszeitraum; "
           "empfohlen: Anzahl der Vorgänge. Fehlt die Anzahl, kann jede Zeile als ein Vorgang gezählt werden.",
    "mastr": "Verdichtete Datei aus scripts/prepare_mastr.py (mastr_aggregiert.csv.gz) oder ein gefilterter CSV-Export der "
             "öffentlichen MaStR-Einheitenübersicht (z. B. Speicher, Solar, Wind). "
             "Pflicht: Energieträger, Leistung (kW) und Inbetriebnahme- oder Registrierungsdatum; für die Verknüpfung: Anschlussnetzbetreiber.",
}
NAMES = {"gfk": "Netzanschlussdaten", "mastr": "Marktstammdatenregister"}

uploads = st.session_state.setdefault("uploads", {})
tabs = st.tabs([NAMES["gfk"], NAMES["mastr"]])

for tab, key in zip(tabs, ["gfk", "mastr"]):
    with tab:
        meta = ctx.ds.meta.get(key, {})
        st.caption(f"Aktuell verwendet: **{meta.get('import_path')}** – {meta.get('origin')} · Import: {fmt_datetime(meta.get('loaded_at'))}")
        st.markdown(HINTS[key])
        if configured_download_url(key):
            st.caption("Für diese Quelle ist ein öffentlicher Download-Link hinterlegt (Importweg B). Ein Upload hat Vorrang.")

        file = st.file_uploader(f"Datei für {NAMES[key]} hochladen", type=["csv", "txt", "xlsx", "xlsm", "zip", "gz"], key=f"up_{key}")
        if file is not None:
            data = file.getvalue()
            pending = st.session_state.setdefault("pending", {})
            if pending.get(key, {}).get("name") != file.name or pending.get(key, {}).get("size") != len(data):
                pending[key] = {"name": file.name, "bytes": data, "size": len(data)}

        pend = st.session_state.get("pending", {}).get(key)
        active = uploads.get(key)
        source = pend or active
        if source:
            sheets = list_sheets(source["bytes"], source["name"])
            sheet = None
            if sheets:
                default = sheets.index(active["sheet"]) if active and active.get("sheet") in sheets else 0
                sheet = st.selectbox("Tabellenblatt bzw. Datei im ZIP", sheets, index=default, key=f"sheet_{key}_{abs(hash(source['name'])) % 10**8}")
            try:
                raw = read_table(source["bytes"], source["name"], sheet)
            except DataSourceError as exc:
                st.error(str(exc))
                raw = None
            if raw is not None:
                st.markdown(f"**Vorschau der Rohdaten** ({len(raw):,} Zeilen, {len(raw.columns)} Spalten – unverändert)".replace(",", "."))
                st.dataframe(raw.head(8), width="stretch")

                auto = detect_mapping(list(raw.columns), key)
                base = active.get("mapping") if active and active.get("mapping") and active.get("name") == source["name"] else auto
                st.markdown("**Spaltenzuordnung** – automatisch erkannt, bei Bedarf anpassen")
                labels = field_labels(key)
                cfg = mapping_config(key)
                options = ["– nicht vorhanden –"] + list(raw.columns)
                mapping = {}
                cols = st.columns(3)
                for i, fld in enumerate(cfg.get("fields", {})):
                    current = base.get(fld)
                    idx = options.index(current) if current in options else 0
                    choice = cols[i % 3].selectbox(labels.get(fld, fld), options, index=idx, key=f"map_{key}_{fld}_{abs(hash(source['name'])) % 10**8}")
                    if choice != options[0]:
                        mapping[fld] = choice
                dupes = {v for v in mapping.values() if list(mapping.values()).count(v) > 1}
                if dupes:
                    st.warning("Eine Spalte ist mehreren Feldern zugeordnet: " + ", ".join(dupes))
                missing = missing_required(mapping, key)
                if missing:
                    st.error("Fehlende Pflichtangaben: " + ", ".join(missing) + ". Bitte passende Spalten auswählen.")
                elif key == "gfk" and "requests" not in mapping:
                    st.info("Keine Spalte für die Anzahl der Vorgänge gewählt: Jede Zeile wird als ein Vorgang gezählt.")

                if st.button("Daten übernehmen", type="primary", disabled=bool(missing), key=f"apply_{key}"):
                    uploads[key] = {"name": source["name"], "bytes": source["bytes"], "sheet": sheet,
                                    "mapping": mapping, "uploaded_at": datetime.now().isoformat(timespec="seconds")}
                    st.session_state.get("pending", {}).pop(key, None)
                    st.success("Daten übernommen. Alle Seiten verwenden jetzt die hochgeladene Datei.")
                    st.rerun()
        if active:
            if st.button("Zurück zu den Beispieldaten", key=f"reset_{key}"):
                uploads.pop(key, None)
                st.session_state.get("pending", {}).pop(key, None)
                st.rerun()

st.divider()
st.markdown("""
**Welche realen Dateien werden für die endgültige Anbindung benötigt?**
- *Netzanschlussdaten:* ein freigegebener Export mit Netzbetreiber, Berichtszeitraum und Anzahl (optional Leistung, Technologie,
  Bundesland, Netzebene, Status, Bearbeitungszeit). Vor einer Veröffentlichung müssen die Nutzungsrechte geklärt sein.
- *Marktstammdatenregister:* CSV-Exporte der öffentlichen Einheitenübersicht für Stromspeicher, Solar und Wind
  (inkl. „Name des Anschluss-Netzbetreibers“). Der vollständige Gesamtdatenexport (XML) sollte lokal vorverarbeitet werden.
- Optional: eine eindeutige Netzbetreiber-ID in beiden Quellen (z. B. MaStR-Nummer des Netzbetreibers) für eine sichere Verknüpfung.
""")
source_box(ctx)
