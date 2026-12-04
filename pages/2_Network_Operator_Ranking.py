"""Seite 2: Netzbetreiber-Ranking mit Grid Pressure Index, Sortierung, Suche, Export und Auswahl."""
import pandas as pd
import streamlit as st

from src.context import get_context
from src.exports import download_buttons, labelled
from src.filters import add_to_watchlist, max_watchlist
from src.name_matching import search_operators
from src.ui import badge, empty_state, gpi_disclaimer, gpi_legend, page_header, period_caption, source_box, styled_table

ctx = get_context()
f, win = ctx.f, ctx.win
page_header("Netzbetreiber-Ranking", "Rangliste der erfassten Netzanschlussaktivität je Netzbetreiber", ctx)
if period_caption(win, ctx):
    st.caption(period_caption(win, ctx))
gpi_disclaimer()

table = ctx.table_view.copy()
if table.empty:
    empty_state()
    source_box(ctx)
    st.stop()

has_proc = table["processing_days"].notna().any()
label = ctx.count_label
SORT_OPTIONS = {
    **({"Prüfdauer (Median)": "processing_days", "Ungeprüft-Anteil": "unchecked_share"} if has_proc else {}),
    label: "requests_current",
    "Grid Pressure Index": "gpi",
    "Veränderung Vorperiode": "change_prev",
    "Veränderung Vorjahr": "change_yoy",
    "Leistung MW (aktuell)": "capacity_current_mw",
    "BESS-Zubau (MW)": "bess_mw",
}
c1, c2, c3 = st.columns([2, 1, 1])
query = c1.text_input("In der Tabelle suchen", placeholder="Netzbetreibername oder Namensbestandteil", key="rank_search")
sort_label = c2.selectbox("Sortieren nach", list(SORT_OPTIONS), key="rank_sort")
ascending = c3.toggle("Aufsteigend", value=False, key="rank_asc")

if query:
    hits = search_operators(query, table["operator"].tolist())
    table = table[table["operator"].isin(hits)]

table = table.sort_values(SORT_OPTIONS[sort_label], ascending=ascending, na_position="last").reset_index(drop=True)
total = len(table)
if f.top_n:
    table = table.head(f.top_n)
table.insert(0, "rank", range(1, len(table) + 1))

st.markdown(
    f"**{len(table)} von {total} Netzbetreibern** · Vorgänge/Leistung {badge('fakt')} · "
    f"Grid Pressure Index {badge('modell')}", unsafe_allow_html=True,
)
gpi_legend()

display_cols = (["rank", "operator", "state", "processing_days", "q25_days", "q75_days", "unchecked_share", "requests_current",
                 "change_prev", "change_yoy", "capacity_current_mw", "gpi", "gpi_category", "data_quality"] if has_proc else
                ["rank", "operator", "state", "requests_current", "change_prev", "change_yoy", "capacity_current_mw",
                 "processing_days", "q25_days", "q75_days", "unchecked_share", "gpi", "gpi_category", "data_quality"])
show = table[display_cols].copy()
show["span"] = [f"{q1:.0f}–{q3:.0f} T." if pd.notna(q1) and pd.notna(q3) else "–" for q1, q3 in zip(show["q25_days"], show["q75_days"])]
show = show.drop(columns=["q25_days", "q75_days"])
show.insert(show.columns.get_loc("processing_days") + 1, "span", show.pop("span"))
# Spalten ohne Werte (z. B. Leistung bei GFK-Daten) ausblenden
show = show.loc[:, [c for c in show.columns if c in ("rank", "operator", "gpi", "gpi_category", "data_quality") or show[c].notna().any() and not (show[c].astype(str) == "–").all()]]
show = show.rename(columns={
    "state": "Bundesland", "processing_days": "Prüfdauer Median (Tage)", "span": "Spanne 25–75 %",
    "unchecked_share": "Ungeprüft-Anteil",
    "rank": "Rang", "operator": "Netzbetreiber", "requests_current": label,
    "change_prev": "Veränderung Vorperiode", "change_yoy": "Veränderung Vorjahr",
    "capacity_current_mw": "Leistung MW", "gpi": "Grid Pressure Index", "gpi_category": "Aktivität",
    "data_quality": "Datenqualität",
})
styler = styled_table(
    show, int_cols=["Rang", label, "Prüfdauer Median (Tage)"], mw_cols=["Leistung MW"],
    pct_cols=["Veränderung Vorperiode", "Veränderung Vorjahr"], share_cols=["Ungeprüft-Anteil"], gpi_col="Grid Pressure Index",
    colors=table["gpi_color"],
)
event = st.dataframe(
    styler, hide_index=True, width="stretch", height=min(720, 36 * len(show) + 40),
    on_select="rerun", selection_mode="multi-row", key="rank_table",
)
selected_rows = event.selection.rows if event and hasattr(event, "selection") else []
selected_names = table.iloc[selected_rows]["operator"].tolist() if selected_rows else []

b1, b2 = st.columns([1, 2])
b1.button(
    f"Zur Beobachtungsliste hinzufügen ({len(selected_names)})", disabled=not selected_names,
    on_click=add_to_watchlist, args=(selected_names,), type="primary", width="stretch",
)
b2.caption(f"Zeilen in der Tabelle markieren und hinzufügen (max. {max_watchlist()} Netzbetreiber). "
           "Die Auswahl wird nicht gespeichert.")

with st.expander("Komponenten des Grid Pressure Index anzeigen"):
    comp = table[["operator", "requests_current", "request_growth", "bess_mw_gpi", "pv_wind_mw_gpi", "processing_days",
                  "score_requests", "score_growth", "score_bess", "score_renewables", "score_processing", "gpi",
                  "gpi_note"]].rename(columns={"processing_days": "Prüfdauer (Tage)", "score_processing": "Score Prüfdauer",
        "operator": "Netzbetreiber", "requests_current": "Vorgänge aktuell", "request_growth": "Wachstum (ab Mindestbasis)",
        "bess_mw_gpi": "BESS-Zubau MW (12 Mon.)", "pv_wind_mw_gpi": "PV+Wind-Zubau MW (12 Mon.)", "score_requests": "Score Vorgänge",
        "score_growth": "Score Wachstum", "score_bess": "Score BESS", "score_renewables": "Score PV/Wind", "gpi": "GPI",
        "gpi_note": "Berechnung"})
    st.dataframe(styled_table(comp, int_cols=["Vorgänge aktuell"], pct_cols=["Wachstum (ab Mindestbasis)"],
                              dec_cols=["BESS-Zubau MW (12 Mon.)", "PV+Wind-Zubau MW (12 Mon.)", "Score Vorgänge",
                                        "Score Wachstum", "Score BESS", "Score PV/Wind", "Score Prüfdauer", "GPI",
                                        "Prüfdauer (Tage)"]),
                 hide_index=True, width="stretch")
    st.caption("Scores = Perzentilrang × 100 unter allen Netzbetreibern der aktuellen Filterauswahl (ohne Einschränkung auf die Beobachtungsliste).")

export = labelled(table, ["rank", "operator", "state", "requests_current", "requests_previous", "requests_yoy",
                          "change_prev", "change_yoy", "capacity_current_mw", "processing_days", "q25_days", "q75_days",
                          "unchecked_share", "source_rank", "pv_mw", "wind_mw", "bess_mw",
                          "score_requests", "score_growth", "score_bess", "score_renewables", "score_processing", "gpi",
                          "gpi_category", "gpi_note", "completeness", "data_quality"])
download_buttons(export, "network_operator_ranking", f.context_slug(), "dl_rank", label="Ranking",
                 info={"Zeitraum aktuell": win.label_current(), "Hinweis": "Grid Pressure Index = modellierter Indikator, kein Nachweis eines Netzengpasses."})
source_box(ctx)
