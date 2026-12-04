"""Startseite: Überlastungs-Monitor – welche Netzbetreiber bekommen mehr herein, als sie typischerweise prüfen?"""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import bottleneck as bn
from src import charts
from src.context import get_context
from src.data_loader import MODE_DEMO, data_mode
from src.exports import download_buttons
from src.filters import add_to_watchlist, max_watchlist
from src.ui import badge, empty_state, source_box, styled_table
from src.utils import fmt_date, fmt_int, fmt_month, fmt_number

ctx = get_context()
f = ctx.f
demo = data_mode() == MODE_DEMO
c = bn.cfg()

st.title("Überlastungs-Monitor Netzbetreiberprüfung")
st.caption("Welche Netzbetreiber bekommen mehr neue Anlagen zur Prüfung, als sie typischerweise bearbeiten – und wo "
           "liegt bereits ein großer Berg offener Fälle?")
if demo:
    st.markdown('<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b>. '
                'Netzbetreibernamen und Zahlen sind erfunden.</div>', unsafe_allow_html=True)

data, assessed = bn.filtered(ctx, demo)

# ---------------------------------------------------------------------------
# Rückfall ohne Zeitreihe: Momentaufnahme aus Prüfdauer-Daten
# ---------------------------------------------------------------------------
if bn.load(demo).empty:
    st.info("Die Daten zu Kapazität und offenen Prüfungen werden gerade aufbereitet und erscheinen nach der nächsten "
            "Datenaktualisierung. Bis dahin: Netzbetreiber mit dem höchsten Anteil noch ungeprüfter Anlagen "
            "(Momentaufnahme ohne absolute Zahlen).", icon="🕒")
    t = ctx.table_all
    if t.empty or t["unchecked_share"].isna().all():
        empty_state("Keine Prüfdaten vorhanden. Zum Ausprobieren: Datenbasis „Demo“ wählen.")
        st.stop()
    snap = t.dropna(subset=["unchecked_share"]).sort_values("unchecked_share", ascending=False).head(30)
    show = snap[["operator", "state", "unchecked_share", "processing_days"]].rename(columns={
        "operator": "Netzbetreiber", "state": "Bundesland", "unchecked_share": "Ungeprüft-Anteil",
        "processing_days": "Prüfdauer Median (Tage)"})
    st.dataframe(styled_table(show, int_cols=["Prüfdauer Median (Tage)"], share_cols=["Ungeprüft-Anteil"]),
                 hide_index=True, width="stretch")
    source_box(ctx, ("gfk",))
    st.stop()

if assessed.empty:
    empty_state()
    st.stop()

p = assessed.iloc[0]
rated = assessed[assessed["status"] != "few"]
counts = assessed["status"].value_counts()
open_total, cap_total, inflow_total = rated["open"].sum(), rated["capacity"].sum(), rated["inflow"].sum()

k = st.columns(4)
k[0].metric("Offene Prüfungen", fmt_int(open_total),
            help="Registrierte Anlagen, deren Netzbetreiberprüfung zum Datenstand noch nicht abgeschlossen ist "
                 "(Summe über die angezeigten Netzbetreiber).")
k[1].metric("Auslastung (3 Mon. / 12 Mon.)",
            f"{fmt_number(inflow_total / cap_total * 100)} % / {fmt_number(rated['inflow_12m'].sum() / cap_total * 100)} %" if cap_total else "–",
            help=f"Neu registrierte Anlagen je Monat (Ø {c.get('inflow_months', 3)} Monate) im Verhältnis zu den typischerweise "
                 f"abgeschlossenen Prüfungen je Monat (Ø {c.get('capacity_months', 12)} Monate), über alle angezeigten Netzbetreiber.")
k[2].metric("Überlastet", f"{fmt_int(counts.get('overloaded', 0))} Netzbetreiber",
            help=f"Arbeitsvorrat von mindestens {c.get('overloaded_backlog', 6)} Monaten bei typischem Tempo.")
k[3].metric("Überlastung droht", f"{fmt_int(counts.get('rising', 0))} Netzbetreiber",
            help=f"Aktueller Zugang mindestens {int(c.get('rising_load', 1.2) * 100)} % der typischen Kapazität.")
st.caption(f"Datenstand {fmt_date(p['stand'])} · Kapazität aus {fmt_month(p['cap_start'])}–{fmt_month(p['full_end'])}, "
           f"Zugang aus {fmt_month(p['inf_start'])}–{fmt_month(p['full_end'])} · Quelle: Marktstammdatenregister, eigene Berechnung")

# ---------------------------------------------------------------------------
# Haupttabelle
# ---------------------------------------------------------------------------
st.subheader("Wer kommt mit der Prüfung nicht hinterher?")
st.markdown(f'<div class="gcm-chips">{bn.status_chips(assessed)}</div>', unsafe_allow_html=True)
c1, c2 = st.columns([2, 1])
labels = [v[0] for v in bn.STATUS.values()]
chosen = c1.multiselect("Status anzeigen", labels, default=labels[:3], key="bn_status")
query = c2.text_input("Netzbetreiber suchen", key="bn_search", placeholder="Name oder Namensbestandteil")
view = assessed[assessed["status_label"].isin(chosen)] if chosen else assessed
if query:
    view = view[view["operator"].str.contains(query, case=False, na=False, regex=False)]
view = view.reset_index(drop=True)

show = bn.table(view)
event = st.dataframe(bn.style_table(show, view), hide_index=True, width="stretch",
                     height=min(640, 36 * len(show) + 40), on_select="rerun", selection_mode="multi-row", key="bn_table")
st.caption(bn.explain_caption(p))
rows = event.selection.rows if event and hasattr(event, "selection") else []
selected = view.iloc[rows]["operator"].tolist() if rows else []
b1, b2 = st.columns([1, 2])
b1.button(f"Zur Beobachtungsliste hinzufügen ({len(selected)})", disabled=not selected, on_click=add_to_watchlist,
          args=(selected,), type="primary", width="stretch")
b2.caption(f"Zeilen markieren, um sie unten im Verlauf zu sehen oder zur Beobachtungsliste hinzuzufügen "
           f"(max. {max_watchlist()}). Die Auswahl wird nicht gespeichert.")

# ---------------------------------------------------------------------------
# Lagebild
# ---------------------------------------------------------------------------
st.subheader("Lagebild: Zugang und Arbeitsvorrat")
sc = rated[rated["open"] > 0].copy()
if sc.empty:
    empty_state("Keine Netzbetreiber mit offenen Prüfungen in der Auswahl.")
else:
    sc["x"] = sc["load"].replace(np.inf, np.nan).fillna(3).clip(upper=3)
    sc["y"] = sc["backlog_months"].replace(np.inf, np.nan).fillna(36).clip(upper=36)
    fig = go.Figure()
    for key, (label, col) in bn.STATUS.items():
        d = sc[sc["status"] == key]
        if d.empty:
            continue
        fig.add_scatter(
            x=d["x"], y=d["y"], mode="markers", name=label, text=d["operator"],
            marker={"color": col, "size": np.clip(np.sqrt(d["open"]) * 0.6, 5, 45), "opacity": .8,
                    "line": {"width": .5, "color": "#1F2933"}},
            customdata=np.stack([d["open"], d["capacity"], d["inflow"]], axis=1),
            hovertemplate="<b>%{text}</b><br>offen: %{customdata[0]:,.0f}<br>Kapazität/Monat: %{customdata[1]:,.0f}"
                          "<br>Zugang/Monat: %{customdata[2]:,.0f}<br>Auslastung: %{x:.0%}<br>Arbeitsvorrat: %{y:.1f} Monate<extra></extra>")
    fig.add_vline(x=1, line_dash="dot", line_color="#E67E22")
    fig.add_hline(y=c.get("overloaded_backlog", 6), line_dash="dot", line_color="#C0392B")
    charts.style(fig, 480, "Auslastung vs. Arbeitsvorrat (Kreisgröße = offene Prüfungen)",
                 "Arbeitsvorrat (Monate bei typischem Tempo)", "Auslastung: Zugang ÷ Kapazität")
    fig.update_xaxes(tickformat=".0%")
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("ueberlastung_lagebild"))
    st.caption("Rechts der gestrichelten Linie kommt mehr herein, als typischerweise bearbeitet wird; oberhalb der roten "
               "Linie reicht das typische Tempo für mindestens ein halbes Jahr. Rechts oben verschärft sich die Lage.")

# ---------------------------------------------------------------------------
# Verlauf je Netzbetreiber
# ---------------------------------------------------------------------------
st.subheader("Verlauf: Zugang, Prüfungen und offene Fälle")
st.markdown(f"Datenwert {badge('fakt')} · Monatswerte aus Registrierungs- und Prüfdatum im MaStR", unsafe_allow_html=True)
options = assessed["operator"].tolist()
default = selected[0] if selected else (view["operator"].iloc[0] if not view.empty else options[0])
focus = st.selectbox("Netzbetreiber", options, index=options.index(default) if default in options else 0, key="bn_focus")
months_back = st.select_slider("Zeitraum", options=[12, 18, 24, 36], value=24, format_func=lambda m: f"letzte {m} Monate",
                               key="bn_months")
start = data["month"].max() - pd.DateOffset(months=months_back - 1)
one = data[(data["operator"] == focus) & (data["month"] >= start)]
row = assessed[assessed["operator"] == focus].iloc[0]
if one.empty:
    st.plotly_chart(charts.empty_figure(), width="stretch")
else:
    fig = bn.operator_figure(one, row)
    fig.update_layout(title={"text": f"{focus}: {row['status_label']}"})
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("zugang_pruefungen"))
    lv = bn.load_levels(demo)
    bn.levels_block(lv[(lv["operator"] == focus) & (lv["month"] >= start)], f": {focus}", key="start")
    st.caption(f"Kapazität {fmt_int(row['capacity'])}/Monat · Zugang {fmt_int(row['inflow'])}/Monat · "
               f"offen {fmt_int(row['open'])} · Arbeitsvorrat "
               + ("–" if not np.isfinite(row["backlog_months"]) else f"{fmt_number(row['backlog_months'], 1)} Monate"))

with st.expander("So wird bewertet"):
    st.markdown(bn.status_rules_md() + bn.LIMITS_MD)

download_buttons(bn.table(assessed), "ueberlastung_netzbetreiber", "alle", key="dl_bn",
                 info={"Datenstand": fmt_date(p["stand"]), "Quelle": "Marktstammdatenregister, © Bundesnetzagentur, dl-de/by-2-0; eigene Berechnung"})
st.caption("Quelle: Marktstammdatenregister (© Bundesnetzagentur, Datenlizenz Deutschland – Namensnennung 2.0), eigene "
           "Auswertung" + (" · SYNTHETISCHE DEMODATEN" if demo else ""))
