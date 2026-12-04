"""Allgemeine Hilfsfunktionen: Pfade, Konfiguration, Zahlenformate, Konstanten."""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
DATA_DIR = ROOT_DIR / "data"

TECH_PV = "Photovoltaik"
TECH_WIND = "Windenergie"
TECH_BESS = "Batteriespeicher"
TECH_OTHER = "Sonstige"
TECHNOLOGIES = [TECH_PV, TECH_WIND, TECH_BESS, TECH_OTHER]

TECH_COLORS = {
    TECH_PV: "#F2B134",
    TECH_WIND: "#4A90C2",
    TECH_BESS: "#0B2D5B",
    TECH_OTHER: "#A0A7B0",
}

# Markenfarben (seriös, Blau-Grau)
COLOR_DARK_BLUE = "#0B2D5B"
COLOR_BLUE = "#1F5FA8"
COLOR_LIGHT_BLUE = "#8DB8E8"
COLOR_GREY = "#6B7785"
COLOR_LIGHT_GREY = "#E6EAF0"
COLOR_RED = "#C0392B"
COLOR_ORANGE = "#E67E22"
COLOR_GREEN = "#2E8B57"

# Ungefähre geografische Mittelpunkte der Bundesländer (für Blasenkarte, keine Grenzen)
STATE_CENTROIDS = {
    "Baden-Württemberg": (48.54, 9.04),
    "Bayern": (48.95, 11.40),
    "Berlin": (52.52, 13.40),
    "Brandenburg": (52.41, 13.01),
    "Bremen": (53.08, 8.80),
    "Hamburg": (53.55, 10.00),
    "Hessen": (50.61, 9.03),
    "Mecklenburg-Vorpommern": (53.77, 12.57),
    "Niedersachsen": (52.76, 9.39),
    "Nordrhein-Westfalen": (51.48, 7.56),
    "Rheinland-Pfalz": (49.91, 7.45),
    "Saarland": (49.38, 6.95),
    "Sachsen": (51.03, 13.35),
    "Sachsen-Anhalt": (51.97, 11.69),
    "Schleswig-Holstein": (54.19, 9.82),
    "Thüringen": (50.90, 11.03),
}

MONTHS_DE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]


# ---------------------------------------------------------------------------
# Konfiguration
# ---------------------------------------------------------------------------
@lru_cache(maxsize=16)
def load_yaml(name: str) -> dict[str, Any]:
    """Lädt eine YAML-Datei aus dem config-Ordner."""
    path = CONFIG_DIR / name
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def settings() -> dict[str, Any]:
    return load_yaml("settings.yaml")


# ---------------------------------------------------------------------------
# Text-Normalisierung
# ---------------------------------------------------------------------------
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "ae", "Ö": "oe", "Ü": "ue"})


def fold_text(value: Any) -> str:
    """Kleinbuchstaben, Umlaute auflösen, Akzente entfernen, Leerzeichen bereinigen."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    text = str(value).translate(_UMLAUTS).lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip()


def normalize_key(value: Any) -> str:
    """Kompakter Schlüssel für Spaltennamen: nur Buchstaben und Ziffern."""
    return re.sub(r"[^a-z0-9]", "", fold_text(value))


# ---------------------------------------------------------------------------
# Zahlen- und Datumsformate (deutsch)
# ---------------------------------------------------------------------------
def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def fmt_number(value: Any, decimals: int = 0, missing: str = "–") -> str:
    """Formatiert Zahlen mit deutschem Tausendertrennzeichen und Dezimalkomma."""
    if _is_missing(value):
        return missing
    try:
        num = float(value)
    except (TypeError, ValueError):
        return missing
    if math.isinf(num):
        return missing
    text = f"{num:,.{decimals}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_int(value: Any, missing: str = "–") -> str:
    return fmt_number(value, 0, missing)


def fmt_mw(value: Any, decimals: int = 1, missing: str = "–") -> str:
    text = fmt_number(value, decimals, missing)
    return text if text == missing else f"{text} MW"


def fmt_pct(value: Any, decimals: int = 1, signed: bool = True, missing: str = "–") -> str:
    """Formatiert einen Anteil (0.184 = 18,4 %)."""
    if _is_missing(value):
        return missing
    try:
        num = float(value) * 100
    except (TypeError, ValueError):
        return missing
    if math.isinf(num):
        return missing
    sign = "+" if signed and num > 0 else ""
    return f"{sign}{fmt_number(num, decimals)} %"


def fmt_month(value: Any) -> str:
    if _is_missing(value):
        return "–"
    ts = pd.Timestamp(value)
    return f"{MONTHS_DE[ts.month - 1]} {ts.year}"


def fmt_date(value: Any) -> str:
    if _is_missing(value):
        return "–"
    return pd.Timestamp(value).strftime("%d.%m.%Y")


def fmt_datetime(value: Any) -> str:
    if _is_missing(value):
        return "–"
    return pd.Timestamp(value).strftime("%d.%m.%Y, %H:%M Uhr")


def safe_div(numerator: Any, denominator: Any) -> float:
    """Division ohne Fehler: gibt NaN zurück, wenn der Nenner 0 oder fehlend ist."""
    try:
        num = float(numerator)
        den = float(denominator)
    except (TypeError, ValueError):
        return float("nan")
    if math.isnan(num) or math.isnan(den) or den == 0:
        return float("nan")
    return num / den


def pct_change(current: Any, previous: Any) -> float:
    return safe_div(float(current) - float(previous), previous) if not (_is_missing(current) or _is_missing(previous)) else float("nan")


def today_iso() -> str:
    return date.today().isoformat()


def now() -> datetime:
    return datetime.now()


def slugify(text: str) -> str:
    folded = fold_text(text)
    return re.sub(r"[^a-z0-9]+", "-", folded).strip("-") or "alle"
