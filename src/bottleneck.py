"""Überlastungs-Monitor: Kapazität, Zugang und offene Netzbetreiberprüfungen je Netzbetreiber.

Grundlage ist data/mastr/mastr_rueckstau.csv.gz (erzeugt von scripts/prepare_mastr.py aus dem
MaStR-Gesamtdatenexport): je Netzbetreiber und Monat neu registrierte Einheiten, abgeschlossene
Netzbetreiberprüfungen und offene (ungeprüfte) Einheiten. Im Demo-Modus: data/demo/sample_rueckstau.csv.
Alle Technologien (PV ab 2 kW, Wind, Batteriespeicher) werden zusammen betrachtet.

Kennzahlen je Netzbetreiber
  Kapazität      Ø abgeschlossene Prüfungen je Monat (letzte 12 vollständige Monate)
  Zugang         Ø neu registrierte Einheiten je Monat (letzte 3 vollständige Monate)
  Auslastung     Zugang ÷ Kapazität (über 100 % = es kommt mehr herein, als typischerweise bearbeitet wird)
  Offen          ungeprüfte Einheiten zum Datenstand
  Arbeitsvorrat  Offen ÷ Kapazität = Monate, die der Netzbetreiber bei typischem Tempo für den Bestand bräuchte
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from src.utils import settings

ROOT = Path(__file__).resolve().parent.parent
REAL_FILE = ROOT / "data" / "mastr" / "mastr_rueckstau.csv.gz"
DEMO_FILE = ROOT / "data" / "demo" / "sample_rueckstau.csv"

COLUMNS = {
    "Monat": "month", "Netzbetreiber": "operator", "Netzbetreiber MaStR-Nr": "operator_id", "Bundesland": "state",
    "Spannungsebene": "level",
    "Neu registriert": "new", "Prüfungen abgeschlossen": "done", "Offen gesamt": "open", "Offen > 60 Tage": "open60",
    "Prüfdauer Median abgeschlossen (Tage)": "median_done", "Stand": "stand",
}

# Reihenfolge = Priorität in Tabellen
STATUS = {
    "overloaded": ("Überlastet", "#C0392B"),
    "rising": ("Überlastung droht", "#E67E22"),
    "tight": ("Angespannt", "#F1C40F"),
    "ok": ("Im Rahmen", "#7DBE6E"),
    "few": ("Geringe Datenbasis", "#A0A7B0"),
}
WHITE_TEXT = ("overloaded", "few")

LABELS = {
    "status_label": "Status", "operator": "Netzbetreiber", "state": "Bundesland",
    "open": "Offen (ungeprüft)", "capacity": "Kapazität/Monat", "inflow": "Zugang/Monat", "load": "Auslastung 3 Mon.",
    "load_12m": "Auslastung 12 Mon.", "inflow_12m": "Zugang/Monat (12 Mon.)",
    "backlog_months": "Arbeitsvorrat (Monate)", "open_change": "Offen ggü. Vorquartal", "median_recent": "Prüfdauer zuletzt (Tage)",
    "open60": "davon > 60 Tage", "indicator": "Überlastungs-Indikator",
}


def cfg() -> dict:
    return settings().get("bottleneck", {})


def source_file(demo: bool) -> Path | None:
    path = DEMO_FILE if demo else REAL_FILE
    return path if path.exists() else None


LEVELS = ["Niederspannung", "Mittelspannung", "Hoch-/Höchstspannung"]
LEVEL_COLORS = {"Niederspannung": "#8DB8E8", "Mittelspannung": "#1F5FA8", "Hoch-/Höchstspannung": "#0B2E59", "unbekannt": "#A0A7B0"}


@st.cache_data(show_spinner="Daten zur Netzbetreiberprüfung werden geladen …")
def _read_levels(path: str, mtime: float) -> pd.DataFrame:
    """Rohdaten je Netzbetreiber × Spannungsebene × Monat (falls die Datei die Spannungsebene enthält)."""
    df = pd.read_csv(path, sep=";", dtype={"Netzbetreiber MaStR-Nr": str})
    df = df.rename(columns=COLUMNS)
    df = df[[c for c in COLUMNS.values() if c in df]]
    df["operator"] = df["operator"].astype(str).str.normalize("NFKC").str.strip()
    df["month"] = pd.PeriodIndex(df["month"].astype(str), freq="M").to_timestamp()
    df["stand"] = pd.to_datetime(df["stand"], errors="coerce")
    for c in ("new", "done", "open", "open60", "median_done"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if "level" not in df:
        df["level"] = "unbekannt"
    df["level"] = df["level"].fillna("unbekannt")
    return df


@st.cache_data(show_spinner=False)
def _read(path: str, mtime: float) -> pd.DataFrame:
    """Summe über alle Spannungsebenen je Netzbetreiber und Monat."""
    df = _read_levels(path, mtime)
    keys = ["month", "operator", "operator_id", "state", "stand"]
    df = df.assign(_w=df["median_done"] * df["done"])
    g = df.groupby(keys, dropna=False, as_index=False)[["new", "done", "open", "open60", "_w"]].sum()
    g["median_done"] = g["_w"] / g["done"].where(g["done"] > 0)
    return g.drop(columns="_w")


def load(demo: bool) -> pd.DataFrame:
    path = source_file(demo)
    if path is None:
        return pd.DataFrame(columns=[c for c in COLUMNS.values() if c != "level"])
    return _read(str(path), path.stat().st_mtime)


def load_levels(demo: bool) -> pd.DataFrame:
    path = source_file(demo)
    if path is None:
        return pd.DataFrame(columns=list(COLUMNS.values()))
    return _read_levels(str(path), path.stat().st_mtime)


def has_levels(demo: bool) -> bool:
    lv = load_levels(demo)
    return not lv.empty and lv["level"].isin(LEVELS).any()


def periods(df: pd.DataFrame) -> dict:
    """Bezugszeiträume: letzter vollständiger Monat, Kapazitäts- und Zugangsfenster."""
    c = cfg()
    stand = df["stand"].max()
    last = df["month"].max()
    partial = pd.notna(stand) and stand < (last + pd.offsets.MonthEnd(0))
    full_end = last - pd.DateOffset(months=1) if partial else last
    cap_n, inf_n, tr_n = int(c.get("capacity_months", 12)), int(c.get("inflow_months", 3)), int(c.get("trend_months", 3))
    return {
        "stand": stand, "last": last, "full_end": full_end,
        "cap_start": full_end - pd.DateOffset(months=cap_n - 1), "cap_n": cap_n,
        "inf_start": full_end - pd.DateOffset(months=inf_n - 1), "inf_n": inf_n,
        "ref": full_end - pd.DateOffset(months=tr_n), "trend_n": tr_n,
    }


def _weighted_median(df: pd.DataFrame) -> pd.Series:
    """Mit der Zahl abgeschlossener Prüfungen gewichteter Mittelwert der Monatsmediane (Näherung)."""
    d = df.dropna(subset=["median_done"])
    d = d[d["done"] > 0]
    if d.empty:
        return pd.Series(dtype=float)
    w = d.assign(x=d["median_done"] * d["done"]).groupby("operator")[["x", "done"]].sum()
    return w["x"] / w["done"]


def assess(df: pd.DataFrame) -> pd.DataFrame:
    """Kennzahlen und Status je Netzbetreiber zum jüngsten Datenstand."""
    if df.empty:
        return pd.DataFrame()
    c = cfg()
    p = periods(df)
    in_cap = df[(df["month"] >= p["cap_start"]) & (df["month"] <= p["full_end"])]
    in_inf = df[(df["month"] >= p["inf_start"]) & (df["month"] <= p["full_end"])]
    now = df[df["month"] == p["last"]].set_index("operator")
    ref = df[df["month"] == p["ref"]].set_index("operator")
    g = df.groupby("operator")
    out = pd.DataFrame({
        "state": g["state"].last(),
        "operator_id": g["operator_id"].last(),
        "open": now["open"], "open60": now["open60"], "open_ref": ref["open"],
        "capacity": in_cap.groupby("operator")["done"].sum() / p["cap_n"],
        "inflow": in_inf.groupby("operator")["new"].sum() / p["inf_n"],
        "inflow_12m": in_cap.groupby("operator")["new"].sum() / p["cap_n"],
        "new_12m": in_cap.groupby("operator")["new"].sum(),
        "median_recent": _weighted_median(in_inf),
    })
    num = ["open", "open60", "open_ref", "capacity", "inflow", "inflow_12m", "new_12m"]
    out[num] = out[num].fillna(0)
    cap = out["capacity"].where(out["capacity"] > 0)
    out["load"] = out["inflow"] / cap
    out["load_12m"] = out["inflow_12m"] / cap
    out["backlog_months"] = out["open"] / cap
    no_cap = out["capacity"] <= 0
    out.loc[no_cap & (out["open"] > 0), "backlog_months"] = np.inf
    out.loc[no_cap & (out["inflow"] > 0), "load"] = np.inf
    out.loc[no_cap & (out["inflow_12m"] > 0), "load_12m"] = np.inf
    out["open_change"] = out["open"] - out["open_ref"]
    out["status"] = out.apply(_status, axis=1)

    ok = out["status"] != "few"
    parts = []
    for col in ("backlog_months", "load"):
        v = out.loc[ok, col].replace(np.inf, np.nan)
        v = v.fillna(v.max() * 1.1 if v.notna().any() else 0)
        parts.append(v.rank(pct=True) * 100)
    out["indicator"] = pd.concat(parts, axis=1).mean(axis=1).round(1) if parts else np.nan
    out["status_label"] = out["status"].map(lambda s: STATUS[s][0])
    out["status_color"] = out["status"].map(lambda s: STATUS[s][1])
    out["priority"] = out["status"].map({k: i for i, k in enumerate(STATUS)})
    out = out.reset_index().rename(columns={"index": "operator"})
    for k in ("stand", "full_end", "cap_start", "inf_start", "ref"):
        out[k] = p[k]
    return out.sort_values(["priority", "indicator"], ascending=[True, False]).reset_index(drop=True)


def _status(r: pd.Series) -> str:
    c = cfg()
    if r["new_12m"] < c.get("min_new_12m", 30):
        return "few"
    big = r["open"] >= c.get("min_open", 30)
    backlog, load = r["backlog_months"], r["load"]
    if big and backlog >= c.get("overloaded_backlog", 6):
        return "overloaded"
    if big and load >= c.get("rising_load", 1.2):
        return "rising"
    if r["open"] >= c.get("min_open", 30) / 2 and (backlog >= c.get("tight_backlog", 3) or load >= c.get("tight_load", 1.0)):
        return "tight"
    return "ok"


def national(df: pd.DataFrame) -> pd.DataFrame:
    """Summen je Monat über alle (angezeigten) Netzbetreiber."""
    if df.empty:
        return df
    return df.groupby("month", as_index=False)[["new", "done", "open", "open60"]].sum()


def by_state(assessed: pd.DataFrame) -> pd.DataFrame:
    a = assessed[assessed["status"] != "few"]
    g = a.groupby("state")
    out = pd.DataFrame({
        "open": g["open"].sum(), "capacity": g["capacity"].sum(), "inflow": g["inflow"].sum(),
        "n_operators": g.size(), "n_overloaded": g["status"].apply(lambda s: (s == "overloaded").sum()),
        "n_rising": g["status"].apply(lambda s: (s == "rising").sum()),
    })
    out["backlog_months"] = out["open"] / out["capacity"].where(out["capacity"] > 0)
    out["load"] = out["inflow"] / out["capacity"].where(out["capacity"] > 0)
    return out.reset_index()


def filtered(ctx, demo: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rohdaten und Bewertung, eingeschränkt auf Bundesland-Filter und (falls aktiv) die Beobachtungsliste.

    Die Bewertung erfolgt immer auf Basis aller Monate; die Einschränkung betrifft nur, welche Netzbetreiber gezeigt werden.
    """
    raw = load(demo)
    if raw.empty:
        return raw, pd.DataFrame()
    f = ctx.f
    data = raw[raw["state"].isin(f.states)] if f.states else raw
    if f.selection_active:
        data = data[data["operator"].isin(f.watchlist)]
    return data, assess(data)


def filtered_levels(ctx, demo: bool) -> pd.DataFrame:
    lv = load_levels(demo)
    if lv.empty:
        return lv
    f = ctx.f
    if f.states:
        lv = lv[lv["state"].isin(f.states)]
    if f.selection_active:
        lv = lv[lv["operator"].isin(f.watchlist)]
    return lv


def status_chips(assessed: pd.DataFrame) -> str:
    counts = assessed["status"].value_counts()
    return "".join(
        f'<span class="gcm-chip" style="background:{col};color:{"white" if key in WHITE_TEXT else "#1F2933"}">'
        f'{label}: {int(counts.get(key, 0))}</span>' for key, (label, col) in STATUS.items())


def table(assessed: pd.DataFrame, cols: list[str] | None = None) -> pd.DataFrame:
    """Anzeige-Tabelle mit deutschen Spaltennamen (Rohwerte, Formatierung über style_table)."""
    cols = cols or ["status_label", "operator", "state", "open", "capacity", "inflow", "load", "load_12m",
                    "backlog_months", "open_change", "median_recent", "indicator"]
    return assessed[cols].rename(columns=LABELS)


def style_table(show: pd.DataFrame, assessed: pd.DataFrame, extra: dict | None = None):
    from src.utils import fmt_number

    def num(d=0):
        return lambda v: "–" if pd.isna(v) else fmt_number(v, d)

    def pct(v):
        if pd.isna(v):
            return "–"
        return "kein Abschluss" if np.isinf(v) else fmt_number(v * 100) + " %"

    def months(v):
        if pd.isna(v):
            return "–"
        return "keine Prüfungen" if np.isinf(v) else fmt_number(v, 1)

    def signed(v):
        return "–" if pd.isna(v) else ("+" if v > 0 else "") + fmt_number(v)

    fmt = {LABELS["open"]: num(), LABELS["capacity"]: num(), LABELS["inflow"]: num(), LABELS["load"]: pct,
           LABELS["load_12m"]: pct, LABELS["inflow_12m"]: num(),
           LABELS["backlog_months"]: months, LABELS["open_change"]: signed, LABELS["median_recent"]: num(),
           LABELS["open60"]: num(), LABELS["indicator"]: num(1)}
    fmt.update(extra or {})
    styler = show.style.format({k: v for k, v in fmt.items() if k in show}, na_rep="–")
    if LABELS["status_label"] in show:
        status = assessed.loc[show.index, "status"]
        styler = styler.apply(lambda col: [
            f"background-color:{STATUS[s][1]};color:{'white' if s in WHITE_TEXT else '#1F2933'}" for s in status],
            subset=[LABELS["status_label"]])
    for key in ("load", "load_12m"):
        if LABELS[key] in show:
            styler = styler.apply(lambda col: ["color:#C0392B;font-weight:600" if pd.notna(v) and v >= 1 else "" for v in col],
                                  subset=[LABELS[key]])
    return styler


def explain_caption(p_or_row) -> str:
    c = cfg()
    return (f"**Kapazität** = Ø abgeschlossene Netzbetreiberprüfungen je Monat in den letzten {c.get('capacity_months', 12)} "
            f"Monaten · **Zugang** = Ø neu registrierte Anlagen je Monat in den letzten {c.get('inflow_months', 3)} Monaten · "
            "**Auslastung 3 Mon.** = Zugang der letzten 3 Monate ÷ Kapazität (aktuelle Lage) · **Auslastung 12 Mon.** = "
            "Ø Zugang der letzten 12 Monate ÷ Kapazität (Jahresbild, gleicht Saisoneffekte aus) – über 100 %: es kommt mehr "
            "herein, als typischerweise bearbeitet wird · "
            "**Offen** = registriert, Prüfung noch nicht abgeschlossen · **Arbeitsvorrat** = Offen ÷ Kapazität, also Monate "
            "für den Bestand bei typischem Tempo · **Offen ggü. Vorquartal** = Veränderung der offenen Fälle in "
            f"{c.get('trend_months', 3)} Monaten (rekonstruiert, siehe Methodik).")


def status_rules_md() -> str:
    c = cfg()
    return f"""
| Status | Regel |
|---|---|
| Überlastet | mind. {c.get('min_open', 30)} offene Prüfungen und Arbeitsvorrat ≥ {c.get('overloaded_backlog', 6)} Monate |
| Überlastung droht | mind. {c.get('min_open', 30)} offene Prüfungen und Zugang ≥ {int(c.get('rising_load', 1.2) * 100)} % der Kapazität |
| Angespannt | mind. {int(c.get('min_open', 30) / 2)} offene Prüfungen und Arbeitsvorrat ≥ {c.get('tight_backlog', 3)} Monate oder Zugang ≥ {int(c.get('tight_load', 1) * 100)} % der Kapazität |
| Im Rahmen | alle übrigen |
| Geringe Datenbasis | weniger als {c.get('min_new_12m', 30)} neu registrierte Anlagen in 12 Monaten |

**Überlastungs-Indikator** (0–100, modelliert): Mittelwert der Perzentilränge von Arbeitsvorrat und Auslastung unter
allen bewerteten Netzbetreibern der Auswahl. Schwellen anpassbar in `config/settings.yaml`.
"""


LIMITS_MD = """
**Grenzen:** Kapazität und Zugang stammen aus Registrierungs- und Prüfdatum im MaStR. Das Register speichert nur das
*letzte* Prüfdatum; erneute Prüfungen nach Änderungen zählen daher als spätere Abschlüsse und können die Kapazität leicht
überschätzen sowie den rekonstruierten Verlauf offener Fälle in der Vergangenheit erhöhen. Der Stand zum Datenstand ist davon
nicht betroffen. Offene Prüfungen zeigen, dass Registrierungen noch nicht bestätigt sind – sie belegen keinen
physikalischen Netzengpass und keine Verzögerung des eigentlichen Netzanschlusses. Betrachtet werden PV ab 2 kW, Wind und
Batteriespeicher (ohne Anlagen in Planung), registriert seit 01.01.2023.
"""


def operator_figure(one: pd.DataFrame, row: pd.Series, height: int = 440):
    """Zugang und abgeschlossene Prüfungen je Monat (Balken), Kapazität (Linie) und offene Fälle (rechte Achse)."""
    import plotly.graph_objects as go

    from src import charts
    from src.utils import fmt_int

    fig = go.Figure()
    fig.add_bar(x=one["month"], y=one["new"], name="Neu registriert (Zugang)", marker_color="#8DB8E8")
    fig.add_bar(x=one["month"], y=one["done"], name="Prüfungen abgeschlossen", marker_color="#1F5FA8")
    fig.add_hline(y=row["capacity"], line_dash="dash", line_color="#1F2933",
                  annotation_text=f"Kapazität Ø {fmt_int(row['capacity'])}/Monat", annotation_position="top left")
    fig.add_scatter(x=one["month"], y=one["open"], name="Offen (ungeprüft)", mode="lines+markers",
                    line={"color": "#C0392B", "width": 2.5}, yaxis="y2")
    charts.style(fig, height, None, "Anlagen je Monat")
    fig.update_layout(barmode="group", yaxis2={"overlaying": "y", "side": "right", "title": "offen", "showgrid": False,
                                               "rangemode": "tozero", "tickformat": ",.0f"})
    fig.update_xaxes(tickformat="%m/%Y")
    return fig


def levels_figure(lv: pd.DataFrame, height: int = 420):
    """Zugang und Prüfungen je Monat nach Spannungsebene (gestapelte Balken) und offene Fälle je Ebene (Linien)."""
    import plotly.graph_objects as go

    from src import charts

    g = lv.groupby(["month", "level"], as_index=False)[["new", "done", "open"]].sum()
    fig = go.Figure()
    order = [lvl for lvl in LEVELS + ["unbekannt"] if lvl in set(g["level"])]
    for lvl in order:
        d = g[g["level"] == lvl]
        col = LEVEL_COLORS.get(lvl, "#A0A7B0")
        fig.add_bar(x=d["month"], y=d["new"], name=f"Zugang {lvl}", marker_color=col, opacity=.45,
                    offsetgroup="new", legendgroup=lvl)
        fig.add_bar(x=d["month"], y=d["done"], name=f"Prüfungen {lvl}", marker_color=col,
                    offsetgroup="done", legendgroup=lvl)
    reds = {"Niederspannung": "#F1948A", "Mittelspannung": "#C0392B", "Hoch-/Höchstspannung": "#641E16", "unbekannt": "#BBBBBB"}
    for lvl in order:
        d = g[g["level"] == lvl]
        fig.add_scatter(x=d["month"], y=d["open"], name=f"Offen {lvl}", mode="lines+markers", yaxis="y2",
                        line={"color": reds.get(lvl, "#C0392B"), "width": 2.2}, legendgroup=lvl)
    charts.style(fig, height, None, "Anlagen je Monat (hell: Zugang, kräftig: Prüfungen)")
    fig.update_layout(barmode="relative", yaxis2={"overlaying": "y", "side": "right", "title": "offen", "showgrid": False,
                                                  "rangemode": "tozero", "tickformat": ",.0f"})
    fig.update_xaxes(tickformat="%m/%Y")
    return fig


def levels_table(lv: pd.DataFrame, assessed_row_months: dict | None = None) -> pd.DataFrame:
    """Kennzahlen je Spannungsebene zum Datenstand (offen, Kapazität, Zugang, Auslastung, Arbeitsvorrat)."""
    if lv.empty:
        return pd.DataFrame()
    tmp = lv.groupby(["month", "level"], as_index=False)[["new", "done", "open"]].sum()
    tmp["operator"], tmp["operator_id"], tmp["state"], tmp["open60"], tmp["median_done"] = tmp["level"], "", "", 0, np.nan
    tmp["stand"] = lv["stand"].max()
    a = assess(tmp)
    out = a[["operator", "open", "capacity", "inflow", "load", "load_12m", "backlog_months"]].rename(
        columns={"operator": "Spannungsebene"})
    out["_o"] = out["Spannungsebene"].map({k: i for i, k in enumerate(LEVELS + ["unbekannt"])})
    return out.sort_values("_o").drop(columns="_o").reset_index(drop=True)


def style_levels(t: pd.DataFrame):
    from src.utils import fmt_number
    show = t.rename(columns={k: LABELS.get(k, k) for k in t.columns})

    def pct(v):
        return "–" if pd.isna(v) else ("–" if np.isinf(v) else fmt_number(v * 100) + " %")

    def months(v):
        return "–" if pd.isna(v) or np.isinf(v) else fmt_number(v, 1)
    fmt = {LABELS["open"]: lambda v: fmt_number(v), LABELS["capacity"]: lambda v: fmt_number(v),
           LABELS["inflow"]: lambda v: fmt_number(v), LABELS["load"]: pct, LABELS["load_12m"]: pct,
           LABELS["backlog_months"]: months}
    return show.style.format({k: v for k, v in fmt.items() if k in show})


def levels_block(lv: pd.DataFrame, title_suffix: str = "", key: str = "lv") -> None:
    """Diagramm + Tabelle nach Spannungsebene (Nieder-, Mittel-, Hoch-/Höchstspannung)."""
    from src import charts

    if lv.empty or not lv["level"].isin(LEVELS).any():
        st.caption("Aufteilung nach Spannungsebene erscheint nach der nächsten Datenaktualisierung.")
        return
    st.markdown(f"**Nach Spannungsebene{title_suffix}**")
    t = levels_table(lv)
    present = [lvl for lvl in LEVELS if lvl in set(lv["level"])]
    cols = st.columns(len(present))
    for col, lvl in zip(cols, present):
        d = lv[lv["level"] == lvl].groupby("month", as_index=False)[["new", "done", "open"]].sum()
        row = t[t["Spannungsebene"] == lvl]
        cap = float(row["capacity"].iloc[0]) if not row.empty else float("nan")
        fig = operator_figure(d, pd.Series({"capacity": cap}), height=380)
        fig.update_layout(title={"text": f"{lvl} · offen: {int(d['open'].iloc[-1]):,}".replace(",", ".") if not d.empty else lvl,
                                 "font": {"size": 14}}, legend={"font": {"size": 10}}, margin={"l": 10, "r": 10})
        fig.update_yaxes(title_text=None)
        fig.update_layout(yaxis2={"title": None})
        col.plotly_chart(fig, width="stretch", config=charts.plotly_config(f"spannungsebene_{key}_{lvl[:4]}"),
                         key=f"fig_{key}_{lvl}")
    st.dataframe(style_levels(t), hide_index=True, width="stretch")
    st.caption("Spannungsebene laut Netzanschlusspunkt im MaStR. Umspannebene Mittel-/Niederspannung zählt zur Mittelspannung, "
               "Umspannebenen darüber zur Hoch-/Höchstspannung. Die Tabelle zeigt offene Prüfungen, Kapazität, Zugang, "
               "Auslastung und Arbeitsvorrat je Ebene.")
