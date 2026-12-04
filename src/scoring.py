"""Grid Pressure Index (GPI) - neutraler, modellierter Aktivitätsindikator (0-100).

Der Index ist ein analytischer Indikator und KEIN Nachweis einer physikalischen
Netzüberlastung oder eines Bearbeitungsstaus.

GPI = Σ (Gewicht_i × Perzentilrang_i × 100) / Σ Gewicht_i  (nur über verfügbare Komponenten)
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.utils import settings

COMPONENTS = {
    "requests": ("requests_current", "Vorgangsvolumen (aktueller Zeitraum)"),
    "growth": ("request_growth", "Wachstum der Vorgänge ggü. Vorperiode"),
    "bess": ("bess_mw_gpi", "BESS-Zubau (MW) im zugeordneten Gebiet"),
    "renewables": ("pv_wind_mw_gpi", "Wind- und PV-Großanlagen-Zubau (ab 1 MW) im zugeordneten Gebiet"),
    "processing": ("processing_days", "Prüf-/Bearbeitungsdauer (Median, Tage)"),
}


def gpi_config() -> dict[str, Any]:
    cfg = settings().get("grid_pressure_index", {})
    weights = cfg.get("weights", {"requests": 0.45, "growth": 0.25, "bess": 0.20, "renewables": 0.10, "processing": 0.25})
    return {
        "weights": weights,
        "min_components": int(cfg.get("min_components", 2)),
        "min_operators": int(cfg.get("min_operators", 5)),
        "categories": cfg.get("categories", []),
        "insufficient_label": cfg.get("insufficient_label", "unzureichende Datengrundlage"),
        "insufficient_color": cfg.get("insufficient_color", "#A0A7B0"),
    }


def percentile_rank(values: pd.Series) -> pd.Series:
    """Perzentilrang (0-1] über alle vorhandenen Werte; fehlende Werte bleiben NaN.

    Robust gegenüber Extremwerten: nur die Rangfolge zählt, nicht der Abstand.
    """
    return values.rank(pct=True, method="average")


def compute_gpi(table: pd.DataFrame, cfg: dict[str, Any] | None = None) -> pd.DataFrame:
    """Ergänzt Komponenten-Scores, GPI, Kategorie und Vollständigkeitskennzeichen.

    Erwartete Spalten (fehlende Spalten werden als nicht verfügbar behandelt):
    requests_current, request_growth, bess_mw_gpi, pv_wind_mw_gpi
    """
    cfg = cfg or gpi_config()
    weights = cfg["weights"]
    out = table.copy()
    score_cols = []
    for key, (col, _) in COMPONENTS.items():
        score_col = f"score_{key}"
        score_cols.append(score_col)
        if col not in out.columns or weights.get(key, 0) <= 0:
            out[score_col] = np.nan
            continue
        values = pd.to_numeric(out[col], errors="coerce")
        if values.notna().sum() < cfg["min_operators"]:
            out[score_col] = np.nan  # zu wenige vergleichbare Netzbetreiber
        else:
            out[score_col] = percentile_rank(values) * 100

    w = pd.Series({f"score_{k}": float(weights.get(k, 0)) for k in COMPONENTS})
    available = out[score_cols].notna()
    weight_sum = available.mul(w, axis=1).sum(axis=1)
    weighted = out[score_cols].fillna(0).mul(w, axis=1).sum(axis=1)
    n_comp = available.sum(axis=1)
    gpi = (weighted / weight_sum.replace(0, np.nan)).where(n_comp >= cfg["min_components"])
    out["gpi"] = gpi.round(1)
    out["gpi_components"] = n_comp.astype(int)
    out["gpi_complete"] = n_comp == int((w > 0).sum())
    out["gpi_note"] = np.select(
        [out["gpi"].isna(), ~out["gpi_complete"]],
        [f"nicht berechnet (weniger als {cfg['min_components']} Komponenten)", "unvollständig (Gewichte neu skaliert)"],
        default="vollständig",
    )
    cats = out["gpi"].map(lambda v: categorize(v, cfg))
    out["gpi_category"] = cats.map(lambda c: c[0])
    out["gpi_color"] = cats.map(lambda c: c[1])
    return out


def categorize(value: Any, cfg: dict[str, Any] | None = None) -> tuple[str, str]:
    cfg = cfg or gpi_config()
    if value is None or pd.isna(value):
        return cfg["insufficient_label"], cfg["insufficient_color"]
    for lower, label, color in sorted(cfg["categories"], key=lambda c: c[0], reverse=True):
        if value >= lower:
            return label, color
    return cfg["insufficient_label"], cfg["insufficient_color"]


def formula_text(cfg: dict[str, Any] | None = None) -> str:
    cfg = cfg or gpi_config()
    w = cfg["weights"]
    return (
        "Grid Pressure Index = "
        f"{w.get('requests', 0):.2f} × Vorgangsvolumen-Score + "
        f"{w.get('growth', 0):.2f} × Wachstums-Score + "
        f"{w.get('bess', 0):.2f} × BESS-Score + "
        f"{w.get('renewables', 0):.2f} × PV/Wind-Score + "
        f"{w.get('processing', 0):.2f} × Prüfdauer-Score"
    ).replace(".", ",") + "  (geteilt durch die Summe der Gewichte verfügbarer Komponenten)"
