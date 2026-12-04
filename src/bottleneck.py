"""Engpass-Monitor: offene Netzbetreiberprüfungen (Rückstau) je Netzbetreiber und Monat.

Grundlage ist die Datei data/mastr/mastr_rueckstau.csv.gz (erzeugt von scripts/prepare_mastr.py aus dem
MaStR-Gesamtdatenexport). Im Demo-Modus wird data/demo/sample_rueckstau.csv (synthetisch) verwendet.
Alle Technologien werden zusammen betrachtet.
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
    "Neu registriert": "new", "Prüfungen abgeschlossen": "done", "Offen gesamt": "open", "Offen > 60 Tage": "open60",
    "Prüfdauer Median abgeschlossen (Tage)": "median_done", "Stand": "stand",
}

# Reihenfolge = Priorität in der Tabelle
STATUS = {
    "acute": ("Akuter Rückstau", "#C0392B"),
    "building": ("Rückstau wächst", "#E67E22"),
    "watch": ("Beobachten", "#F1C40F"),
    "normal": ("Unauffällig", "#A9C7E8"),
    "falling": ("Rückstau sinkt", "#2E8B57"),
    "few": ("Geringe Datenbasis", "#A0A7B0"),
}


def cfg() -> dict:
    return settings().get("bottleneck", {})


def source_file(demo: bool) -> Path | None:
    path = DEMO_FILE if demo else REAL_FILE
    return path if path.exists() else None


@st.cache_data(show_spinner="Rückstau-Daten werden geladen …")
def _read(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_csv(path, sep=";", dtype={"Netzbetreiber MaStR-Nr": str})
    df = df.rename(columns=COLUMNS)[[c for c in COLUMNS.values() if c in df.rename(columns=COLUMNS)]]
    df["month"] = pd.PeriodIndex(df["month"].astype(str), freq="M").to_timestamp()
    df["stand"] = pd.to_datetime(df["stand"], errors="coerce")
    for c in ("new", "done", "open", "open60", "median_done"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def load(demo: bool) -> pd.DataFrame:
    path = source_file(demo)
    if path is None:
        return pd.DataFrame(columns=list(COLUMNS.values()))
    return _read(str(path), path.stat().st_mtime)


def _pct_rank(s: pd.Series) -> pd.Series:
    return s.rank(pct=True, method="average") * 100


def assess(df: pd.DataFrame) -> pd.DataFrame:
    """Bewertung je Netzbetreiber zum jüngsten Stand.

    - Rückstau = offene Prüfungen, deren Registrierung > 60 Tage zurückliegt (Stand: Datenstand).
    - Trend = Veränderung ggü. dem Monatsende vor N Monaten.
    - Tempo = Ø abgeschlossene Prüfungen je Monat in den letzten 3 vollständigen Monaten.
    - Abbauzeit = Rückstau / Tempo (Monate, wenn keine neuen Fälle hinzukämen).
    """
    if df.empty:
        return pd.DataFrame()
    c = cfg()
    n = int(c.get("trend_months", 3))
    stand = df["stand"].max()
    last = df["month"].max()
    # Der Monat des Datenstands ist meist unvollständig -> für Tempo/Zugänge nur vollständige Monate
    partial = pd.notna(stand) and stand < (last + pd.offsets.MonthEnd(0))
    full_end = last - pd.DateOffset(months=1) if partial else last
    recent = df[(df["month"] > full_end - pd.DateOffset(months=3)) & (df["month"] <= full_end)]
    year = df[(df["month"] > full_end - pd.DateOffset(months=12)) & (df["month"] <= full_end)]
    prev_year = recent.assign(month=recent["month"] - pd.DateOffset(months=12))[["operator", "month"]].merge(
        df, on=["operator", "month"], how="left")
    ref_month = full_end - pd.DateOffset(months=n)

    g = df.groupby("operator")
    out = pd.DataFrame({
        "state": g["state"].last(),
        "operator_id": g["operator_id"].last() if "operator_id" in df else None,
        "open60": df[df["month"] == last].set_index("operator")["open60"],
        "open": df[df["month"] == last].set_index("operator")["open"],
        "open60_ref": df[df["month"] == ref_month].set_index("operator")["open60"],
        "done_m": recent.groupby("operator")["done"].mean(),
        "new_m": recent.groupby("operator")["new"].mean(),
        "new_12m": year.groupby("operator")["new"].sum(),
        "median_recent": _weighted_median(recent),
        "median_prev_year": _weighted_median(prev_year),
    })
    out[["open60", "open", "open60_ref", "done_m", "new_m", "new_12m"]] = out[
        ["open60", "open", "open60_ref", "done_m", "new_m", "new_12m"]].fillna(0)
    base = out["open60_ref"].clip(lower=float(c.get("min_trend_base", 10)))
    out["trend_abs"] = out["open60"] - out["open60_ref"]
    out["trend_pct"] = out["trend_abs"] / base
    out["clear_months"] = np.where(out["done_m"] > 0, out["open60"] / out["done_m"].where(out["done_m"] > 0),
                                   np.where(out["open60"] > 0, np.inf, 0.0))
    out["inflow_ratio"] = out["new_m"] / out["done_m"].where(out["done_m"] > 0)
    out["open_share"] = out["open60"] / out["new_12m"].where(out["new_12m"] > 0)
    out["status"] = out.apply(_status, axis=1)
    ok = out["status"] != "few"
    clear_capped = out["clear_months"].replace(np.inf, np.nan)
    clear_capped = clear_capped.fillna(clear_capped.max() if clear_capped.notna().any() else 0)
    parts = pd.concat([_pct_rank(clear_capped[ok]), _pct_rank(out.loc[ok, "trend_pct"]),
                       _pct_rank(out.loc[ok, "open_share"].fillna(0))], axis=1)
    out["indicator"] = parts.mean(axis=1).round(1)
    out["status_label"] = out["status"].map(lambda s: STATUS[s][0])
    out["status_color"] = out["status"].map(lambda s: STATUS[s][1])
    out["priority"] = out["status"].map({k: i for i, k in enumerate(STATUS)})
    out = out.reset_index().rename(columns={"index": "operator"})
    out["stand"] = stand
    out["ref_month"] = ref_month
    return out.sort_values(["priority", "indicator"], ascending=[True, False]).reset_index(drop=True)


def _weighted_median(df: pd.DataFrame) -> pd.Series:
    """Mit der Zahl abgeschlossener Prüfungen gewichteter Mittelwert der Monatsmediane (Näherung)."""
    d = df.dropna(subset=["median_done"])
    d = d[d["done"] > 0]
    if d.empty:
        return pd.Series(dtype=float)
    w = d.assign(x=d["median_done"] * d["done"]).groupby("operator")[["x", "done"]].sum()
    return w["x"] / w["done"]


def _status(r: pd.Series) -> str:
    c = cfg()
    if r["new_12m"] < c.get("min_new_12m", 30):
        return "few"
    big = r["open60"] >= c.get("min_open", 20)
    if big and r["clear_months"] >= c.get("acute_months", 6):
        return "acute"
    if big and r["trend_pct"] >= c.get("building_trend", 0.25):
        return "building"
    if r["open60"] >= c.get("min_open", 20) / 2 and (
            r["clear_months"] >= c.get("watch_months", 3) or r["trend_pct"] >= c.get("watch_trend", 0.10)):
        return "watch"
    if r["trend_pct"] <= c.get("falling_trend", -0.25) and r["open60_ref"] >= c.get("min_open", 20):
        return "falling"
    return "normal"


def national(df: pd.DataFrame) -> pd.DataFrame:
    """Bundesweite Summen je Monat."""
    if df.empty:
        return df
    return df.groupby("month", as_index=False)[["new", "done", "open", "open60"]].sum()
