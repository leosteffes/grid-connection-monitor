"""Startseite: Engpass-Monitor – wo stauen sich offene Netzbetreiberprüfungen, und wo wächst der Rückstau?"""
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
AGE = 60

st.title("Engpass-Monitor Netzbetreiberprüfung")
st.caption("Bei welchen Netzbetreibern stauen sich offene Prüfungen neuer Anlagen – und bei wem wächst der Rückstau gerade?")
if demo:
    st.markdown('<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b>. '
                'Netzbetreibernamen und Zahlen sind erfunden.</div>', unsafe_allow_html=True)

raw = bn.load(demo)

# ---------------------------------------------------------------------------
# Rückfall: noch keine Rückstau-Zeitreihe vorhanden -> Momentaufnahme aus Prüfdauer-Daten
# ---------------------------------------------------------------------------
if raw.empty:
    st.info("Die Rückstau-Zeitreihe aus dem Marktstammdatenregister wird gerade aufbereitet und erscheint nach der "
            "nächsten Datenaktualisierung – dann mit der **Anzahl offener (ungeprüfter) Prüfungen** je Netzbetreiber und "
            "ihrem Verlauf. Bis dahin zeigt diese Seite eine **Momentaufnahme ohne Trend**: Netzbetreiber mit dem höchsten "
            "Anteil noch ungeprüfter Anlagen (registriert vor mindestens sechs Monaten). Absolute Zahlen offener Prüfungen "
            "enthält diese Übergangsquelle nicht.", icon="🕒")
    t = ctx.table_all
    if t.empty or t["unchecked_share"].isna().all():
        empty_state("Für eine Momentaufnahme liegen keine Prüfdaten vor. Zum Ausprobieren: Datenbasis „Demo“ wählen.")
        st.stop()
    snap = t.dropna(subset=["unchecked_share"]).sort_values(["unchecked_share", "processing_days"], ascending=False)
    if f.states:
        snap = snap[snap["state"].isin(f.states)]
    show = snap[["operator", "state", "unchecked_share", "processing_days", "q75_days", "requests_current"]].head(30).rename(
        columns={"operator": "Netzbetreiber", "state": "Bundesland", "unchecked_share": "Ungeprüft-Anteil",
                 "processing_days": "Prüfdauer Median (Tage)", "q75_days": "Prüfdauer 75 % (Tage)",
                 "requests_current": "Geprüfte Anlagen"})
    st.dataframe(styled_table(show, int_cols=["Prüfdauer Median (Tage)", "Prüfdauer 75 % (Tage)", "Geprüfte Anlagen"],
                              share_cols=["Ungeprüft-Anteil"]), hide_index=True, width="stretch")
    source_box(ctx, ("gfk",))
    st.stop()

# ---------------------------------------------------------------------------
# Filter aus der Seitenleiste (Bundesland, Beobachtungsliste)
# ---------------------------------------------------------------------------
data = raw
if f.states:
    data = data[data["state"].isin(f.states)]
assessed = bn.assess(data)
if f.selection_active:
    assessed = assessed[assessed["operator"].isin(f.watchlist)]
    data = data[data["operator"].isin(f.watchlist)]
if assessed.empty:
    empty_state()
    st.stop()

stand = assessed["stand"].max()
ref = assessed["ref_month"].iloc[0]
nat = bn.national(data)
now = nat[nat["month"] == nat["month"].max()]["open60"].sum()
before = nat[nat["month"] == ref]["open60"].sum()

counts = assessed["status"].value_counts()
k = st.columns(4)
k[0].metric(f"Offene Prüfungen > {AGE} Tage", fmt_int(now),
            delta=f"{fmt_int(now - before)} ggü. {fmt_month(ref)}" if before else None, delta_color="inverse",
            help=f"Einheiten, die vor mehr als {AGE} Tagen registriert wurden und deren Netzbetreiberprüfung zum "
                 "Datenstand noch nicht abgeschlossen ist – summiert über die angezeigten Netzbetreiber.")
k[1].metric("Akuter Rückstau", f"{fmt_int(counts.get('acute', 0))} Netzbetreiber",
            help=f"Anzahl Netzbetreiber mit mindestens {c.get('min_open', 20)} offenen Prüfungen und beim aktuellen Tempo mindestens "
                 f"{c.get('acute_months', 6)} Monate Abbauzeit.")
k[2].metric("Rückstau wächst", f"{fmt_int(counts.get('building', 0))} Netzbetreiber",
            help=f"Anzahl Netzbetreiber mit mindestens {c.get('min_open', 20)} offenen Prüfungen und Rückstau in {c.get('trend_months', 3)} Monaten "
                 f"um mindestens {fmt_number(c.get('building_trend', .25) * 100)} % gestiegen.")
k[3].metric("Datenstand", fmt_date(stand), help="Stand des Marktstammdatenregister-Exports.")

# ---------------------------------------------------------------------------
# Haupttabelle
# ---------------------------------------------------------------------------
st.subheader("Wo es gerade eng wird")
chips = "".join(f'<span class="gcm-chip" style="background:{col};color:{"white" if key in ("acute", "falling") else "#1F2933"}">'
                f'{label}: {int(counts.get(key, 0))}</span>' for key, (label, col) in bn.STATUS.items())
st.markdown(f'<div class="gcm-chips">{chips}</div>', unsafe_allow_html=True)

c1, c2 = st.columns([2, 1])
status_options = [v[0] for v in bn.STATUS.values()]
default_status = [bn.STATUS[s][0] for s in ("acute", "building", "watch")]
chosen = c1.multiselect("Status anzeigen", status_options, default=default_status, key="bn_status")
query = c2.text_input("Netzbetreiber suchen", key="bn_search", placeholder="Name oder Namensbestandteil")
table = assessed[assessed["status_label"].isin(chosen)] if chosen else assessed
if query:
    table = table[table["operator"].str.contains(query, case=False, na=False)]
table = table.reset_index(drop=True)

clear = table["clear_months"].replace(np.inf, np.nan)
show = pd.DataFrame({
    "Status": table["status_label"],
    "Netzbetreiber": table["operator"],
    "Bundesland": table["state"],
    "Offen gesamt": table["open"],
    f"davon > {AGE} T.": table["open60"],
    f"Veränd. {c.get('trend_months', 3)} Mon.": table["trend_abs"],
    "Veränd. %": table["trend_pct"],
    "Abbauzeit (Mon.)": clear,
    "Abgeschl./Mon.": table["done_m"],
    "Neu/Mon.": table["new_m"],
    "Prüfdauer zuletzt (T.)": table["median_recent"],
    "Vorjahr (T.)": table["median_prev_year"],
    "Engpass-Indikator": table["indicator"],
})
styler = styled_table(show, int_cols=["Offen gesamt", f"davon > {AGE} T.", "Abgeschl./Mon.", "Neu/Mon.", "Prüfdauer zuletzt (T.)",
                                      "Vorjahr (T.)"], dec_cols=["Engpass-Indikator"])
styler = styler.apply(lambda col: [f"background-color:{bn.STATUS[s][1]};color:{'white' if s in ('acute', 'falling') else '#1F2933'}"
                                   for s in table["status"]], subset=["Status"])
styler = styler.format({
    "Abbauzeit (Mon.)": lambda v: "kein Abbau" if pd.isna(v) else fmt_number(v, 1),
    f"Veränd. {c.get('trend_months', 3)} Mon.": lambda v: ("+" if v > 0 else "") + fmt_number(v),
    "Veränd. %": lambda v: "–" if pd.isna(v) else ("+" if v > 0 else "") + fmt_number(v * 100) + " %",
})
event = st.dataframe(styler, hide_index=True, width="stretch", height=min(640, 36 * len(show) + 40),
                     on_select="rerun", selection_mode="multi-row", key="bn_table")
st.caption(
    f"**Offen gesamt** = registriert, Netzbetreiberprüfung noch nicht abgeschlossen (ungeprüft) · **davon > {AGE} T.** = "
    f"seit mehr als {AGE} Tagen offen – Grundlage für Status, Veränderung und Abbauzeit · "
    f"**Veränd.** = ggü. Ende {fmt_month(ref)} · **Abbauzeit** = Offen ÷ Ø abgeschlossene Prüfungen je Monat "
    "(letzte 3 vollständige Monate), wenn nichts Neues hinzukäme · **Neu/Mon.** größer als **Abgeschl./Mon.** "
    "heißt: Der Netzbetreiber kommt nicht hinterher · **Prüfdauer zuletzt** = Dauer der zuletzt abgeschlossenen "
    "Prüfungen, **Vorjahr** = dieselben Monate ein Jahr früher.")
selected_rows = event.selection.rows if event and hasattr(event, "selection") else []
selected = table.iloc[selected_rows]["operator"].tolist() if selected_rows else []
b1, b2 = st.columns([1, 2])
b1.button(f"Zur Beobachtungsliste hinzufügen ({len(selected)})", disabled=not selected, on_click=add_to_watchlist,
          args=(selected,), type="primary", width="stretch")
b2.caption(f"Zeilen markieren, um sie unten im Verlauf zu zeigen oder zur Beobachtungsliste hinzuzufügen "
           f"(max. {max_watchlist()}). Die Auswahl wird nicht gespeichert.")

# ---------------------------------------------------------------------------
# Verlauf
# ---------------------------------------------------------------------------
st.subheader("Rückstau im Zeitverlauf")
st.markdown(f"Datenwert {badge('fakt')} · rekonstruiert aus Registrierungs- und Prüfdatum im MaStR", unsafe_allow_html=True)
default_ops = selected or table.head(6)["operator"].tolist()
ops = st.multiselect("Netzbetreiber", assessed["operator"].tolist(), default=default_ops, max_selections=12, key="bn_ops")
months_back = st.select_slider("Zeitraum", options=[6, 12, 18, 24, 36], value=18, format_func=lambda m: f"letzte {m} Monate",
                               key="bn_months")
start = data["month"].max() - pd.DateOffset(months=months_back - 1)
series = data[(data["operator"].isin(ops)) & (data["month"] >= start)]
left, right = st.columns(2)
with left:
    if series.empty:
        st.plotly_chart(charts.empty_figure("Bitte Netzbetreiber wählen"), width="stretch")
    else:
        fig = charts.line(series, "month", "open60", color="operator", title=f"Offene Prüfungen > {AGE} Tage",
                          y_title="Einheiten", height=420, markers=True)
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("rueckstau_verlauf"))
with right:
    focus = st.selectbox("Zu- und Abgänge für", ops or assessed["operator"].tolist()[:1], key="bn_focus")
    one = data[(data["operator"] == focus) & (data["month"] >= start)]
    if one.empty:
        st.plotly_chart(charts.empty_figure(), width="stretch")
    else:
        fig = go.Figure()
        fig.add_bar(x=one["month"], y=one["new"], name="Neu registriert", marker_color="#8DB8E8")
        fig.add_bar(x=one["month"], y=one["done"], name="Prüfungen abgeschlossen", marker_color="#1F5FA8")
        fig.add_scatter(x=one["month"], y=one["open60"], name=f"Offen > {AGE} Tage", mode="lines+markers",
                        line={"color": "#C0392B", "width": 2.5}, yaxis="y2")
        charts.style(fig, 420, "Neu registriert vs. abgeschlossen", "Einheiten je Monat")
        fig.update_layout(barmode="group", yaxis2={"overlaying": "y", "side": "right", "title": "offen", "showgrid": False, "tickformat": ",.0f",
                                                   "rangemode": "tozero"})
        fig.update_xaxes(tickformat="%m/%Y")
        st.plotly_chart(fig, width="stretch", config=charts.plotly_config("zu_abgaenge"))

# ---------------------------------------------------------------------------
# Lage auf einen Blick
# ---------------------------------------------------------------------------
st.subheader("Lage auf einen Blick")
sc = assessed[(assessed["status"] != "few") & (assessed["open60"] > 0)].copy()
if sc.empty:
    empty_state("Keine Netzbetreiber mit offenen Prüfungen in der Auswahl.")
else:
    cap = sc["clear_months"].replace(np.inf, np.nan).max()
    sc["x"] = sc["clear_months"].replace(np.inf, (cap or 1) * 1.2).clip(upper=36)
    sc["y"] = sc["trend_pct"].clip(-1, 3)
    fig = go.Figure()
    for key, (label, col) in bn.STATUS.items():
        d = sc[sc["status"] == key]
        if d.empty:
            continue
        fig.add_scatter(x=d["x"], y=d["y"], mode="markers", name=label, text=d["operator"],
                        marker={"color": col, "size": np.clip(np.sqrt(d["open60"]) * 1.2, 6, 40), "line": {"width": .5, "color": "#1F2933"}},
                        customdata=np.stack([d["open60"], d["trend_pct"] * 100, d["clear_months"].replace(np.inf, np.nan)], axis=1),
                        hovertemplate="<b>%{text}</b><br>offen > 60 T.: %{customdata[0]:,.0f}<br>Veränderung: %{customdata[1]:+.0f} %"
                                      "<br>Abbauzeit: %{customdata[2]:.1f} Mon.<extra></extra>")
    fig.add_vline(x=c.get("acute_months", 6), line_dash="dot", line_color="#C0392B")
    fig.add_hline(y=c.get("building_trend", .25), line_dash="dot", line_color="#E67E22")
    charts.style(fig, 460, "Abbauzeit vs. Entwicklung des Rückstaus (Kreisgröße = offene Prüfungen)",
                 f"Veränderung in {c.get('trend_months', 3)} Monaten", "Abbauzeit beim aktuellen Tempo (Monate)")
    fig.update_yaxes(tickformat=".0%")
    st.plotly_chart(fig, width="stretch", config=charts.plotly_config("engpass_lage"))
    st.caption("Rechts = Rückstau braucht lange zum Abbau · oben = Rückstau wächst. Rechts oben verschärft sich die Lage.")

with st.expander("So wird bewertet"):
    st.markdown(f"""
| Status | Regel |
|---|---|
| Akuter Rückstau | mind. {c.get('min_open', 20)} offene Prüfungen (> {AGE} Tage) und Abbauzeit ≥ {c.get('acute_months', 6)} Monate |
| Rückstau wächst | mind. {c.get('min_open', 20)} offene Prüfungen und + {fmt_number(c.get('building_trend', .25) * 100)} % oder mehr in {c.get('trend_months', 3)} Monaten |
| Beobachten | mind. {int(c.get('min_open', 20) / 2)} offene Prüfungen und Abbauzeit ≥ {c.get('watch_months', 3)} Monate oder + {fmt_number(c.get('watch_trend', .1) * 100)} % |
| Rückstau sinkt | − {fmt_number(abs(c.get('falling_trend', -.25)) * 100)} % oder mehr bei vorher mind. {c.get('min_open', 20)} offenen Prüfungen |
| Geringe Datenbasis | weniger als {c.get('min_new_12m', 30)} neu registrierte Einheiten in 12 Monaten |

**Engpass-Indikator** {badge('modell')}: Mittelwert der Perzentilränge aus Abbauzeit, Veränderung des Rückstaus und
Anteil offener Prüfungen an den Neuregistrierungen der letzten 12 Monate (0–100, relativ zu allen bewerteten
Netzbetreibern der Auswahl).

**Grenzen:** Der Rückstau ist aus dem jeweils aktuellen Registerstand rekonstruiert. Später gelöschte oder geänderte
Einträge fehlen in der Vergangenheit; Nachregistrierungen können den Rückstau vorübergehend erhöhen. Offene Prüfungen
zeigen, dass ein Netzbetreiber Registrierungen noch nicht bestätigt hat – sie belegen keinen physikalischen
Netzengpass und keine Verzögerung des eigentlichen Netzanschlusses. Alle Technologien (PV ab 2 kW, Wind,
Batteriespeicher; ohne Anlagen in Planung) werden zusammen betrachtet.
""", unsafe_allow_html=True)

export = show.copy()
download_buttons(export, "engpass_monitor", "netzbetreiber", key="dl_engpass",
                 info={"Datenstand": fmt_date(stand), "Quelle": "Marktstammdatenregister, © Bundesnetzagentur, dl-de/by-2-0; eigene Berechnung"})
st.caption("Quelle: Marktstammdatenregister (© Bundesnetzagentur, Datenlizenz Deutschland – Namensnennung 2.0), "
           f"eigene Auswertung · Datenstand {fmt_date(stand)}" + (" · SYNTHETISCHE DEMODATEN" if demo else ""))
