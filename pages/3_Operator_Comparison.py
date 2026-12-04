"""Netzbetreiber-Vergleich: Überlastungskennzahlen und Verläufe für die Beobachtungsliste."""
import pandas as pd
import streamlit as st

from src import bottleneck as bn
from src import charts
from src.context import get_context
from src.data_loader import MODE_DEMO, data_mode
from src.exports import download_buttons
from src.filters import add_to_watchlist
from src.ui import empty_state, source_box

ctx = get_context()
f = ctx.f
demo = data_mode() == MODE_DEMO
st.title("Netzbetreiber-Vergleich")
st.caption("Ausgewählte Netzbetreiber nebeneinander: Kapazität, Zugang, offene Prüfungen und ihre Entwicklung.")
if demo:
    st.markdown('<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b>.</div>',
                unsafe_allow_html=True)

raw = bn.load(demo)
if raw.empty:
    empty_state("Die Daten zur Netzbetreiberprüfung sind noch nicht verfügbar. Zum Ausprobieren: Datenbasis „Demo“ wählen.")
    source_box(ctx)
    st.stop()
assessed = bn.assess(raw)

if not f.watchlist:
    st.info("Bitte in der Seitenleiste unter „Beobachtungsliste“ bis zu 20 Netzbetreiber auswählen – oder hier starten:",
            icon="⚖️")
    top = assessed[assessed["status"].isin(["overloaded", "rising"])].head(5)["operator"].tolist()
    st.button("Die 5 auffälligsten Netzbetreiber übernehmen", on_click=add_to_watchlist, args=(top,), type="primary")
    st.stop()

sel = assessed[assessed["operator"].isin(f.watchlist)].reset_index(drop=True)
missing = [n for n in f.watchlist if n not in set(sel["operator"])]
if missing:
    st.caption("Ohne Daten zur Netzbetreiberprüfung: " + ", ".join(missing))
if sel.empty:
    empty_state()
    st.stop()

st.subheader("Kennzahlen")
show = bn.table(sel, ["status_label", "operator", "state", "open", "open60", "capacity", "inflow", "load", "load_12m",
                      "backlog_months", "open_change", "median_recent", "indicator"])
st.dataframe(bn.style_table(show, sel), hide_index=True, width="stretch")
st.caption(bn.explain_caption(None))

left, right = st.columns(2)
with left:
    m = sel.melt(id_vars="operator", value_vars=["capacity", "inflow"], var_name="Kennzahl", value_name="Anlagen je Monat")
    m["Kennzahl"] = m["Kennzahl"].map({"capacity": "Kapazität (Ø 12 Mon.)", "inflow": "Zugang (Ø 3 Mon.)"})
    fig = charts.bar(m, x="Anlagen je Monat", y="operator", color="Kennzahl", orientation="h", barmode="group",
                     title="Kapazität vs. Zugang je Monat", x_title="Anlagen je Monat", height=max(360, 60 * len(sel)),
                     color_map={"Kapazität (Ø 12 Mon.)": "#1F5FA8", "Zugang (Ø 3 Mon.)": "#8DB8E8"})
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("vergleich_kapazitaet"))
with right:
    months_back = st.select_slider("Zeitraum", options=[12, 18, 24, 36], value=24,
                                   format_func=lambda x: f"letzte {x} Monate", key="cmp_months")
    ts = raw[raw["operator"].isin(sel["operator"]) & (raw["month"] >= raw["month"].max() - pd.DateOffset(months=months_back - 1))]
    fig = charts.line(ts, "month", "open", color="operator", title="Offene Prüfungen im Verlauf", y_title="offen",
                      height=max(360, 60 * len(sel)), markers=True)
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("vergleich_offen"))

st.subheader("Nach Spannungsebene (alle ausgewählten Netzbetreiber)")
_lv = bn.load_levels(demo)
bn.levels_block(_lv[_lv["operator"].isin(sel["operator"]) & (_lv["month"] >= _lv["month"].max() - pd.DateOffset(months=months_back - 1))],
                key="cmp")

download_buttons(show, "vergleich_ueberlastung", f"{len(sel)}_netzbetreiber", key="dl_cmp")
with st.expander("So wird bewertet"):
    st.markdown(bn.status_rules_md() + bn.LIMITS_MD)
