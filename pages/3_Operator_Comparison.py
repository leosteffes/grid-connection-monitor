"""Seite 3: Vergleich ausgewählter Netzbetreiber (1 bis 20) über einen synchronen Zeitraum."""
import pandas as pd
import streamlit as st

from src import charts, metrics
from src.context import get_context
from src.exports import csv_bytes, download_buttons, labelled, make_filename
from src.filters import QP_KEY, VIEW_IDX, add_to_watchlist, max_watchlist, remove_from_watchlist
from src.ui import badge, empty_state, gpi_disclaimer, page_header, period_caption, source_box, styled_table
from src.utils import fmt_month as ui_month, settings

ctx = get_context()
f, win = ctx.f, ctx.win
page_header("Netzbetreiber-Vergleich", "Gezielter Vergleich und Beobachtung ausgewählter Netzbetreiber", ctx)
if period_caption(win, ctx):
    st.caption(period_caption(win, ctx) + " · Der Zeitraum gilt synchron für alle ausgewählten Netzbetreiber.")

selected = list(f.watchlist)
if not selected:
    st.info(f"Bitte in der Seitenleiste unter **Beobachtungsliste** 1 bis {max_watchlist()} Netzbetreiber auswählen "
            "– oder hier eine Startauswahl übernehmen.", icon="⚖️")
    top5 = ctx.table_all.nlargest(5, "requests_current")["operator"].tolist() if not ctx.table_all.empty else []
    st.button("Die 5 aktivsten Netzbetreiber übernehmen", on_click=add_to_watchlist, args=(top5,), disabled=not top5)
    source_box(ctx)
    st.stop()

line_limit = int(settings().get("watchlist", {}).get("chart_line_limit", 10))
many = len(selected) > line_limit
gfk_sel = ctx.gfk[ctx.gfk["operator"].isin(selected)] if not ctx.gfk.empty else ctx.gfk
mastr_sel = ctx.mastr[ctx.mastr["operator"].isin(selected)] if not ctx.mastr.empty else ctx.mastr
table = ctx.table_all[ctx.table_all["operator"].isin(selected)].copy()

with st.expander(f"Ausgewählte Netzbetreiber ({len(selected)})", expanded=False):
    for name in selected:
        a, b = st.columns([5, 1])
        a.write(name)
        b.button("Entfernen", key=f"rm_{name}", on_click=remove_from_watchlist, args=(name,))
    st.caption("Teilen: Die Auswahl ist im Link der Seite enthalten (Parameter „" + QP_KEY + "“). "
               "Link aus der Adresszeile des Browsers kopieren. Es werden nur Netzbetreibernamen übertragen.")

no_data = [n for n in selected if n not in set(table["operator"])]
if no_data:
    st.warning("Für folgende Netzbetreiber liegen in der aktuellen Filterauswahl keine Daten vor: " + ", ".join(no_data))
if table.empty:
    empty_state()
    source_box(ctx)
    st.stop()

# ---------------------------------------------------------------------------
# Vergleichstabelle
# ---------------------------------------------------------------------------
st.subheader("Vergleichstabelle")
st.markdown(f"Vorgänge, Leistung, Zubau {badge('fakt')} · Marktanteil {badge('proxy')} · Grid Pressure Index {badge('modell')}",
            unsafe_allow_html=True)
cols = ["operator", "requests_range", "requests_current", "change_prev", "change_yoy", "share_range",
        "avg_monthly_change", "capacity_current_mw", "processing_days", "q25_days", "q75_days", "unchecked_share",
        "pv_mw", "wind_mw", "bess_mw", "gpi", "completeness", "data_quality"]
show = labelled(table.sort_values("requests_current", ascending=False), cols)
show = show.loc[:, [c for c in show.columns if show[c].notna().any() or c in ("Netzbetreiber", "Grid Pressure Index")]]
st.dataframe(
    styled_table(show, int_cols=["Vorgänge im Zeitraum", "Vorgänge aktuell", "Prüfdauer Median (Tage)",
                                 "Prüfdauer 25-%-Quartil (Tage)", "Prüfdauer 75-%-Quartil (Tage)"],
                 mw_cols=["Leistung MW (aktuell)", "PV-Zubau (MW)", "Wind-Zubau (MW)", "BESS-Zubau (MW)"],
                 pct_cols=["Veränderung Vorperiode", "Veränderung Vorjahr", "Ø monatliche Veränderung"],
                 share_cols=["Marktanteil an erfassten Vorgängen", "Datenvollständigkeit", "Ungeprüft-Anteil"],
                 gpi_col="Grid Pressure Index",
                 colors=table["gpi_color"]),
    hide_index=True, width="stretch",
)
st.caption("Marktanteil = Anteil an allen erfassten Vorgängen der aktuellen Filterauswahl (nicht am Gesamtmarkt). "
           "PV-/Wind-/BESS-Zubau = im Register dem Netzbetreiber zugeordnete Einheiten im gewählten Zeitraum.")

if table["processing_days"].notna().any():
    st.subheader("Prüfdauer im Vergleich")
    st.plotly_chart(charts.processing_bars(table.dropna(subset=["processing_days"]),
                                           "Prüfdauer (Median) mit Spanne 25-%- bis 75-%-Quartil"),
                    width="stretch", config=charts.plotly_config("pruefdauer_vergleich"))

# ---------------------------------------------------------------------------
# Zeitverlauf
# ---------------------------------------------------------------------------
st.subheader("Netzanschlussvorgänge im Zeitverlauf")
c1, c2 = st.columns([1, 2])
freq = c1.radio("Aggregation", ["Monat", "Quartal", "Jahr"], horizontal=True, key="cmp_freq")
mode = c2.radio("Darstellung", ["Absolute Werte", VIEW_IDX], horizontal=True, key="cmp_mode",
                index=1 if f.view_mode == VIEW_IDX else 0)
rng = gfk_sel[(gfk_sel["month"] >= win.start) & (gfk_sel["month"] <= win.end)] if not gfk_sel.empty else gfk_sel
ts = metrics.aggregate_time(rng, "month", {"requests": ("requests", "sum")}, freq, by="operator")
if not rng.empty and rng["month"].nunique() <= 1:
    snap = rng.groupby("operator", as_index=False)["requests"].sum()
    st.plotly_chart(charts.bar(snap, "requests", "operator", orientation="h", x_title="Vorgänge",
                               title=f"Vorgänge zum Datenstand {ui_month(rng['month'].max())}",
                               height=max(280, 34 * len(snap) + 100)),
                    width="stretch", config=charts.plotly_config("vorgaenge_stand"))
    st.caption("Es liegt nur ein Datenstand vor. Zeitverlauf und normalisierte Entwicklung erscheinen, sobald weitere "
               "Datenstände geladen sind.")
elif ts.empty:
    empty_state("Keine Vorgangsdaten für die Auswahl im Zeitraum.")
else:
    ts = metrics.complete_months(ts, win.start, win.end, "operator", ["requests"], freq)
    value, y_title = "requests", "Vorgänge"
    if mode == VIEW_IDX:
        ts = metrics.index_to_start(ts, "operator", "requests")
        value, y_title = "index", "Index (erste Periode = 100)"
    if many:
        pivot = ts.pivot_table(index="operator", columns="period", values=value)
        st.plotly_chart(charts.heatmap(pivot, f"{y_title} je Netzbetreiber", value_label=y_title),
                        width="stretch", config=charts.plotly_config("vergleich_heatmap"))
        st.caption(f"Bei mehr als {line_limit} Netzbetreibern wird automatisch eine Heatmap statt eines Liniendiagramms gezeigt.")
    else:
        fig = charts.line(ts, "period", value, color="operator", y_title=y_title, height=420, markers=freq != "Monat")
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("network_operator_comparison"))
    if mode == VIEW_IDX:
        st.caption("Normalisierung: erste Periode mit Vorgängen > 0 = 100. So wird die Wachstumsdynamik kleiner und großer Netzbetreiber vergleichbar.")

# ---------------------------------------------------------------------------
# Wachstum und Leistung
# ---------------------------------------------------------------------------
left, right = st.columns(2)
with left:
    g = table[["operator", "change_prev", "change_yoy"]].melt("operator", var_name="Vergleich", value_name="Veränderung")
    g["Vergleich"] = g["Vergleich"].map({"change_prev": "ggü. Vorperiode", "change_yoy": "ggü. Vorjahr"})
    g = g.dropna(subset=["Veränderung"])
    if g.empty:
        st.plotly_chart(charts.empty_figure("Keine Vergleichswerte (Vorperiode/Vorjahr) vorhanden"), width="stretch")
    else:
        fig = charts.bar(g, "Veränderung", "operator", color="Vergleich", orientation="h", barmode="group",
                         title="Wachstum der Netzanschlussvorgänge", percent=True, height=max(320, 40 * len(table) + 100),
                         color_map={"ggü. Vorperiode": "#1F5FA8", "ggü. Vorjahr": "#8DB8E8"})
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("wachstum_vergleich"))
with right:
    z = table[["operator", "pv_mw", "wind_mw", "bess_mw"]].melt("operator", var_name="technology", value_name="MW")
    z["technology"] = z["technology"].map({"pv_mw": "Photovoltaik", "wind_mw": "Windenergie", "bess_mw": "Batteriespeicher"})
    if z["MW"].fillna(0).sum() == 0:
        st.plotly_chart(charts.empty_figure("Kein zugeordneter Zubau im Register"), width="stretch")
    else:
        fig = charts.bar(z, "MW", "operator", color="technology", orientation="h", barmode="group",
                         title="PV-, Wind- und BESS-Zubau im zugeordneten Netzgebiet (MW)", height=max(320, 40 * len(table) + 100))
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("zubau_vergleich"))

if table["capacity_range_mw"].notna().any():
    cap = rng.groupby(["operator"], as_index=False)["capacity_mw"].sum()
    fig = charts.bar(cap, "capacity_mw", "operator", orientation="h", title="Angefragte Leistung im Zeitraum (MW)",
                     height=max(280, 34 * len(cap) + 100))
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("angefragte_leistung"))

# ---------------------------------------------------------------------------
# Grid Pressure Index
# ---------------------------------------------------------------------------
st.subheader("Grid Pressure Index")
gpi_disclaimer()
w = settings().get("grid_pressure_index", {}).get("weights", {})
contrib = []
for _, r in table.iterrows():
    for key, label in [("requests", "Vorgangsvolumen"), ("growth", "Wachstum"), ("bess", "BESS-Zubau"),
                       ("renewables", "PV/Wind-Zubau"), ("processing", "Prüfdauer")]:
        score = r.get(f"score_{key}")
        if pd.notna(score) and pd.notna(r.get("gpi")):
            avail = sum(w.get(k, 0) for k in ["requests", "growth", "bess", "renewables", "processing"] if pd.notna(r.get(f"score_{k}")))
            contrib.append({"operator": r["operator"], "component": label, "contribution": score * w.get(key, 0) / avail})
left, right = st.columns(2)
with left:
    if contrib:
        st.plotly_chart(charts.gpi_components(pd.DataFrame(contrib), "Zusammensetzung des Index (aktueller Stichtag)"),
                        width="stretch", config=charts.plotly_config("gpi_komponenten"))
    else:
        empty_state("Index für die Auswahl nicht berechenbar (zu wenige Komponenten oder Vergleichswerte).")
with right:
    hist = metrics.gpi_history(ctx.gfk, ctx.mastr, ctx.ds.operators, win, selected)
    if hist.dropna(subset=["gpi"]).empty:
        st.plotly_chart(charts.empty_figure("Keine Indexhistorie verfügbar"), width="stretch")
    elif many:
        st.plotly_chart(charts.heatmap(hist.pivot_table(index="operator", columns="stichtag", values="gpi"),
                                       "Entwicklung des Grid Pressure Index", value_label="GPI", zfmt=",.1f"),
                        width="stretch")
    else:
        fig = charts.line(hist.rename(columns={"stichtag": "period"}), "period", "gpi", color="operator",
                          title="Entwicklung des Grid Pressure Index (Quartalsstichtage)", y_title="Index (0–100)", markers=True)
        fig.update_yaxes(range=[0, 100])
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("gpi_entwicklung"))

# ---------------------------------------------------------------------------
# Datenvollständigkeit
# ---------------------------------------------------------------------------
st.subheader("Datenvollständigkeit je Netzbetreiber")
comp = table[["operator", "completeness", "months_with_data", "months_expected", "has_mastr"]].copy()
comp["Registerzuordnung"] = comp["has_mastr"].map({True: "ja", False: "nein"})
fig = charts.bar(comp.fillna({"completeness": 0}), "completeness", "operator", orientation="h", percent=True,
                 title="Anteil der Monate mit Vorgangsdaten im Zeitraum", height=max(280, 34 * len(comp) + 100))
fig.update_xaxes(range=[0, 1])
st.plotly_chart(fig, width="stretch", config=charts.plotly_config("datenvollstaendigkeit"))

# ---------------------------------------------------------------------------
# Exporte
# ---------------------------------------------------------------------------
st.subheader("Export")
st.download_button("⬇ Auswahl als CSV", data=csv_bytes(pd.DataFrame({"Netzbetreiber": selected})),
                   file_name=make_filename("netzbetreiber_auswahl", "", "csv"), mime="text/csv", key="dl_sel")
export = labelled(table, ["operator", "state"] + cols[1:] + ["source_rank", "score_requests", "score_growth", "score_bess",
                                                            "score_renewables", "score_processing", "gpi_category", "gpi_note"])
sheets = {"Vergleich": export}
if not ts.empty:
    sheets["Zeitreihe"] = ts.rename(columns={"period": "Periode", "operator": "Netzbetreiber", "requests": "Vorgänge", "index": "Index"})
download_buttons(sheets, "network_operator_comparison", f.context_slug(), "dl_cmp", label="Vergleichstabelle",
                 info={"Zeitraum aktuell": win.label_current(), "Anzahl Netzbetreiber": len(selected)})
st.caption("Diagramme als PNG: Kamera-Symbol oben rechts im jeweiligen Diagramm verwenden.")
source_box(ctx)
