"""Seite 1: Executive Overview - KPIs, Kernaussagen, Top-Netzbetreiber, Trends, regionale Übersicht."""
import pandas as pd
import streamlit as st

from src import charts, metrics
from src.context import get_context
from src.exports import download_buttons, labelled
from src.ui import styled_table, text_card, badge, empty_state, gpi_disclaimer, page_header, period_caption, source_box
from src.utils import fmt_number, TECH_BESS, TECH_PV, TECH_WIND, fmt_int, fmt_mw, fmt_pct, fmt_date, settings

ctx = get_context()
f, win = ctx.f, ctx.win
page_header("Executive Overview",
            "Öffentliche Analyse von Netzanschlussaktivität, Netzbetreiberbelastung und Erneuerbare-Energien-Trends in Deutschland",
            ctx)
if period_caption(win, ctx):
    st.caption(period_caption(win, ctx))

table = ctx.table_view
kpis = metrics.overview_kpis(ctx.gfk_view, ctx.mastr_view, table, win)

# ---------------------------------------------------------------------------
# KPI-Karten
# ---------------------------------------------------------------------------
label = ctx.count_label
c = st.columns(4)
if ctx.snapshot:
    c[0].metric(f"{label} (Datenstand)", fmt_int(kpis["requests_current"]),
                help=f"{ctx.ds.meta.get('gfk', {}).get('count_definition')} – Bestand zum Datenstand, keine Monatswerte.")
else:
    c[0].metric(f"{label} (aktuell)", fmt_int(kpis["requests_current"]),
                delta=fmt_pct(kpis["change_prev"]) + " ggü. Vorperiode" if pd.notna(kpis["change_prev"]) else None,
                help=f"Summe im aktuellen Vergleichszeitraum ({label}).")
if kpis.get("has_processing"):
    c[1].metric("Prüfdauer (Median der Netzbetreiber)", f"{fmt_int(kpis['processing_median_ops'])} Tage",
                help="Median über die Prüfdauer-Mediane aller Netzbetreiber in der Auswahl (Registrierung bis abgeschlossene "
                     "Netzbetreiberprüfung). Nicht identisch mit dem anlagengewichteten Bundeswert der Quelle.")
else:
    c[1].metric("Angefragte Leistung im Zeitraum", fmt_mw(kpis["capacity_range"]),
                help="Summe der angegebenen Leistung, sofern in den Netzanschlussdaten vorhanden.")
c[2].metric("Erfasste Netzbetreiber", fmt_int(kpis["n_operators"]))
if pd.isna(kpis["change_yoy"]) and kpis.get("has_processing"):
    c[3].metric("Netzbetreiber mit Prüfdauer > 180 Tage", fmt_int(kpis["n_over_180"]),
                help="Anzahl Netzbetreiber, deren Median der Prüfdauer über einem halben Jahr liegt.")
else:
    c[3].metric("Veränderung zum Vorjahr", fmt_pct(kpis["change_yoy"]),
                help=f"Aktueller Zeitraum vs. {win.label_yoy()}. Fehlt der Vorjahreszeitraum, wird '–' angezeigt.")

c = st.columns(4)
text_card(c[0], f"Meiste {label.lower() if label != 'Vorgänge' else 'Vorgänge'}" if ctx.snapshot else "Netzbetreiber mit höchster Aktivität",
          kpis["top_operator"], help_text=f"Höchste Zahl ({label}) im betrachteten Zeitraum bzw. zum Datenstand.")
growth_base = settings().get("analysis", {}).get("min_requests_for_growth_ranking", 20)
if kpis.get("fastest_operator") is None and kpis.get("has_processing"):
    text_card(c[1], "Längste Prüfdauer (Median)", kpis["slowest"][0],
              sub=f"{fmt_int(kpis['slowest'][1])} Tage", help_text="Netzbetreiber mit dem höchsten Median der Prüfdauer.")
else:
    text_card(c[1], "Stärkstes Wachstum", kpis["fastest_operator"],
              sub=(fmt_pct(kpis["fastest_change"]) + " ggü. Vorperiode") if pd.notna(kpis["fastest_change"]) else None,
              help_text=f"Höchste Veränderung ggü. Vorperiode; nur Netzbetreiber mit mindestens {growth_base} Vorgängen in der Vorperiode.")
zt = kpis["zubau_by_tech"]
def _z(tech):
    return fmt_mw(zt.loc[tech, "sum"]) if isinstance(zt, pd.DataFrame) and tech in zt.index else "–"
zt_total = zt["sum"].reindex([TECH_PV, TECH_WIND, TECH_BESS]).sum() if isinstance(zt, pd.DataFrame) and not zt.empty else float("nan")
if ctx.has_mastr or not kpis.get("has_processing"):
    c[2].metric("Installierter Zubau PV + Wind + BESS", fmt_mw(zt_total),
                help="Neu installierte Leistung im Zeitraum laut Marktstammdatenregister (ohne geplante Einheiten). Aufteilung siehe darunter.")
else:
    text_card(c[2], "Kürzeste Prüfdauer (Median)", kpis["fastest"][0], sub=f"{fmt_int(kpis['fastest'][1])} Tage",
              help_text="Netzbetreiber mit dem niedrigsten Median der Prüfdauer.")
stand = [m.get("data_stand") for m in ctx.ds.meta.values() if m.get("data_stand") is not None]
c[3].metric("Aktueller Datenstand", fmt_date(max(stand)) if stand else "–",
            help="Jüngster Wert in den geladenen Daten (Details unten unter 'Datenquellen').")
if ctx.has_mastr:
    st.caption(f"Zubau im Zeitraum laut Register – Photovoltaik: {_z(TECH_PV)} · Windenergie: {_z(TECH_WIND)} · Batteriespeicher: {_z(TECH_BESS)}")

# ---------------------------------------------------------------------------
# Kernaussagen
# ---------------------------------------------------------------------------
st.subheader("Kernaussagen")
insights = metrics.key_insights(kpis, table, ctx.gfk_view, win)
if insights:
    st.markdown("\n".join(f"- {s}" for s in insights))
    st.caption("Automatisch aus den aktuell geladenen und gefilterten Daten erzeugt.")
else:
    empty_state("Für Kernaussagen liegen in der aktuellen Auswahl nicht genügend Daten vor.")

if table.empty and ctx.gfk_in_range().empty:
    empty_state()
    source_box(ctx)
    st.stop()

# ---------------------------------------------------------------------------
# Top-10 und Zeitverlauf
# ---------------------------------------------------------------------------
left, right = st.columns([1, 1])
with left:
    top = table.dropna(subset=["requests_current"]).nlargest(10, "requests_current")
    if top.empty:
        st.plotly_chart(charts.empty_figure(), width="stretch")
    else:
        fig = charts.bar(top, x="requests_current", y="operator", orientation="h",
                         title=f"Top-10-Netzbetreiber nach {label}" + ("" if ctx.snapshot else " (aktueller Zeitraum)"),
                         x_title=label, height=420)
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("top10_netzbetreiber"))
with right:
    rng = ctx.gfk_in_range()
    ts = metrics.aggregate_time(rng, "month", {"requests": ("requests", "sum")}, "Monat", by="technology")
    single_period = rng["month"].nunique() <= 1 if not rng.empty else True
    if single_period and kpis.get("has_processing"):
        st.plotly_chart(charts.histogram(table["processing_days"].dropna(), "Verteilung der Prüfdauer über alle Netzbetreiber",
                                         x_title="Prüfdauer (Median je Netzbetreiber, Tage)", height=420),
                        width="stretch", config=charts.plotly_config("pruefdauer_verteilung"))
        st.caption("Zeitverläufe erscheinen, sobald mehrere Datenstände vorliegen. Die wöchentliche Aktualisierung "
                   "speichert je Monat einen Stand.")
    elif ts.empty:
        st.plotly_chart(charts.empty_figure(), width="stretch")
    else:
        ts = metrics.complete_months(ts, win.start, win.end, "technology", ["requests"])
        fig = charts.bar(ts, x="period", y="requests", color="technology",
                         title="Zeitliche Entwicklung aller erfassten Vorgänge", y_title="Vorgänge", height=420)
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("anfragen_zeitverlauf"))

left, right = st.columns([1, 1])
with left:
    split = rng.groupby("technology", as_index=False)["requests"].sum() if not rng.empty else pd.DataFrame()
    if not split.empty and len(split) == 1:
        st.markdown(f"**{label} nach Technologie**")
        st.caption(f"Derzeit nur {split['technology'].iloc[0]} – Wind und Batteriespeicher folgen mit der MaStR-Auswertung.")
    elif split.empty or split["requests"].sum() == 0:
        st.plotly_chart(charts.empty_figure(), width="stretch")
    else:
        st.plotly_chart(charts.donut(split, "technology", "requests", "Aufteilung der Vorgänge nach Technologie"),
                        width="stretch", config=charts.plotly_config("technologie_aufteilung"))
with right:
    st.markdown("**Aktuelle Beobachtungsliste**")
    if f.watchlist:
        wl = ctx.table_all[ctx.table_all["operator"].isin(f.watchlist)]
        show = wl[["operator", "requests_current", "change_prev", "gpi", "gpi_category"]].rename(columns={
            "operator": "Netzbetreiber", "requests_current": "Vorgänge aktuell", "change_prev": "Veränd. Vorperiode",
            "gpi": "GPI", "gpi_category": "Kategorie"})
        st.dataframe(
            styled_table(show, int_cols=["Vorgänge aktuell"], pct_cols=["Veränd. Vorperiode"], gpi_col="GPI",
                         colors=wl["gpi_color"]),
            hide_index=True, width="stretch", height=min(380, 38 * len(show) + 40),
        )
        missing = [n for n in f.watchlist if n not in set(wl["operator"])]
        if missing:
            st.caption("Ohne Daten im Filter: " + ", ".join(missing))
    else:
        st.info("Noch keine Netzbetreiber ausgewählt. Die Auswahl erfolgt in der Seitenleiste unter "
                "'Beobachtungsliste' oder auf den Seiten Ranking und Suche.", icon="📌")

# ---------------------------------------------------------------------------
# Prüfdauer (wenn in den Daten vorhanden)
# ---------------------------------------------------------------------------
if kpis.get("has_processing"):
    st.subheader("Prüfdauer der Netzbetreiber")
    st.markdown("Dauer von der MaStR-Registrierung bis zur abgeschlossenen Netzbetreiberprüfung " + badge("fakt") +
                " – ein Indikator für die Bearbeitungsgeschwindigkeit, nicht für die gesamte Anschlussdauer.",
                unsafe_allow_html=True)
    pt = table.dropna(subset=["processing_days"])
    left, right = st.columns(2)
    with left:
        st.plotly_chart(charts.processing_bars(pt.nlargest(10, "processing_days"), "10 längste Prüfdauern"),
                        width="stretch", config=charts.plotly_config("pruefdauer_langsamste"))
    with right:
        st.plotly_chart(charts.processing_bars(pt.nsmallest(10, "processing_days"), "10 kürzeste Prüfdauern"),
                        width="stretch", config=charts.plotly_config("pruefdauer_schnellste"))

# ---------------------------------------------------------------------------
# Regionale Übersicht
# ---------------------------------------------------------------------------
st.subheader("Regionale Übersicht (Bundesländer)")
st.markdown("Bundesland-Aggregation " + badge("fakt") + " · Ø Grid Pressure Index " + badge("modell"),
            unsafe_allow_html=True)
if not table.empty and table["state"].notna().any():
    reg = table.groupby("state").agg(
        requests_current=("requests_current", "sum"), requests_previous=("requests_previous", "sum"),
        capacity_current_mw=("capacity_current_mw", "sum"), bess_mw=("bess_mw", lambda x: x.sum(min_count=1)),
        n_operators=("operator", "nunique"), gpi_mean=("gpi", "mean"), processing_median=("processing_days", "median"),
    ).reset_index()
    reg["change_prev"] = (reg["requests_current"] - reg["requests_previous"]) / reg["requests_previous"].where(reg["requests_previous"] > 0)
    tops = table.sort_values("requests_current", ascending=False).drop_duplicates("state").set_index("state")["operator"]
    reg["top_operator"] = reg["state"].map(tops)
    reg["stand"] = fmt_date(ctx.ds.meta.get("gfk", {}).get("data_stand"))
    map_metric = "requests_current"
    if reg["processing_median"].notna().any():
        choice = st.radio("Kartenwert", ["Vorgänge (aktuell)", "Prüfdauer (Median der Netzbetreiber)"], horizontal=True, key="ov_map")
        map_metric = "processing_median" if choice.startswith("Prüfdauer") else "requests_current"
    m_col, t_col = st.columns([3, 2])
    with m_col:
        fig = charts.state_tile_map(reg, map_metric, value_label="Tage" if map_metric == "processing_median" else "Vorgänge")
        if fig is not None:
            st.plotly_chart(fig, width="stretch", config=charts.plotly_config("regionale_uebersicht"))
            st.caption("Schematische Kachelkarte: jede Kachel steht für ein Bundesland (Lage nur ungefähr), Farbe = Vorgänge im aktuellen Zeitraum. "
                       "Es werden keine Netzgebietsgrenzen dargestellt. Netzbetreiber werden ihrem Hauptbundesland laut Daten zugeordnet.")
        else:
            empty_state("Keine regional zuordenbaren Werte.")
    with t_col:
        show = reg.sort_values(map_metric, ascending=False)[["state", "requests_current", "processing_median", "change_prev", "bess_mw", "n_operators"]]
        show = show.rename(columns={"state": "Bundesland", "requests_current": "Vorgänge aktuell", "processing_median": "Prüfdauer (Tage)",
                                    "change_prev": "Veränderung", "bess_mw": "BESS-Zubau MW", "n_operators": "Netzbetreiber"})
        show = show.loc[:, show.notna().any() | show.columns.isin(["Bundesland"])]
        st.dataframe(styled_table(show, int_cols=["Vorgänge aktuell", "Netzbetreiber", "Prüfdauer (Tage)"], pct_cols=["Veränderung"],
                                  mw_cols=["BESS-Zubau MW"]), hide_index=True, width="stretch")
    download_buttons(reg.drop(columns=["stand"]), "regionale_uebersicht", f.context_slug(), "dl_region", label="Regionen")
elif table.empty:
    empty_state()
else:
    empty_state("Keine Bundesland-Angaben in den Daten vorhanden.")

gpi_disclaimer()
source_box(ctx)
