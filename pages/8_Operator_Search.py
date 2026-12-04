"""Seite 8: Netzbetreiber-Suche und Detailansicht (Profil)."""
import pandas as pd
import streamlit as st

from src import charts, metrics
from src.context import get_context
from src.exports import download_buttons, labelled
from src.filters import add_to_watchlist, max_watchlist, remove_from_watchlist
from src.name_matching import search_operators
from src.ui import styled_table, badge, empty_state, gpi_disclaimer, page_header, period_caption, source_box
from src.utils import TECH_BESS, TECH_PV, TECH_WIND, fmt_date, fmt_int, fmt_mw, fmt_number, fmt_pct, settings

ctx = get_context()
f, win = ctx.f, ctx.win
page_header("Netzbetreiber-Suche & Profil", "Einzelnen Netzbetreiber finden und im Detail betrachten", ctx)

names = ctx.ds.operator_names
if not names:
    empty_state("Es sind keine Netzbetreiber in den Daten vorhanden.")
    st.stop()

query = st.text_input("Netzbetreiber suchen", key="search_query", placeholder="Name oder Namensbestandteil, z. B. „West“ oder „Bayern“",
                      help="Groß-/Kleinschreibung, Umlaute und kleine Tippfehler werden toleriert.")
results = search_operators(query, names, threshold=settings().get("name_matching", {}).get("search_threshold", 80)) if query else names
if query and not results:
    st.warning("Kein passender Netzbetreiber gefunden. Bitte anderen Namensbestandteil versuchen.")
    st.stop()
if query:
    st.caption(f"{len(results)} Treffer")
current = st.session_state.get("profile_operator")
operator = st.selectbox("Netzbetreiber auswählen", results, index=results.index(current) if current in results else None,
                        placeholder="Netzbetreiber wählen …", key="profile_select")
if operator is None:
    st.info("Bitte oben einen Netzbetreiber suchen oder aus der Liste wählen.", icon="🔍")
    st.stop()
st.session_state["profile_operator"] = operator

row = ctx.table_all[ctx.table_all["operator"] == operator]
gfk_op = ctx.gfk[ctx.gfk["operator"] == operator] if not ctx.gfk.empty else ctx.gfk
mastr_op = ctx.mastr[ctx.mastr["operator"] == operator] if not ctx.mastr.empty else ctx.mastr

a, b = st.columns([3, 1])
a.subheader(operator)
in_list = operator in f.watchlist
if in_list:
    b.button("Aus Beobachtungsliste entfernen", on_click=remove_from_watchlist, args=(operator,), width="stretch")
else:
    b.button("Zur Beobachtungsliste hinzufügen", on_click=add_to_watchlist, args=([operator],), type="primary",
             width="stretch", disabled=len(f.watchlist) >= max_watchlist())
if period_caption(win, ctx):
    st.caption(period_caption(win, ctx))

if row.empty:
    empty_state("Für diesen Netzbetreiber liegen in der aktuellen Filterauswahl keine Daten vor.")
    source_box(ctx)
    st.stop()
r = row.iloc[0]

st.markdown(f"Vorgänge/Leistung {badge('fakt')} · Zubau im Netzgebiet {badge('proxy')} · Grid Pressure Index {badge('modell')}",
            unsafe_allow_html=True)
k = st.columns(4)
k[0].metric(ctx.count_label + ("" if ctx.snapshot else " (aktuell)"), fmt_int(r["requests_current"]),
            delta=fmt_pct(r["change_prev"]) + " ggü. Vorperiode" if pd.notna(r["change_prev"]) else None)
k[1].metric("Veränderung zum Vorjahr", fmt_pct(r["change_yoy"]),
            help="'–' wenn für den Vorjahreszeitraum keine Daten vorliegen.")
k[2].metric("Leistung der Vorgänge (aktuell)", fmt_mw(r["capacity_current_mw"]))
k[3].metric("Grid Pressure Index", fmt_number(r["gpi"], 1) if pd.notna(r["gpi"]) else "–",
            help=f"Kategorie: {r['gpi_category']} · Berechnung: {r['gpi_note']}")
k[3].markdown(f'<span class="gcm-chip" style="background:{r["gpi_color"]};color:white">{r["gpi_category"]}</span>',
              unsafe_allow_html=True)
if pd.notna(r.get("processing_days")):
    k = st.columns(4)
    k[0].metric("Prüfdauer (Median)", f"{fmt_int(r['processing_days'])} Tage",
                help="Tage von der MaStR-Registrierung bis zur abgeschlossenen Netzbetreiberprüfung (Median).")
    k[1].metric("Spanne 25–75 %", f"{fmt_int(r['q25_days'])}–{fmt_int(r['q75_days'])} Tage")
    k[2].metric("Ungeprüft-Anteil", fmt_pct(r.get("unchecked_share"), signed=False),
                help="Anteil ungeprüfter Anlagen, deren Registrierung mindestens sechs Monate zurückliegt (laut Quelle).")
    pt = ctx.table_all["processing_days"].dropna()
    pos = int((pt < r["processing_days"]).sum()) + 1 if not pt.empty else None
    k[3].metric("Position (kürzeste zuerst)", f"{pos} von {len(pt)}" if pos else "–",
                help="Position unter allen Netzbetreibern der aktuellen Filterauswahl.")
if r.get("has_mastr"):
    k = st.columns(4)
    k[0].metric("Neue PV-Anlagen (Zeitraum)", fmt_int(r.get("pv_n")), help=f"{fmt_mw(r.get('pv_mw'))} im zugeordneten Netzgebiet")
    k[1].metric("Neue Windanlagen (Zeitraum)", fmt_int(r.get("wind_n")), help=f"{fmt_mw(r.get('wind_mw'))}")
    k[2].metric("Neue Batteriespeicher (Zeitraum)", fmt_int(r.get("bess_n")), help=f"{fmt_mw(r.get('bess_mw'))}")
    k[3].metric("Neu hinzugekommene Leistung", fmt_mw((r.get("pv_mw") or 0) + (r.get("wind_mw") or 0) + (r.get("bess_mw") or 0)),
                help="PV + Wind + Batteriespeicher laut Register im gewählten Zeitraum.")
st.caption(
    f"Datenvollständigkeit: {fmt_pct(r['completeness'], 0, signed=False)} der Monate mit Vorgangsdaten · Datenqualität: {r['data_quality']} · "
    f"Datenstand Netzanschlussdaten: {fmt_date(ctx.ds.meta.get('gfk', {}).get('data_stand'))} · "
    f"Datenstand Register: {fmt_date(ctx.ds.meta.get('mastr', {}).get('data_stand'))}"
)
if not r.get("has_mastr") and ctx.ds.meta.get("mastr", {}).get("loaded"):
    st.warning("Diesem Netzbetreiber sind keine Registerdaten sicher zugeordnet. Zubauwerte fehlen daher; "
               "mögliche Kandidaten stehen auf der Seite 'Datenqualität' unter 'Prüfbedarf'.")
st.info("Zubau-, Leistungs- und Indexwerte sind indirekte Indikatoren für Aktivität im Netzgebiet. "
        "Sie belegen keine Netzengpässe und keine Bearbeitungsdauer.", icon="ℹ️")

left, right = st.columns(2)
with left:
    rng = gfk_op[(gfk_op["month"] >= win.start) & (gfk_op["month"] <= win.end)] if not gfk_op.empty else gfk_op
    ts = metrics.aggregate_time(rng, "month", {"requests": ("requests", "sum")}, "Monat", by="technology")
    if not rng.empty and rng["month"].nunique() <= 1 and pd.notna(r.get("processing_days")):
        allp = ctx.table_all["processing_days"].dropna()
        fig = charts.histogram(allp, "Einordnung der Prüfdauer (alle Netzbetreiber)", x_title="Prüfdauer (Median, Tage)", height=380)
        fig.add_vline(x=r["processing_days"], line_color="#C0392B", line_width=3,
                      annotation_text=operator[:30], annotation_position="top")
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("profil_einordnung"))
    elif ts.empty:
        st.plotly_chart(charts.empty_figure("Keine Vorgangsdaten"), width="stretch")
    else:
        ts = metrics.complete_months(ts, win.start, win.end, "technology", ["requests"])
        st.plotly_chart(charts.bar(ts, "period", "requests", color="technology", title="Verlauf der Netzanschlussvorgänge", y_title="Vorgänge"),
                        width="stretch", config=charts.plotly_config("profil_anfragen"))
with right:
    mr = mastr_op[(mastr_op["ref_month"] >= win.start) & (mastr_op["ref_month"] <= win.end)] if not mastr_op.empty else mastr_op
    zt = metrics.aggregate_time(mr, "ref_month", {"MW": ("capacity_mw", "sum")}, "Quartal", by="technology")
    if zt.empty:
        st.plotly_chart(charts.empty_figure("Kein zugeordneter Zubau im Register"), width="stretch")
    else:
        st.plotly_chart(charts.bar(zt, "period", "MW", color="technology", title="Zubau im zugeordneten Netzgebiet je Quartal (MW)", y_title="MW"),
                        width="stretch", config=charts.plotly_config("profil_zubau"))

if not rng.empty and rng["capacity_mw"].notna().any():
    cap = metrics.aggregate_time(rng, "month", {"MW": ("capacity_mw", "sum")}, "Monat", by="technology")
    st.plotly_chart(charts.bar(cap, "period", "MW", color="technology", title="Leistung der Netzanschlussvorgänge (MW)", y_title="MW", height=320),
                    width="stretch", config=charts.plotly_config("profil_leistung"))

with st.expander("Komponenten des Grid Pressure Index"):
    comp = pd.DataFrame([
        {"Komponente": "Vorgangsvolumen", "Grundlage": fmt_int(r["requests_current"]), "Score (0–100)": r["score_requests"]},
        {"Komponente": "Wachstum ggü. Vorperiode", "Grundlage": fmt_pct(r["request_growth"]), "Score (0–100)": r["score_growth"]},
        {"Komponente": "BESS-Zubau (12 Monate)", "Grundlage": fmt_mw(r["bess_mw_gpi"]), "Score (0–100)": r["score_bess"]},
        {"Komponente": "Wind + PV ab 1 MW (12 Monate)", "Grundlage": fmt_mw(r["pv_wind_mw_gpi"]), "Score (0–100)": r["score_renewables"]},
    ])
    st.dataframe(styled_table(comp, dec_cols=["Score (0–100)"]), hide_index=True, width="stretch")
    st.caption(f"Index: {fmt_number(r['gpi'], 1)} · {r['gpi_note']}")
gpi_disclaimer()

download_buttons(labelled(row, ["operator", "state", "requests_range", "requests_current", "requests_previous", "requests_yoy",
                                "change_prev", "change_yoy", "capacity_current_mw", "pv_n", "pv_mw", "wind_n", "wind_mw",
                                "bess_n", "bess_mw", "gpi", "gpi_category", "gpi_note", "completeness", "data_quality"]),
                 "netzbetreiber_profil", f.context_slug(), "dl_profile", label="Profil")
source_box(ctx)
