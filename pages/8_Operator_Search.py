"""Netzbetreiber-Profil: Kapazität, Zugang, offene Prüfungen und Verlauf für einen Netzbetreiber."""
import numpy as np
import pandas as pd
import streamlit as st

from src import bottleneck as bn
from src import charts
from src.context import get_context
from src.data_loader import MODE_DEMO, data_mode
from src.exports import download_buttons
from src.filters import add_to_watchlist, max_watchlist, remove_from_watchlist
from src.name_matching import search_operators
from src.ui import empty_state, source_box
from src.utils import fmt_date, fmt_int, fmt_number, settings

ctx = get_context()
f = ctx.f
demo = data_mode() == MODE_DEMO
st.title("Netzbetreiber-Profil")
st.caption("Einen Netzbetreiber suchen und sehen, wie viel bei ihm herein kommt, wie viel er prüft und wie viel offen ist.")
if demo:
    st.markdown('<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b>.</div>',
                unsafe_allow_html=True)

raw = bn.load(demo)
if raw.empty:
    empty_state("Die Daten zur Netzbetreiberprüfung sind noch nicht verfügbar. Zum Ausprobieren: Datenbasis „Demo“ wählen.")
    source_box(ctx)
    st.stop()
assessed = bn.assess(raw)  # Bewertung relativ zu allen Netzbetreibern
names = sorted(assessed["operator"].tolist())

query = st.text_input("Netzbetreiber suchen", key="search_query", placeholder="Name oder Namensbestandteil, z. B. „Bochum“",
                      help="Groß-/Kleinschreibung, Umlaute und kleine Tippfehler werden toleriert.")
results = search_operators(query, names, threshold=settings().get("name_matching", {}).get("search_threshold", 80)) if query else names
if query and not results:
    st.warning("Kein passender Netzbetreiber gefunden.")
    st.stop()
current = st.session_state.get("profile_operator")
operator = st.selectbox("Netzbetreiber auswählen", results, index=results.index(current) if current in results else None,
                        placeholder="Netzbetreiber wählen …", key="profile_select")
if operator is None:
    st.info("Bitte oben einen Netzbetreiber suchen oder aus der Liste wählen.", icon="🔍")
    st.stop()
st.session_state["profile_operator"] = operator

row = assessed[assessed["operator"] == operator].iloc[0]
a, b = st.columns([3, 1])
a.subheader(operator)
a.markdown(f'<span class="gcm-chip" style="background:{row["status_color"]};color:{"white" if row["status"] in bn.WHITE_TEXT else "#1F2933"}">'
           f'{row["status_label"]}</span> &nbsp; {row["state"] or ""}', unsafe_allow_html=True)
if operator in f.watchlist:
    b.button("Aus Beobachtungsliste entfernen", on_click=remove_from_watchlist, args=(operator,), width="stretch")
else:
    b.button("Zur Beobachtungsliste hinzufügen", on_click=add_to_watchlist, args=([operator],), type="primary",
             width="stretch", disabled=len(f.watchlist) >= max_watchlist())

rank = int((assessed["indicator"] > row["indicator"]).sum() + 1) if pd.notna(row["indicator"]) else None
k = st.columns(4)
k[0].metric("Offene Prüfungen", fmt_int(row["open"]),
            delta=f"{'+' if row['open_change'] > 0 else ''}{fmt_int(row['open_change'])} ggü. Vorquartal", delta_color="inverse")
k[1].metric("Kapazität je Monat", fmt_int(row["capacity"]), help="Ø abgeschlossene Prüfungen je Monat, letzte 12 Monate.")
k[2].metric("Zugang je Monat", fmt_int(row["inflow"]), help="Ø neu registrierte Anlagen je Monat, letzte 3 Monate.")
k[3].metric("Auslastung 3 Mon. / 12 Mon.",
            " / ".join("–" if not np.isfinite(row[c]) else f"{fmt_number(row[c] * 100)} %" for c in ("load", "load_12m")),
            help="Zugang ÷ Kapazität, einmal mit dem Zugang der letzten 3 Monate, einmal mit dem Ø der letzten 12 Monate. "
                 "Über 100 %: Es kommt mehr herein, als typischerweise bearbeitet wird.")
k = st.columns(4)
k[0].metric("Arbeitsvorrat", "–" if not np.isfinite(row["backlog_months"]) else f"{fmt_number(row['backlog_months'], 1)} Monate",
            help="Offene Prüfungen ÷ Kapazität.")
k[1].metric("davon > 60 Tage offen", fmt_int(row["open60"]))
k[2].metric("Prüfdauer zuletzt", "–" if pd.isna(row["median_recent"]) else f"{fmt_int(row['median_recent'])} Tage",
            help="Median der in den letzten 3 Monaten abgeschlossenen Prüfungen (Registrierung bis Prüfung).")
k[3].metric("Rang Überlastungs-Indikator", f"{rank} von {int(assessed['indicator'].notna().sum())}" if rank else "–")

months_back = st.select_slider("Zeitraum", options=[12, 18, 24, 36], value=24, format_func=lambda m: f"letzte {m} Monate",
                               key="profile_months")
one = raw[(raw["operator"] == operator) & (raw["month"] >= raw["month"].max() - pd.DateOffset(months=months_back - 1))]
st.plotly_chart(bn.operator_figure(one, row), width="stretch", config=charts.plotly_config("profil_verlauf"))
st.caption("Der laufende Monat ist unvollständig. " + bn.explain_caption(None))
_lv = bn.load_levels(demo)
bn.levels_block(_lv[(_lv["operator"] == operator) & (_lv["month"] >= one["month"].min())] if not one.empty else _lv.iloc[0:0],
                key="profile")

export = one[["month", "new", "done", "open", "open60", "median_done"]].rename(columns={
    "month": "Monat", "new": "Neu registriert", "done": "Prüfungen abgeschlossen", "open": "Offen (ungeprüft)",
    "open60": "davon > 60 Tage", "median_done": "Prüfdauer Median abgeschlossen (Tage)"})
download_buttons(export, "profil", operator[:40], key="dl_profile",
                 info={"Netzbetreiber": operator, "Datenstand": fmt_date(row["stand"])})
with st.expander("So wird bewertet"):
    st.markdown(bn.status_rules_md() + bn.LIMITS_MD)
