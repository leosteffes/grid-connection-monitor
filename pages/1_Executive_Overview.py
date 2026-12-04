"""Übersicht: bundesweite Lage der Netzbetreiberprüfung – Zugang, Kapazität, offene Fälle, Regionen."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import bottleneck as bn
from src import charts
from src.context import get_context
from src.data_loader import MODE_DEMO, data_mode
from src.exports import download_buttons
from src.ui import badge, empty_state, source_box
from src.utils import fmt_date, fmt_int, fmt_month, fmt_number

ctx = get_context()
demo = data_mode() == MODE_DEMO
c = bn.cfg()
st.title("Übersicht")
st.caption("Bundesweite Lage der Netzbetreiberprüfung neu registrierter Anlagen: Wie viel kommt herein, wie viel wird "
           "geprüft, wie viel bleibt liegen?")
if demo:
    st.markdown('<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b>.</div>',
                unsafe_allow_html=True)

data, assessed = bn.filtered(ctx, demo)
if assessed.empty:
    empty_state("Die Daten zur Netzbetreiberprüfung sind noch nicht verfügbar. Zum Ausprobieren: Datenbasis „Demo“ wählen.")
    source_box(ctx)
    st.stop()

p = assessed.iloc[0]
rated = assessed[assessed["status"] != "few"]
nat = bn.national(data)
last = nat[nat["month"] == nat["month"].max()]
ref = nat[nat["month"] == p["ref"]]
open_now = float(last["open"].sum())
open_ref = float(ref["open"].sum()) if not ref.empty else np.nan
cap = rated["capacity"].sum()
inflow = rated["inflow"].sum()
counts = assessed["status"].value_counts()

k = st.columns(4)
k[0].metric("Offene Prüfungen", fmt_int(open_now),
            delta=f"{fmt_int(open_now - open_ref)} ggü. {fmt_month(p['ref'])}" if pd.notna(open_ref) else None,
            delta_color="inverse", help="Registriert, Netzbetreiberprüfung zum Datenstand nicht abgeschlossen.")
k[1].metric("Kapazität je Monat", fmt_int(cap),
            help=f"Ø abgeschlossene Prüfungen je Monat ({fmt_month(p['cap_start'])}–{fmt_month(p['full_end'])}), Summe aller Netzbetreiber.")
k[2].metric("Zugang je Monat", fmt_int(inflow),
            delta=(f"Auslastung {fmt_number(inflow / cap * 100)} % | 12 M: "
                   f"{fmt_number(rated['inflow_12m'].sum() / cap * 100)} %") if cap else None, delta_color="off",
            help=f"Ø neu registrierte Anlagen je Monat ({fmt_month(p['inf_start'])}–{fmt_month(p['full_end'])}).")
k[3].metric("Arbeitsvorrat bundesweit", f"{fmt_number(open_now / cap, 1)} Monate" if cap else "–",
            help="Offene Prüfungen ÷ Kapazität: so lange würde der Bestand bei typischem Tempo dauern.")

# Kernaussagen
st.subheader("Kernaussagen")
facts = [
    f"**{fmt_int(counts.get('overloaded', 0))} Netzbetreiber** gelten als überlastet (Arbeitsvorrat ≥ "
    f"{c.get('overloaded_backlog', 6)} Monate), bei **{fmt_int(counts.get('rising', 0))}** droht eine Überlastung "
    f"(Zugang ≥ {int(c.get('rising_load', 1.2) * 100)} % der Kapazität), **{fmt_int(counts.get('tight', 0))}** sind angespannt.",
]
over = rated[rated["status"] == "overloaded"]
if not over.empty and open_now:
    facts.append(f"Auf die überlasteten Netzbetreiber entfallen **{fmt_number(over['open'].sum() / open_now * 100)} %** "
                 f"aller offenen Prüfungen ({fmt_int(over['open'].sum())}).")
top = rated.sort_values("open", ascending=False).head(1)
if not top.empty:
    t = top.iloc[0]
    facts.append(f"Die meisten offenen Prüfungen hat **{t['operator']}** ({fmt_int(t['open'])}, Arbeitsvorrat "
                 + (f"{fmt_number(t['backlog_months'], 1)} Monate)." if np.isfinite(t["backlog_months"]) else "ohne Abschlüsse)."))
if pd.notna(open_ref) and open_ref:
    ch = (open_now - open_ref) / open_ref
    facts.append(f"Bundesweit sind die offenen Prüfungen seit {fmt_month(p['ref'])} um **{fmt_number(abs(ch) * 100)} %** "
                 + ("gesunken" if ch < 0 else "gestiegen") + " (rekonstruierter Verlauf, siehe Methodik).")
st.markdown("\n".join(f"- {x}" for x in facts))

# Zeitverlauf bundesweit
st.subheader("Zugang, Prüfungen und offene Fälle im Zeitverlauf")
st.markdown(f"Datenwert {badge('fakt')} · alle angezeigten Netzbetreiber", unsafe_allow_html=True)
n = nat[nat["month"] >= nat["month"].max() - pd.DateOffset(months=23)]
fig = go.Figure()
fig.add_bar(x=n["month"], y=n["new"], name="Neu registriert (Zugang)", marker_color="#8DB8E8")
fig.add_bar(x=n["month"], y=n["done"], name="Prüfungen abgeschlossen", marker_color="#1F5FA8")
fig.add_scatter(x=n["month"], y=n["open"], name="Offen (ungeprüft)", mode="lines+markers",
                line={"color": "#C0392B", "width": 2.5}, yaxis="y2")
charts.style(fig, 420, None, "Anlagen je Monat")
fig.update_layout(barmode="group", yaxis2={"overlaying": "y", "side": "right", "title": "offen", "showgrid": False,
                                           "rangemode": "tozero", "tickformat": ",.0f"})
fig.update_xaxes(tickformat="%m/%Y")
st.plotly_chart(fig, width="stretch", config=charts.plotly_config("zugang_pruefungen_bund"))
st.caption("Der laufende Monat ist unvollständig. Liegen die hellen Balken (Zugang) dauerhaft über den dunklen "
           "(Prüfungen), wächst der Bestand offener Fälle.")
_lv = bn.filtered_levels(ctx, demo)
bn.levels_block(_lv[_lv["month"] >= nat["month"].max() - pd.DateOffset(months=23)], " (alle angezeigten Netzbetreiber)", key="ov")

# Top-Listen
left, right = st.columns(2)
with left:
    t = rated[rated["open"] >= c.get("min_open", 30)].replace(np.inf, np.nan).nlargest(10, "backlog_months")
    fig = charts.bar(t, x="backlog_months", y="operator", orientation="h", title="Größter Arbeitsvorrat (Monate)",
                     x_title="Monate bei typischem Tempo", height=420)
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("top_arbeitsvorrat"))
with right:
    t = rated[rated["open"] >= c.get("min_open", 30)].replace(np.inf, np.nan).nlargest(10, "load")
    t = t.assign(load_pct=t["load"])
    fig = charts.bar(t, x="load_pct", y="operator", orientation="h", title="Höchste Auslastung (Zugang ÷ Kapazität)",
                     x_title="Auslastung", height=420, percent=True)
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("top_auslastung"))

# Regionen
st.subheader("Regionale Übersicht")
reg = bn.by_state(assessed)
choice = st.radio("Kartenwert", ["Arbeitsvorrat (Monate)", "Offene Prüfungen", "Auslastung (%)"], horizontal=True,
                  key="ov_map")
col = {"Arbeitsvorrat (Monate)": "backlog_months", "Offene Prüfungen": "open", "Auslastung (%)": "load_pct"}[choice]
reg["load_pct"] = reg["load"] * 100
reg["hover"] = [f"<b>{r.state}</b><br>offen: {fmt_int(r.open)}<br>Kapazität/Monat: {fmt_int(r.capacity)}<br>"
                f"Zugang/Monat: {fmt_int(r.inflow)}<br>Arbeitsvorrat: {fmt_number(r.backlog_months, 1)} Monate<br>"
                f"überlastet: {r.n_overloaded} von {r.n_operators} Netzbetreibern" for r in reg.itertuples()]
m1, m2 = st.columns([3, 2])
with m1:
    fig = charts.state_tile_map(reg, col, value_label=choice)
    if fig is None:
        empty_state()
    else:
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("bundeslaender"))
        st.caption("Schematische Kachelkarte: Netzbetreiber werden ihrem Hauptbundesland zugeordnet.")
with m2:
    tab = reg.sort_values("backlog_months", ascending=False)[["state", "open", "capacity", "inflow", "backlog_months", "n_overloaded"]]
    tab = tab.rename(columns={"state": "Bundesland", "open": "Offen", "capacity": "Kapazität/Monat", "inflow": "Zugang/Monat",
                              "backlog_months": "Arbeitsvorrat (Mon.)", "n_overloaded": "überlastet"})
    st.dataframe(tab.style.format({"Offen": "{:,.0f}", "Kapazität/Monat": "{:,.0f}", "Zugang/Monat": "{:,.0f}",
                                   "Arbeitsvorrat (Mon.)": "{:,.1f}"}, decimal=",", thousands="."),
                 hide_index=True, width="stretch", height=470)
download_buttons(reg.drop(columns=["hover", "load_pct"]), "regionen_ueberlastung", "bundeslaender", key="dl_ov")

with st.expander("Methodik und Grenzen"):
    st.markdown(bn.status_rules_md() + bn.LIMITS_MD)
st.caption(f"Datenstand {fmt_date(p['stand'])} · Quelle: Marktstammdatenregister (© Bundesnetzagentur, dl-de/by-2-0), "
           "eigene Berechnung" + (" · SYNTHETISCHE DEMODATEN" if demo else ""))
