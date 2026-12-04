"""Netzbetreiber-Ranking nach Überlastung: Kapazität, Zugang, offene Prüfungen, Arbeitsvorrat."""
import numpy as np
import streamlit as st

from src import bottleneck as bn
from src.context import get_context
from src.data_loader import MODE_DEMO, data_mode
from src.exports import download_buttons
from src.filters import add_to_watchlist, max_watchlist
from src.ui import empty_state, source_box
from src.utils import fmt_date

ctx = get_context()
demo = data_mode() == MODE_DEMO
st.title("Netzbetreiber-Ranking")
st.caption("Alle Netzbetreiber im Vergleich: Wie viel kommt herein, wie viel wird typischerweise geprüft, wie viel ist offen?")
if demo:
    st.markdown('<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b>.</div>',
                unsafe_allow_html=True)

data, assessed = bn.filtered(ctx, demo)
if assessed.empty:
    empty_state("Die Daten zur Netzbetreiberprüfung sind noch nicht verfügbar. Zum Ausprobieren: Datenbasis „Demo“ wählen.")
    source_box(ctx)
    st.stop()

# Prüfdauer-Median (registriert seit 2024, PV 2–100 kWp) aus der Prüfdauer-Auswertung ergänzen
med = ctx.table_all.set_index("operator")["processing_days"] if not ctx.table_all.empty else None
assessed["median_all"] = assessed["operator"].map(med) if med is not None else np.nan

SORT = {
    "Status, dann Indikator": ("priority", True),
    "Überlastungs-Indikator": ("indicator", False), "Arbeitsvorrat": ("backlog_months", False),
    "Auslastung 3 Monate": ("load", False), "Auslastung 12 Monate": ("load_12m", False), "Offene Prüfungen": ("open", False), "Kapazität/Monat": ("capacity", False),
    "Zugang/Monat": ("inflow", False), "Veränderung offen": ("open_change", False),
}
c1, c2, c3, c4 = st.columns([2, 1.2, 1.2, 0.8])
query = c1.text_input("Netzbetreiber suchen", key="rank_search", placeholder="Name oder Namensbestandteil")
sort_label = c2.selectbox("Sortieren nach", list(SORT), key="rank_sort2")
min_open = c3.number_input("Mind. offene Prüfungen", min_value=0, value=0, step=50, key="rank_minopen")
asc = c4.toggle("Aufsteigend", value=False, key="rank_asc2")

view = assessed[assessed["open"] >= min_open]
if query:
    view = view[view["operator"].str.contains(query, case=False, na=False, regex=False)]
col, _ = SORT[sort_label]
if col == "priority":
    view = view.sort_values(["priority", "indicator"], ascending=[not asc, asc], na_position="last")
else:
    view = view.assign(_s=view[col].replace(np.inf, 1e12)).sort_values("_s", ascending=asc, na_position="last")
view = view.drop(columns="_s", errors="ignore").reset_index(drop=True)
view.insert(0, "rank", range(1, len(view) + 1))

st.markdown(f"**{len(view)} von {len(assessed)} Netzbetreibern** · Datenstand {fmt_date(assessed['stand'].iloc[0])}")
st.markdown(f'<div class="gcm-chips">{bn.status_chips(view)}</div>', unsafe_allow_html=True)
cols = ["rank", "status_label", "operator", "state", "open", "open60", "capacity", "inflow", "load", "load_12m", "backlog_months",
        "open_change", "median_recent", "median_all", "indicator"]
labels = {**bn.LABELS, "rank": "Rang", "median_all": "Prüfdauer Median seit 2024 (Tage)"}
show = view[cols].rename(columns=labels)
styler = bn.style_table(show, view, extra={"Prüfdauer Median seit 2024 (Tage)": lambda v: "–" if v != v else f"{v:.0f}",
                                          "Rang": "{:d}"})
event = st.dataframe(styler, hide_index=True, width="stretch", height=min(720, 36 * len(show) + 40),
                     on_select="rerun", selection_mode="multi-row", key="rank_table2")
st.caption(bn.explain_caption(None) + " · **Prüfdauer Median seit 2024** = Registrierung bis abgeschlossene Prüfung, "
           "PV 2–100 kWp (nur Netzbetreiber mit mind. 150 geprüften Anlagen).")
rows = event.selection.rows if event and hasattr(event, "selection") else []
names = view.iloc[rows]["operator"].tolist() if rows else []
b1, b2 = st.columns([1, 2])
b1.button(f"Zur Beobachtungsliste hinzufügen ({len(names)})", disabled=not names, on_click=add_to_watchlist,
          args=(names,), type="primary", width="stretch")
b2.caption(f"Zeilen markieren und hinzufügen (max. {max_watchlist()}). Die Auswahl wird nicht gespeichert.")

with st.expander("So wird bewertet"):
    st.markdown(bn.status_rules_md() + bn.LIMITS_MD)
download_buttons(show, "ranking_ueberlastung", "netzbetreiber", key="dl_rank2",
                 info={"Quelle": "Marktstammdatenregister, © Bundesnetzagentur, dl-de/by-2-0; eigene Berechnung"})
