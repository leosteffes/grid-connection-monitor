"""Seite 4: Markttrends - Netzanschlussvorgänge sowie PV-, Wind- und Speicherzubau im Zeitverlauf."""
import pandas as pd
import streamlit as st

from src import charts, metrics
from src.context import get_context
from src.exports import download_buttons
from src.ui import mastr_notice, badge, empty_state, page_header, source_box
from src.utils import TECH_BESS, TECH_PV, TECH_WIND, fmt_int, fmt_mw, fmt_number

ctx = get_context()
f, win = ctx.f, ctx.win
page_header("Markttrends", "Entwicklung der Netzbetreiberprüfung sowie des Zubaus laut Marktstammdatenregister", ctx)

c1, c2, c3 = st.columns([1.3, 1.5, 1.2])
freq = c1.radio("Aggregation", ["Monat", "Quartal", "Jahr"], horizontal=True, key="mt_freq")
analysis = c2.selectbox("Zusatzanalyse", ["Keine", "Gleitender Durchschnitt (3 und 12 Monate)", "Vergleich zum Vorjahr",
                                          "Kumulierte Entwicklung", "Anteil der Technologien"], key="mt_analysis")
c3.markdown(f"<br>Register-Bezug: **{f.mastr_basis}**", unsafe_allow_html=True)
if analysis.startswith("Gleitender") and freq != "Monat":
    st.caption("Gleitende Durchschnitte werden auf Monatsbasis berechnet – Aggregation daher auf 'Monat' gesetzt.")
    freq = "Monat"


def trend_block(df: pd.DataFrame, date_col: str, value_col: str, agg: str, title: str, y_title: str, key: str) -> pd.DataFrame:
    if df.empty:
        st.plotly_chart(charts.empty_figure(), width="stretch", key=f"{key}_empty")
        return pd.DataFrame()
    ts = metrics.aggregate_time(df, date_col, {"value": (value_col, agg)}, freq, by="technology")
    ts = metrics.complete_months(ts, win.start, win.end, "technology", ["value"], freq)
    if analysis.startswith("Gleitender"):
        tot = ts.groupby("period", as_index=False)["value"].sum()
        tot = metrics.add_rolling(tot, "value", (3, 12))
        long = tot.melt("period", ["value", "value_ma3", "value_ma12"], var_name="Reihe", value_name="Wert")
        long["Reihe"] = long["Reihe"].map({"value": "Monatswert", "value_ma3": "Ø 3 Monate", "value_ma12": "Ø 12 Monate"})
        fig = charts.line(long, "period", "Wert", color="Reihe", title=title, y_title=y_title)
    elif analysis == "Vergleich zum Vorjahr":
        ts = metrics.add_yoy(ts, "value", freq, group="technology")
        fig = charts.line(ts.dropna(subset=["value_yoy"]), "period", "value_yoy", color="technology",
                          title=f"{title} – Veränderung ggü. Vorjahr", y_title="Veränderung", percent=True)
        if ts["value_yoy"].notna().sum() == 0:
            fig = charts.empty_figure("Für den Vorjahresvergleich sind mindestens 13 Monate Daten nötig")
    elif analysis == "Kumulierte Entwicklung":
        ts = ts.sort_values("period")
        ts["value"] = ts.groupby("technology")["value"].cumsum()
        fig = charts.line(ts, "period", "value", color="technology", title=f"{title} – kumuliert ab Zeitraumbeginn", y_title=y_title)
    elif analysis == "Anteil der Technologien":
        fig = charts.share_area(ts, "period", "value", "technology", title=f"{title} – Anteil der Technologien")
    else:
        fig = charts.bar(ts, "period", "value", color="technology", title=title, y_title=y_title)
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config(key), key=key)
    return ts


rng = ctx.gfk_in_range()
mrange = ctx.mastr_in_range()
exports = {}

st.subheader("Netzbetreiberprüfung bundesweit")
from src import bottleneck as bn  # noqa: E402
from src.data_loader import MODE_DEMO, data_mode  # noqa: E402

_bn_data, _bn_assessed = bn.filtered(ctx, data_mode() == MODE_DEMO)
if _bn_data.empty:
    empty_state("Die Daten zur Netzbetreiberprüfung sind noch nicht verfügbar.")
else:
    st.markdown(f"Datenwert {badge('fakt')} · neu registrierte Anlagen, abgeschlossene Prüfungen und offene Fälle je Monat",
                unsafe_allow_html=True)
    _nat = bn.national(_bn_data)
    _nat = _nat.assign(capacity=_nat["done"].rolling(12, min_periods=6).mean())
    st.plotly_chart(bn.operator_figure(_nat[_nat["month"] >= _nat["month"].max() - pd.DateOffset(months=35)],
                                       pd.Series({"capacity": _bn_assessed[_bn_assessed["status"] != "few"]["capacity"].sum()})),
                    width="stretch", config=charts.plotly_config("pruefung_bund"))
    _lv = bn.filtered_levels(ctx, data_mode() == MODE_DEMO)
    bn.levels_block(_lv[_lv["month"] >= _nat["month"].max() - pd.DateOffset(months=35)], key="trends")
    exports["Netzbetreiberprüfung je Monat"] = _nat.rename(columns={
        "month": "Monat", "new": "Neu registriert", "done": "Prüfungen abgeschlossen", "open": "Offen (ungeprüft)",
        "open60": "davon > 60 Tage", "capacity": "Prüfungen gleitender 12-Monats-Schnitt"})

st.subheader("Zubau laut Marktstammdatenregister")
mastr_notice(ctx)
st.markdown(f"Quelle: MaStR {badge('fakt')} · Zuordnung zum Zeitraum über das Datum der {f.mastr_basis}", unsafe_allow_html=True)
left, right = st.columns(2)
with left:
    t = trend_block(mrange, "ref_month", "n_units", "sum", "Anzahl neuer Einheiten", "Einheiten", "mt_units")
    if not t.empty:
        exports["Einheiten"] = t
with right:
    t = trend_block(mrange, "ref_month", "capacity_mw", "sum", "Neu hinzugekommene Leistung", "MW", "mt_mw")
    if not t.empty:
        exports["Leistung MW"] = t

st.subheader("Kennzahlen nach Technologie im Zeitraum")
if not mrange.empty:
    summary = mrange.groupby("technology").agg(einheiten=("n_units", "sum"), mw=("capacity_mw", "sum"),
                                               median_kw=("capacity_mw", "median")).reindex([TECH_PV, TECH_WIND, TECH_BESS]).dropna(how="all")
    summary["median_kw"] = summary["median_kw"] * 1000 if (mrange["n_units"] == 1).all() else float("nan")
    pv_free = mrange[(mrange["technology"] == TECH_PV) & (mrange["subtype"] == "Freiflächenanlage")]
    cols = st.columns(len(summary) + 1)
    for col, (tech, row) in zip(cols, summary.iterrows()):
        col.metric(tech, fmt_mw(row["mw"]),
                   help=f"{fmt_int(row['einheiten'])} Einheiten" + (f", Median {fmt_number(row['median_kw'], 1)} kW" if pd.notna(row['median_kw']) else ""))
    cols[-1].metric("davon PV-Freiflächenanlagen", fmt_mw(pv_free["capacity_mw"].sum()),
                    help=f"{fmt_int(pv_free['n_units'].sum())} Einheiten. Erkennung über das Feld 'Art der Solaranlage'.")
    wind_sub = mrange[mrange["technology"] == TECH_WIND].groupby("subtype")["n_units"].sum()
    if "Wind auf See" in wind_sub.index:
        st.caption(f"Windenergie auf See: {wind_sub['Wind auf See']} Einheiten (separat erkennbar über 'Lage der Einheit').")
    st.caption("Leistungsspalte: PV und Wind = Bruttoleistung, Batteriespeicher = Nettonennleistung (konfigurierbar in config/technology_mapping.yaml).")
else:
    empty_state("Keine Registerdaten für die aktuelle Filterauswahl.")

if exports:
    flat = {k: v.rename(columns={"period": "Periode", "technology": "Technologie", "value": "Wert"}) for k, v in exports.items()}
    download_buttons(flat, "market_trends", f"{freq.lower()}_{f.context_slug()}", "dl_trends", label="Markttrends")
source_box(ctx)
