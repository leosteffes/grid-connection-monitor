"""Kennzahlen, Zeitreihen und automatisch formulierte Kernaussagen.

Alle Funktionen sind frei von Streamlit und damit direkt testbar.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from src import scoring
from src.data_cleaning import classify
from src.utils import (
    TECH_BESS,
    TECH_PV,
    TECH_WIND,
    TECHNOLOGIES,
    fmt_int,
    fmt_month,
    fmt_mw,
    fmt_pct,
    safe_div,
    settings,
)

FREQ_MAP = {"Monat": "M", "Quartal": "Q", "Jahr": "Y"}


# ---------------------------------------------------------------------------
# Zeitfenster
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Windows:
    start: pd.Timestamp       # Beginn gewählter Zeitraum (Monatsanfang)
    end: pd.Timestamp         # Ende gewählter Zeitraum (Monatsanfang des letzten Monats)
    months: int               # Länge des aktuellen Fensters
    cur_start: pd.Timestamp
    prev_start: pd.Timestamp
    prev_end: pd.Timestamp
    yoy_start: pd.Timestamp
    yoy_end: pd.Timestamp

    @property
    def range_months(self) -> int:
        return (self.end.year - self.start.year) * 12 + self.end.month - self.start.month + 1

    def label_current(self) -> str:
        return f"{fmt_month(self.cur_start)} – {fmt_month(self.end)}"

    def label_previous(self) -> str:
        return f"{fmt_month(self.prev_start)} – {fmt_month(self.prev_end)}"

    def label_yoy(self) -> str:
        return f"{fmt_month(self.yoy_start)} – {fmt_month(self.yoy_end)}"


def make_windows(start: Any, end: Any, months: int) -> Windows:
    start = pd.Timestamp(start).to_period("M").to_timestamp()
    end = pd.Timestamp(end).to_period("M").to_timestamp()
    months = max(1, int(months))
    cur_start = max(start, end - pd.DateOffset(months=months - 1))
    span = (end.year - cur_start.year) * 12 + end.month - cur_start.month + 1
    prev_end = cur_start - pd.DateOffset(months=1)
    prev_start = cur_start - pd.DateOffset(months=span)
    return Windows(
        start=start, end=end, months=span, cur_start=cur_start, prev_start=prev_start, prev_end=prev_end,
        yoy_start=cur_start - pd.DateOffset(years=1), yoy_end=end - pd.DateOffset(years=1),
    )


def _between(df: pd.DataFrame, col: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if df.empty or col not in df:
        return df.iloc[0:0]
    month = df[col].dt.to_period("M").dt.to_timestamp() if col != "month" else df[col]
    return df[(month >= start) & (month <= end)]


# ---------------------------------------------------------------------------
# Netzanschlussvorgänge je Netzbetreiber
# ---------------------------------------------------------------------------
def gfk_mode(gfk: pd.DataFrame) -> str:
    """'latest' für Stichtagsbestände (z. B. GFK-Monitor), 'sum' für Monatswerte."""
    mode = str(settings().get("gfk_aggregation", "auto"))
    if mode in ("latest", "sum"):
        return mode
    if not gfk.empty and "q25_days" in gfk and gfk["q25_days"].notna().any():
        return "latest"
    return "sum"


def reduce_period(frame: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Bei Stichtagsdaten nur den jüngsten Stand je Netzbetreiber im Zeitraum behalten."""
    if mode != "latest" or frame.empty:
        return frame
    last = frame.groupby("operator")["month"].transform("max")
    return frame[frame["month"] == last]


def operator_request_table(gfk: pd.DataFrame, win: Windows) -> pd.DataFrame:
    cfg = settings().get("analysis", {})
    min_base = cfg.get("min_base_requests_for_growth", 10)
    cols = ["operator", "requests_range", "requests_current", "requests_previous", "requests_yoy",
            "capacity_range_mw", "capacity_current_mw", "change_prev", "change_yoy", "request_growth",
            "share_range", "months_with_data", "months_expected", "completeness", "avg_monthly_change",
            "processing_days", "q25_days", "q75_days", "unchecked_share", "source_rank", "open_current"]
    if gfk.empty:
        return pd.DataFrame(columns=cols)
    mode = gfk_mode(gfk)

    def agg(frame: pd.DataFrame, suffix: str) -> pd.DataFrame:
        g = frame.groupby("operator")
        return pd.DataFrame({
            f"requests_{suffix}": g["requests"].sum(min_count=1),
            f"capacity_{suffix}_mw": g["capacity_mw"].sum(min_count=1),
        })

    rng_all = _between(gfk, "month", win.start, win.end)
    rng = reduce_period(rng_all, mode)
    cur = reduce_period(_between(gfk, "month", win.cur_start, win.end), mode)
    prev = reduce_period(_between(gfk, "month", win.prev_start, win.prev_end), mode)
    yoy = reduce_period(_between(gfk, "month", win.yoy_start, win.yoy_end), mode)

    table = agg(rng, "range").join(agg(cur, "current"), how="outer")
    table["requests_previous"] = prev.groupby("operator")["requests"].sum(min_count=1)
    table["requests_yoy"] = yoy.groupby("operator")["requests"].sum(min_count=1)
    # Betreiber mit Daten in Vor-/Vorjahresperiode, aber nicht im aktuellen Fenster -> 0 Vorgänge
    has_any = table.index.isin(rng["operator"].unique())
    table = table[has_any]
    table["requests_current"] = table["requests_current"].fillna(0)

    table["change_prev"] = [safe_div(c - p, p) if pd.notna(p) else np.nan
                            for c, p in zip(table["requests_current"], table["requests_previous"])]
    table["change_yoy"] = [safe_div(c - p, p) if pd.notna(p) else np.nan
                           for c, p in zip(table["requests_current"], table["requests_yoy"])]
    table["request_growth"] = table["change_prev"].where(table["requests_previous"] >= min_base)

    total = table["requests_range"].sum()
    table["share_range"] = table["requests_range"] / total if total else np.nan

    monthly = rng_all.groupby(["operator", "month"])["requests"].sum(min_count=1).dropna()
    table["months_with_data"] = monthly.groupby(level=0).size()
    table["months_with_data"] = table["months_with_data"].fillna(0).astype(int)
    # erwartete Perioden: Monate im Zeitraum (Monatswerte) bzw. vorhandene Stichtage (Bestandsdaten)
    expected = win.range_months if mode == "sum" else max(1, rng_all["month"].nunique())
    table["months_expected"] = expected
    table["completeness"] = (table["months_with_data"] / expected).clip(upper=1)
    table["avg_monthly_change"] = (monthly.groupby(level=0).apply(_avg_monthly_growth)
                                   if not monthly.empty and mode == "sum" else np.nan)
    # Prüfdauer & Co.: jüngster Stand im Zeitraum (bei Monatswerten: Mittelwert).
    # Liegen mehrere Technologien vor, gilt PV (2–100 kWp) als Referenz – Mediane verschiedener
    # Technologien werden nicht gemittelt.
    proc = rng_all
    if "technology" in proc and proc["technology"].nunique() > 1 and (proc["technology"] == TECH_PV).any():
        proc = proc[proc["technology"] == TECH_PV]
    latest = reduce_period(proc, "latest").groupby("operator")
    for col in ("processing_days", "q25_days", "q75_days", "unchecked_share", "source_rank"):
        table[col] = latest[col].mean() if mode == "latest" else proc.groupby("operator")[col].mean()
    table["open_current"] = cur.groupby("operator")["open_requests"].sum(min_count=1)
    return table.reset_index().rename(columns={"index": "operator"})[cols]


def _avg_monthly_growth(series: pd.Series) -> float:
    """Durchschnittliche monatliche Veränderung (geometrisch) zwischen den ersten und letzten 3 Monaten."""
    values = series.sort_index(level=-1).to_numpy(dtype=float)
    if len(values) < 6:
        return np.nan
    first, last = values[:3].mean(), values[-3:].mean()
    if first <= 0 or last <= 0:
        return np.nan
    periods = len(values) - 3
    return (last / first) ** (1 / periods) - 1


# ---------------------------------------------------------------------------
# Zubau aus dem Marktstammdatenregister
# ---------------------------------------------------------------------------
def mastr_ref_date(mastr: pd.DataFrame, basis: str) -> pd.Series:
    """Bezugsdatum: 'Inbetriebnahme' (Fallback Registrierung) oder 'Registrierung'."""
    if mastr.empty:
        return pd.Series(dtype="datetime64[ns]")
    if basis == "Registrierung":
        return mastr["registration_date"].fillna(mastr["commissioning_date"])
    return mastr["commissioning_date"].fillna(mastr["registration_date"])


def with_ref_month(mastr: pd.DataFrame, basis: str, include_planned: bool = False) -> pd.DataFrame:
    if mastr.empty:
        return mastr.assign(ref_month=pd.Series(dtype="datetime64[ns]"))
    df = mastr if include_planned else mastr[~mastr["is_planned"]]
    df = df.assign(ref_month=mastr_ref_date(df, basis).dt.to_period("M").dt.to_timestamp())
    return df.dropna(subset=["ref_month"])


def operator_zubau_table(mastr_m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, suffix: str = "") -> pd.DataFrame:
    """Zubau (Anzahl und MW) je Netzbetreiber und Technologie im Zeitraum. Erwartet Spalte ref_month."""
    sub = mastr_m[(mastr_m["ref_month"] >= start) & (mastr_m["ref_month"] <= end) & mastr_m["operator"].notna()] if not mastr_m.empty else mastr_m
    names = {TECH_PV: "pv", TECH_WIND: "wind", TECH_BESS: "bess"}
    if sub is None or sub.empty:
        return pd.DataFrame(columns=["operator"] + [f"{k}_{m}{suffix}" for k in names.values() for m in ("mw", "n")]
                            + [f"pvlarge_mw{suffix}"])
    pivot_mw = sub.pivot_table(index="operator", columns="technology", values="capacity_mw", aggfunc="sum", fill_value=0)
    pivot_n = sub.pivot_table(index="operator", columns="technology", values="n_units", aggfunc="sum", fill_value=0)
    out = pd.DataFrame(index=pivot_mw.index)
    for tech, key in names.items():
        out[f"{key}_mw{suffix}"] = pivot_mw[tech] if tech in pivot_mw else 0.0
        out[f"{key}_n{suffix}"] = pivot_n[tech] if tech in pivot_n else 0
    # PV-Großanlagen (ab 1 MW je Einheit) – für den GPI, damit kleine PV nicht doppelt zählt
    pv = sub[sub["technology"] == TECH_PV]
    out[f"pvlarge_mw{suffix}"] = pv[_is_large_pv(pv)].groupby("operator")["capacity_mw"].sum() if not pv.empty else 0.0
    out[f"pvlarge_mw{suffix}"] = out[f"pvlarge_mw{suffix}"].fillna(0.0)
    return out.reset_index()


def _is_large_pv(pv: pd.DataFrame) -> pd.Series:
    per_unit = pv["capacity_mw"] / pv["n_units"].where(pv["n_units"] > 0) if "n_units" in pv else pv["capacity_mw"]
    large = per_unit >= 1
    if "size_class_given" in pv:
        given = pv["size_class_given"].map(FINE_TO_CAPACITY)
        large = large.where(given.isna(), given != "unter 1 MW")
    return large.fillna(False).astype(bool)


# ---------------------------------------------------------------------------
# Gesamttabelle je Netzbetreiber inkl. Grid Pressure Index
# ---------------------------------------------------------------------------
def build_operator_table(gfk: pd.DataFrame, mastr_m: pd.DataFrame, operators: pd.DataFrame, win: Windows) -> pd.DataFrame:
    req = operator_request_table(gfk, win)
    zubau_range = operator_zubau_table(mastr_m, win.start, win.end)
    gpi_months = settings().get("analysis", {}).get("zubau_window_months", 12)
    gpi_start = win.end - pd.DateOffset(months=gpi_months - 1)
    zubau_gpi = operator_zubau_table(mastr_m, gpi_start, win.end, suffix="_gpi")

    table = req.merge(zubau_range, on="operator", how="outer").merge(zubau_gpi, on="operator", how="left")
    if table.empty:
        return table
    table = table.merge(operators[["operator", "state"]], on="operator", how="left")
    for col in [c for c in table.columns if c.startswith(("pv_", "pvlarge_", "wind_", "bess_"))]:
        table[col] = table[col].fillna(0)
    # Zubau-Komponenten nur, wenn der Betreiber überhaupt Registerdaten zugeordnet hat
    has_mastr = table["operator"].isin(set(mastr_m["operator"].dropna())) if not mastr_m.empty else pd.Series(False, index=table.index)
    table["has_mastr"] = has_mastr
    for col in [c for c in table.columns if c.startswith(("pv_", "wind_", "bess_")) and c.endswith(("_mw", "_n"))]:
        table[col] = table[col].where(has_mastr)  # ohne Registerzuordnung: unbekannt statt 0
    table["bess_mw_gpi"] = table["bess_mw_gpi"].where(has_mastr)
    # Nur Wind + PV ab 1 MW: kleine PV-Anlagen stecken bereits im Vorgangsvolumen (keine Doppelzählung)
    table["pv_wind_mw_gpi"] = (table["pvlarge_mw_gpi"] + table["wind_mw_gpi"]).where(has_mastr)
    table["has_requests"] = table["requests_range"].notna()
    table = scoring.compute_gpi(table)
    table["data_quality"] = table.apply(_quality_label, axis=1)
    return table.sort_values(["requests_current", "gpi"], ascending=False, na_position="last").reset_index(drop=True)


def _quality_label(row: pd.Series) -> str:
    cfg = settings().get("data_quality", {})
    comp = row.get("completeness")
    if pd.isna(comp):
        return "nur Registerdaten" if row.get("has_mastr") else "keine Daten"
    level = "hoch" if comp >= cfg.get("high", 0.9) else "mittel" if comp >= cfg.get("medium", 0.6) else "niedrig"
    return level if row.get("has_mastr") else f"{level} (ohne Registerzuordnung)"


def gpi_history(gfk: pd.DataFrame, mastr_m: pd.DataFrame, operators: pd.DataFrame, win: Windows,
                selected: list[str] | None = None, step_months: int = 3) -> pd.DataFrame:
    """Grid Pressure Index zu mehreren Stichtagen (Quartalsschritte) im gewählten Zeitraum."""
    rows = []
    ends = pd.date_range(win.start + pd.DateOffset(months=win.months - 1), win.end, freq=f"{step_months}MS")
    if len(ends) == 0 or ends[-1] != win.end:
        ends = ends.append(pd.DatetimeIndex([win.end]))
    for end in ends:
        w = make_windows(win.start, end, win.months)
        table = build_operator_table(gfk, mastr_m, operators, w)
        if table.empty:
            continue
        if selected:
            table = table[table["operator"].isin(selected)]
        rows.append(table[["operator", "gpi"]].assign(stichtag=end))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["operator", "gpi", "stichtag"])


# ---------------------------------------------------------------------------
# Zeitreihen
# ---------------------------------------------------------------------------
def to_period_start(series: pd.Series, freq: str) -> pd.Series:
    code = FREQ_MAP.get(freq, freq)
    return series.dt.to_period(code).dt.start_time


def aggregate_time(df: pd.DataFrame, date_col: str, values: dict[str, tuple[str, str]], freq: str = "Monat",
                   by: str | None = None) -> pd.DataFrame:
    """Aggregiert nach Monat/Quartal/Jahr. values: {neuer_name: (spalte, aggfunc)}."""
    if df.empty:
        return pd.DataFrame(columns=["period"] + ([by] if by else []) + list(values))
    frame = df.assign(period=to_period_start(df[date_col], freq))
    keys = ["period"] + ([by] if by else [])
    out = frame.groupby(keys, observed=True).agg(**{k: v for k, v in values.items()}).reset_index()
    return out


def complete_months(df: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, by: str | None, value_cols: list[str], freq: str = "Monat") -> pd.DataFrame:
    """Füllt fehlende Perioden mit 0, damit Liniendiagramme keine Lücken überspringen."""
    code = FREQ_MAP.get(freq, freq)
    periods = pd.period_range(start, end, freq=code).start_time
    if by:
        groups = df[by].dropna().unique() if not df.empty else []
        idx = pd.MultiIndex.from_product([periods, groups], names=["period", by])
        return df.set_index(["period", by]).reindex(idx)[value_cols].fillna(0).reset_index()
    return df.set_index("period").reindex(periods)[value_cols].fillna(0).rename_axis("period").reset_index()


def index_to_start(df: pd.DataFrame, group: str, value: str) -> pd.DataFrame:
    """Normalisiert je Gruppe auf Startwert 100 (erste Periode mit Wert > 0)."""
    out = []
    for name, part in df.sort_values("period").groupby(group):
        base = part.loc[part[value] > 0, value]
        base_val = base.iloc[0] if not base.empty else np.nan
        out.append(part.assign(index=part[value] / base_val * 100 if pd.notna(base_val) else np.nan))
    return pd.concat(out, ignore_index=True) if out else df.assign(index=np.nan)


def add_rolling(df: pd.DataFrame, value: str, windows: tuple[int, ...] = (3, 12), group: str | None = None) -> pd.DataFrame:
    df = df.sort_values("period").copy()
    for w in windows:
        name = f"{value}_ma{w}"
        if group:
            df[name] = df.groupby(group)[value].transform(lambda s: s.rolling(w, min_periods=w).mean())
        else:
            df[name] = df[value].rolling(w, min_periods=w).mean()
    return df


def add_yoy(df: pd.DataFrame, value: str, freq: str, group: str | None = None) -> pd.DataFrame:
    lag = {"Monat": 12, "Quartal": 4, "Jahr": 1}[freq]
    df = df.sort_values("period").copy()
    shifted = df.groupby(group)[value].shift(lag) if group else df[value].shift(lag)
    df[f"{value}_yoy"] = (df[value] - shifted) / shifted.replace(0, np.nan)
    return df


# ---------------------------------------------------------------------------
# Übersichtskennzahlen und Kernaussagen
# ---------------------------------------------------------------------------
def overview_kpis(gfk: pd.DataFrame, mastr_m: pd.DataFrame, table: pd.DataFrame, win: Windows) -> dict[str, Any]:
    cfg = settings().get("analysis", {})
    mode = gfk_mode(gfk)
    cur = reduce_period(_between(gfk, "month", win.cur_start, win.end), mode)
    prev = reduce_period(_between(gfk, "month", win.prev_start, win.prev_end), mode)
    yoy = reduce_period(_between(gfk, "month", win.yoy_start, win.yoy_end), mode)
    rng = reduce_period(_between(gfk, "month", win.start, win.end), mode)
    k: dict[str, Any] = {
        "requests_range": rng["requests"].sum() if not rng.empty else np.nan,
        "capacity_range": rng["capacity_mw"].sum(min_count=1) if not rng.empty else np.nan,
        "requests_current": cur["requests"].sum() if not cur.empty else np.nan,
        "requests_previous": prev["requests"].sum(min_count=1) if not prev.empty else np.nan,
        "requests_yoy": yoy["requests"].sum(min_count=1) if not yoy.empty else np.nan,
        "n_operators": int(rng["operator"].nunique()) if not rng.empty else 0,
    }
    k["change_prev"] = safe_div(k["requests_current"] - k["requests_previous"], k["requests_previous"])
    k["change_yoy"] = safe_div(k["requests_current"] - k["requests_yoy"], k["requests_yoy"])
    valid = table.dropna(subset=["requests_current"]) if not table.empty else table
    k["top_operator"] = valid.sort_values("requests_current", ascending=False)["operator"].iloc[0] if not valid.empty and valid["requests_current"].max() > 0 else None
    growth_base = cfg.get("min_requests_for_growth_ranking", 20)
    gr = table[(table["requests_previous"] >= growth_base)].dropna(subset=["change_prev"]) if not table.empty else table
    if not gr.empty:
        best = gr.sort_values("change_prev", ascending=False).iloc[0]
        k["fastest_operator"], k["fastest_change"] = best["operator"], best["change_prev"]
    else:
        k["fastest_operator"], k["fastest_change"] = None, np.nan
    z = mastr_m[(mastr_m["ref_month"] >= win.start) & (mastr_m["ref_month"] <= win.end)] if not mastr_m.empty else mastr_m
    if z is not None and not z.empty:
        k["zubau_by_tech"] = z.groupby("technology").agg(sum=("capacity_mw", "sum"), size=("n_units", "sum"))
    else:
        k["zubau_by_tech"] = pd.DataFrame(columns=["sum", "size"])
    # Prüfdauer (nur wenn vorhanden): Median über Netzbetreiber, gewichteter Wert, schnellster/langsamster
    pt = table.dropna(subset=["processing_days"]) if not table.empty and "processing_days" in table else pd.DataFrame()
    k["has_processing"] = not pt.empty
    if not pt.empty:
        k["processing_median_ops"] = float(pt["processing_days"].median())
        k["slowest"] = pt.sort_values("processing_days", ascending=False).iloc[0][["operator", "processing_days"]].tolist()
        k["fastest"] = pt.sort_values("processing_days").iloc[0][["operator", "processing_days"]].tolist()
        k["unchecked_median"] = float(pt["unchecked_share"].median()) if pt["unchecked_share"].notna().any() else np.nan
        k["n_over_180"] = int((pt["processing_days"] > 180).sum())
        k["n_processing"] = len(pt)
    return k


def tech_growth(gfk: pd.DataFrame, win: Windows) -> pd.DataFrame:
    """Veränderung der Vorgänge je Technologie (aktuelles Fenster vs. Vorperiode)."""
    mode = gfk_mode(gfk)
    cur = reduce_period(_between(gfk, "month", win.cur_start, win.end), mode).groupby("technology")["requests"].sum()
    prev = reduce_period(_between(gfk, "month", win.prev_start, win.prev_end), mode).groupby("technology")["requests"].sum()
    df = pd.DataFrame({"current": cur, "previous": prev}).fillna(0)
    df["change"] = [safe_div(c - p, p) for c, p in zip(df["current"], df["previous"])]
    return df.reset_index().rename(columns={"index": "technology"})


def key_insights(kpis: dict[str, Any], table: pd.DataFrame, gfk: pd.DataFrame, win: Windows, max_items: int = 5) -> list[str]:
    """Formuliert 3-5 Aussagen ausschließlich aus vorhandenen Werten."""
    out: list[str] = []
    span = "Monat" if win.months == 1 else f"{win.months}-Monats-Zeitraum"
    if pd.notna(kpis.get("change_prev")):
        direction = "gestiegen" if kpis["change_prev"] > 0 else "gesunken" if kpis["change_prev"] < 0 else "unverändert geblieben"
        out.append(
            f"Die Zahl der erfassten Netzanschlussvorgänge ist im aktuellen {span} ({win.label_current()}) gegenüber dem "
            f"vorherigen Zeitraum um {fmt_pct(abs(kpis['change_prev']), signed=False)} {direction}."
            if direction != "unverändert geblieben" else
            "Die Zahl der erfassten Netzanschlussvorgänge ist gegenüber dem vorherigen Zeitraum unverändert geblieben."
        )
    tg = tech_growth(gfk, win) if not gfk.empty else pd.DataFrame()
    tg = tg[(tg["previous"] >= 10) & tg["change"].notna()] if not tg.empty else tg
    if not tg.empty and len(tg) >= 2:
        best = tg.sort_values("change", ascending=False).iloc[0]
        out.append(f"{best['technology']} weisen im aktuellen Zeitraum mit {fmt_pct(best['change'])} die höchste Wachstumsrate der Netzanschlussvorgänge auf."
                   .replace("Photovoltaik weisen", "Photovoltaik weist").replace("Windenergie weisen", "Windenergie weist"))
    if not table.empty and table["requests_range"].sum() > 0:
        top5 = table.sort_values("requests_range", ascending=False).head(5)
        share = top5["requests_range"].sum() / table["requests_range"].sum()
        if len(table) > 5:
            out.append(f"Die fünf aktivsten Netzbetreiber vereinen {fmt_pct(share, signed=False)} der erfassten Vorgänge im gewählten Zeitraum.")
    if kpis.get("fastest_operator") and pd.notna(kpis.get("fastest_change")):
        out.append(f"Das stärkste Wachstum ggü. der Vorperiode zeigt {kpis['fastest_operator']} ({fmt_pct(kpis['fastest_change'])}).")
    zt = kpis.get("zubau_by_tech")
    if isinstance(zt, pd.DataFrame) and TECH_BESS in zt.index and zt.loc[TECH_BESS, "size"] > 0:
        out.append(
            f"Im Marktstammdatenregister sind im gewählten Zeitraum {fmt_int(zt.loc[TECH_BESS, 'size'])} Batteriespeicher "
            f"mit zusammen {fmt_mw(zt.loc[TECH_BESS, 'sum'])} erfasst."
        )
    if kpis.get("has_processing"):
        out.append(
            f"Die Prüfdauer (Median je Netzbetreiber) liegt über {fmt_int(kpis['n_processing'])} Netzbetreiber hinweg im Median "
            f"bei {fmt_int(kpis['processing_median_ops'])} Tagen."
        )
        out.append(
            f"Die Spanne reicht von {fmt_int(kpis['fastest'][1])} {'Tag' if kpis['fastest'][1] == 1 else 'Tagen'} ({kpis['fastest'][0]}) bis "
            f"{fmt_int(kpis['slowest'][1])} Tagen ({kpis['slowest'][0]})."
        )
        if kpis["n_over_180"]:
            out.append(f"Bei {fmt_int(kpis['n_over_180'])} Netzbetreibern liegt der Median der Prüfdauer über 180 Tagen.")
    if pd.notna(kpis.get("change_yoy")) and len(out) < max_items:
        out.append(f"Gegenüber dem Vorjahreszeitraum ({win.label_yoy()}) liegt das Vorgangsvolumen bei {fmt_pct(kpis['change_yoy'])}.")
    return out[:max_items]


# ---------------------------------------------------------------------------
# BESS
# ---------------------------------------------------------------------------
FINE_TO_BESS = {
    "unter 30 kW": "Heimspeicher (unter 30 kW)",
    "30 kW bis unter 1 MW": "Gewerbespeicher (30 kW bis unter 1 MW)",
    "1 bis unter 10 MW": "Großspeicher (1 bis unter 10 MW)",
    "10 bis unter 50 MW": "Großspeicher (ab 10 MW)",
    "50 bis unter 100 MW": "Großspeicher (ab 10 MW)",
    "ab 100 MW": "Großspeicher (ab 10 MW)",
}
FINE_TO_CAPACITY = {
    "unter 30 kW": "unter 1 MW", "30 kW bis unter 1 MW": "unter 1 MW", "1 bis unter 10 MW": "1 bis unter 10 MW",
    "10 bis unter 50 MW": "10 bis unter 50 MW", "50 bis unter 100 MW": "50 bis unter 100 MW", "ab 100 MW": "ab 100 MW",
}


def bess_size_classes(bess: pd.DataFrame) -> pd.Series:
    """Größenklassen je Einheit; bei verdichteten Daten aus der mitgelieferten Feinklasse abgeleitet."""
    classes = settings().get("bess_size_classes", [])
    computed = classify(bess["capacity_mw"] * 1000, classes)
    if "size_class_given" in bess and bess["size_class_given"].notna().any():
        return bess["size_class_given"].map(FINE_TO_BESS).fillna(computed)
    return computed


def capacity_classes_units(mastr: pd.DataFrame) -> pd.Series:
    computed = capacity_classes(mastr["capacity_mw"])
    if "size_class_given" in mastr and mastr["size_class_given"].notna().any():
        return mastr["size_class_given"].map(FINE_TO_CAPACITY).fillna(computed)
    return computed


def capacity_classes(values_mw: pd.Series) -> pd.Series:
    return classify(values_mw, settings().get("capacity_classes", []))


# ---------------------------------------------------------------------------
# Datenqualität
# ---------------------------------------------------------------------------
def coverage_by_month(gfk: pd.DataFrame, mastr_m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    periods = pd.period_range(start, end, freq="M").start_time
    g = gfk.groupby("month").agg(gfk_zeilen=("requests", "size"), gfk_netzbetreiber=("operator", "nunique")) if not gfk.empty else pd.DataFrame()
    m = mastr_m.groupby("ref_month").agg(mastr_einheiten=("n_units", "sum")) if not mastr_m.empty else pd.DataFrame()
    out = pd.DataFrame(index=periods)
    out = out.join(g).join(m)
    for col in ("gfk_zeilen", "gfk_netzbetreiber", "mastr_einheiten"):
        if col not in out:
            out[col] = 0
    return out.fillna(0).rename_axis("period").reset_index()


def technologies() -> list[str]:
    return TECHNOLOGIES
