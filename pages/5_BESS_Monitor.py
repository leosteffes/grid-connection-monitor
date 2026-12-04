"""Seite 5: BESS Monitor - Batteriespeicher (höchste Priorität)."""
from dataclasses import replace

import pandas as pd
import streamlit as st

from src import charts, metrics
from src.context import get_context
from src.exports import download_buttons
from src.filters import apply_selection, filter_mastr
from src.ui import mastr_notice, styled_table, badge, empty_state, page_header, source_box
from src.utils import TECH_BESS, fmt_int, fmt_mw, fmt_number, fmt_pct, settings

ctx = get_context()
f, win = ctx.f, ctx.win
page_header("BESS Monitor", "Batteriespeicher: Registrierungen, Leistung, Größenklassen und regionale Verteilung", ctx)
if f.technology not in ("Alle", TECH_BESS):
    st.caption(f"Hinweis: Der globale Technologiefilter ({f.technology}) wird auf dieser Seite ignoriert.")

c1, c2 = st.columns([1, 1])
basis = c1.radio("Bezugsdatum", ["Registrierung", "Inbetriebnahme"], horizontal=True, key="bess_basis",
                 help="'Neu registriert' = Registrierungsdatum im MaStR. Inbetriebnahme = tatsächlicher Betriebsbeginn.")
freq = c2.radio("Aggregation", ["Monat", "Quartal"], horizontal=True, key="bess_freq")

if not mastr_notice(ctx):
    source_box(ctx, ("mastr",))
    st.stop()
fb = replace(f, technology=TECH_BESS, mastr_basis=basis)
bess_all = filter_mastr(metrics.with_ref_month(ctx.ds.mastr, basis, f.include_planned), fb)
bess_all = apply_selection(bess_all, f)
if bess_all.empty:
    empty_state("Keine Batteriespeicher in den Registerdaten der aktuellen Auswahl.")
    source_box(ctx, ("mastr",))
    st.stop()

bess_all = bess_all.assign(size_class=metrics.bess_size_classes(bess_all))
bess = bess_all[(bess_all["ref_month"] >= win.start) & (bess_all["ref_month"] <= win.end)]
prev_year = bess_all[(bess_all["ref_month"] >= win.start - pd.DateOffset(years=1)) & (bess_all["ref_month"] <= win.end - pd.DateOffset(years=1))]

st.markdown(f"Quelle: Marktstammdatenregister {badge('fakt')} · Größenklassen {badge('proxy')}", unsafe_allow_html=True)
k = st.columns(5)
n_new, n_prev = bess["n_units"].sum(), prev_year["n_units"].sum()
unit_level = bool((bess_all["n_units"] == 1).all())
k[0].metric("Neue Batteriespeicher", fmt_int(n_new),
            delta=(fmt_pct((n_new - n_prev) / n_prev) + " ggü. Vorjahr") if n_prev else None)
k[1].metric("Neue Leistung", fmt_mw(bess["capacity_mw"].sum()),
            delta=(fmt_pct((bess["capacity_mw"].sum() - prev_year["capacity_mw"].sum()) / prev_year["capacity_mw"].sum()) + " ggü. Vorjahr")
            if prev_year["capacity_mw"].sum() > 0 else None)
cum_total = bess_all[bess_all["ref_month"] <= win.end]["capacity_mw"].sum()
k[2].metric("Kumulierte Speicherleistung", fmt_mw(cum_total),
            help="Summe aller geladenen Batteriespeicher bis zum Ende des Zeitraums (ab Beginn der geladenen Daten).")
k[3].metric("Ø Projektgröße", f"{fmt_number(bess['capacity_mw'].sum() / n_new * 1000, 1)} kW" if n_new else "–")
k[4].metric("Median Projektgröße", f"{fmt_number(bess['capacity_mw'].median() * 1000, 1)} kW" if unit_level and not bess.empty else "–",
            help="Der Median ist robuster als der Durchschnitt. Bei verdichteten Registerdaten (Summen je Gruppe) ist er "
                 "nicht berechenbar – dann hilft die Verteilung über die Größenklassen.")
if bess["bess_assumed"].any():
    st.caption(f"{fmt_int(bess['bess_assumed'].sum())} Speichereinheiten ohne Angabe der Speichertechnologie wurden als Batteriespeicher gezählt (Annahme).")

# ---------------------------------------------------------------------------
# Größenklassen
# ---------------------------------------------------------------------------
st.subheader("Heim-, Gewerbe- und Großspeicher")
st.caption("Analytische Größenklassen nach Leistung (konfigurierbar in config/settings.yaml) – keine amtliche Definition.")
order = [c[2] for c in settings().get("bess_size_classes", [])]
sc = bess.groupby("size_class").agg(Anzahl=("n_units", "sum"), MW=("capacity_mw", "sum")).reindex(order).fillna(0).reset_index()
sc_plot = sc.assign(size_class=sc["size_class"].str.replace(" (", "<br>(", regex=False))
left, right = st.columns(2)
with left:
    st.plotly_chart(charts.bar(sc_plot, "size_class", "Anzahl", title="Anzahl nach Größenklasse", text="Anzahl"),
                    width="stretch", config=charts.plotly_config("bess_groessenklassen_anzahl"))
with right:
    st.plotly_chart(charts.bar(sc_plot, "size_class", "MW", title="Leistung nach Größenklasse (MW)"),
                    width="stretch", config=charts.plotly_config("bess_groessenklassen_mw"))

# ---------------------------------------------------------------------------
# Zeitverlauf
# ---------------------------------------------------------------------------
st.subheader("Entwicklung im Zeitverlauf")
ts = metrics.aggregate_time(bess, "ref_month", {"Anzahl": ("n_units", "sum"), "MW": ("capacity_mw", "sum")}, freq, by="size_class")
ts = metrics.complete_months(ts, win.start, win.end, "size_class", ["Anzahl", "MW"], freq)
left, right = st.columns(2)
with left:
    st.plotly_chart(charts.bar(ts, "period", "Anzahl", color="size_class", title="Neue Batteriespeicher", y_title="Einheiten"),
                    width="stretch", config=charts.plotly_config("bess_anzahl"))
with right:
    st.plotly_chart(charts.bar(ts, "period", "MW", color="size_class", title="Neue Speicherleistung (MW)", y_title="MW"),
                    width="stretch", config=charts.plotly_config("bess_leistung"))

tot = metrics.aggregate_time(bess_all[bess_all["ref_month"] <= win.end], "ref_month", {"MW": ("capacity_mw", "sum")}, freq)
tot = tot.sort_values("period")
tot["kumuliert"] = tot["MW"].cumsum()
tot = metrics.add_yoy(tot, "MW", freq)
tot = tot[tot["period"] >= win.start]
left, right = st.columns(2)
with left:
    st.plotly_chart(charts.line(tot, "period", "kumuliert", title="Kumulierte Speicherleistung (MW)", y_title="MW"),
                    width="stretch", config=charts.plotly_config("bess_kumuliert"))
with right:
    yoy = tot.dropna(subset=["MW_yoy"])
    if yoy.empty:
        st.plotly_chart(charts.empty_figure("Für den Vorjahresvergleich fehlen Daten aus dem Vorjahr"), width="stretch")
    else:
        st.plotly_chart(charts.bar(yoy, "period", "MW_yoy", title="Wachstum der neuen Leistung ggü. Vorjahr", percent=True),
                        width="stretch", config=charts.plotly_config("bess_wachstum"))

# ---------------------------------------------------------------------------
# Regionen und Netzbetreiber
# ---------------------------------------------------------------------------
st.subheader("Regionale Verteilung und zugeordnete Netzbetreiber")
c = st.columns(3)
for col, (field, label) in zip(c, [("state", "Top-Bundesländer"), ("district", "Top-Landkreise"), ("operator", "Top-Netzbetreiber")]):
    top = bess.groupby(field).agg(Anzahl=("n_units", "sum"), MW=("capacity_mw", "sum")).nlargest(10, "MW").reset_index()
    with col:
        st.markdown(f"**{label}** (nach MW)")
        if top.empty:
            st.caption("Keine Angaben vorhanden.")
        else:
            st.dataframe(styled_table(top.rename(columns={field: label.replace("Top-", "")}), int_cols=["Anzahl"], mw_cols=["MW"]),
                         hide_index=True, width="stretch")
unmatched = bess.loc[bess["operator"].isna(), "n_units"].sum()
if unmatched:
    st.caption(f"{fmt_int(unmatched)} Batteriespeicher ohne sichere Netzbetreiberzuordnung (siehe Seite Datenqualität).")

gfk_bess = ctx.gfk_in_range(view=True)
gfk_bess = gfk_bess[gfk_bess["technology"] == TECH_BESS] if not gfk_bess.empty else gfk_bess
if not gfk_bess.empty:
    st.subheader("Netzanschlussvorgänge für Batteriespeicher")
    t2 = metrics.aggregate_time(gfk_bess, "month", {"Vorgänge": ("requests", "sum")}, freq)
    st.plotly_chart(charts.bar(t2, "period", "Vorgänge", title="Erfasste Netzanschlussvorgänge für Batteriespeicher"),
                    width="stretch", config=charts.plotly_config("bess_anfragen"))
    st.caption("Netzanschlussvorgänge und registrierte Anlagen sind unterschiedliche Prozessschritte und nicht direkt vergleichbar.")

sheets = {
    "Größenklassen": sc.rename(columns={"size_class": "Größenklasse"}),
    "Zeitverlauf": ts.rename(columns={"period": "Periode", "size_class": "Größenklasse"}),
    "Kumuliert": tot.rename(columns={"period": "Periode", "kumuliert": "Kumuliert MW", "MW_yoy": "Veränderung Vorjahr"}),
}
download_buttons(sheets, "bess_auswertung", f"{basis.lower()}_{f.context_slug()}", "dl_bess", label="BESS-Auswertung")
source_box(ctx, ("mastr",))
