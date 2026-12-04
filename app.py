"""Grid Connection Monitor Germany - Einstiegspunkt.

Start lokal:   streamlit run app.py
Die Seitennavigation erfolgt über st.navigation. Filter und Netzbetreiber-Auswahl werden hier
(im Einstiegspunkt) gerendert und bleiben dadurch beim Seitenwechsel erhalten.
"""
from __future__ import annotations

import streamlit as st

from src.context import build_context
from src.data_loader import MODE_DEMO, MODE_REAL, DataSourceError, get_datasets
from src.filters import render_sidebar, sync_query_params
from src.ui import inject_css
from src.utils import settings

APP = settings().get("app", {})

st.set_page_config(
    page_title=APP.get("title", "Grid Connection Monitor Germany"),
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_css()

pages = {
    "Überblick": [
        st.Page("pages/0_Engpass_Monitor.py", title="Engpass-Monitor", icon="🚦", default=True),
        st.Page("pages/1_Executive_Overview.py", title="Executive Overview", icon="📊", url_path="overview"),
        st.Page("pages/8_Operator_Search.py", title="Netzbetreiber-Suche & Profil", icon="🔍",
                url_path="netzbetreiber"),
        st.Page("pages/2_Network_Operator_Ranking.py", title="Netzbetreiber-Ranking", icon="🏁",
                url_path="ranking"),
        st.Page("pages/3_Operator_Comparison.py", title="Netzbetreiber-Vergleich", icon="⚖️",
                url_path="vergleich"),
    ],
    "Trends": [
        st.Page("pages/4_Market_Trends.py", title="Markttrends", icon="📈", url_path="markttrends"),
        st.Page("pages/5_BESS_Monitor.py", title="BESS Monitor", icon="🔋", url_path="bess"),
    ],
    "Daten & Methodik": [
        st.Page("pages/9_Data_Import.py", title="Daten-Import", icon="📥", url_path="import"),
        st.Page("pages/6_Data_Quality.py", title="Datenqualität", icon="🧪", url_path="datenqualitaet"),
        st.Page("pages/7_Methodology.py", title="Methodik", icon="📘", url_path="methodik"),
    ],
}
navigation = st.navigation(pages)

with st.sidebar:
    st.markdown(f"**⚡ {APP.get('title', 'Grid Connection Monitor Germany')}**")
    st.caption(APP.get("subtitle", ""))
    st.radio("Datenbasis", [MODE_REAL, MODE_DEMO], key="data_mode", horizontal=False,
             help="Echte Daten: GFK-Netzanschluss-Monitor und – sofern aufbereitet – Marktstammdatenregister. "
                  "Demo: vollständig synthetische Testdaten, um alle Funktionen auszuprobieren.")

try:
    datasets = get_datasets()
except DataSourceError as exc:
    st.error(f"Die Daten konnten nicht geladen werden: {exc}")
    st.stop()
except Exception as exc:  # noqa: BLE001 - App darf nicht vollständig abstürzen
    st.error("Beim Aufbereiten der Daten ist ein unerwarteter Fehler aufgetreten. "
             "Bitte Datei und Spaltenzuordnung auf der Seite 'Daten-Import' prüfen.")
    with st.expander("Technische Details"):
        st.exception(exc)
    st.stop()

for key, missing in (("gfk", datasets.gfk_missing), ("mastr", datasets.mastr_missing)):
    meta = datasets.meta.get(key, {})
    if missing and meta.get("import_path") != "Beispieldaten":
        st.warning(f"{meta.get('name', key)}: Die Datei kann nicht verwendet werden ("
                   + "; ".join(m.rstrip(".") for m in missing)
                   + "). Bitte auf der Seite 'Daten-Import' die Spaltenzuordnung prüfen oder zu den Beispieldaten zurückkehren.",
                   icon="⚠️")

filters = render_sidebar(datasets)
sync_query_params()
st.session_state["_ctx"] = build_context(datasets, filters)

with st.sidebar:
    st.divider()
    st.caption("Neutrales Marktbeobachtungsinstrument auf Basis öffentlicher bzw. freigegebener Daten. "
               "Ausgewählte Netzbetreiber werden nicht gespeichert.")

navigation.run()
