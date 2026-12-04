"""Spaltenerkennung, Typumwandlung und Bereinigung der Rohdaten.

Rohdaten werden nie verändert: alle Funktionen arbeiten auf Kopien und geben
bereinigte DataFrames plus eine Prüfliste (Issues) zurück.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from src.utils import (
    TECH_BESS,
    TECH_OTHER,
    TECH_PV,
    TECH_WIND,
    fold_text,
    load_yaml,
    normalize_key,
)


# ---------------------------------------------------------------------------
# Spaltenzuordnung
# ---------------------------------------------------------------------------
def mapping_config(dataset: str) -> dict[str, Any]:
    return load_yaml("column_mapping.yaml").get(dataset, {})


def field_labels(dataset: str) -> dict[str, str]:
    return mapping_config(dataset).get("labels", {})


def detect_mapping(columns: list[str], dataset: str) -> dict[str, str]:
    """Erkennt bekannte Spalten automatisch.

    1. exakter Vergleich der normalisierten Bezeichnungen
    2. danach Teilstring-Vergleich für noch offene Felder (längster Alias zuerst)
    Jede Quellspalte wird höchstens einem Feld zugeordnet.
    """
    fields: dict[str, list[str]] = mapping_config(dataset).get("fields", {})
    col_keys = {col: normalize_key(col) for col in columns}
    mapping: dict[str, str] = {}
    used: set[str] = set()

    for fld, aliases in fields.items():
        alias_keys = [normalize_key(a) for a in aliases]
        for col, key in col_keys.items():
            if col not in used and key in alias_keys:
                mapping[fld] = col
                used.add(col)
                break

    for fld, aliases in fields.items():
        if fld in mapping:
            continue
        alias_keys = sorted({normalize_key(a) for a in aliases if len(normalize_key(a)) >= 4}, key=len, reverse=True)
        for alias_key in alias_keys:
            hit = next((c for c, k in col_keys.items() if c not in used and alias_key in k), None)
            if hit:
                mapping[fld] = hit
                used.add(hit)
                break
    return mapping


def missing_required(mapping: dict[str, str], dataset: str) -> list[str]:
    """Liefert fehlende Pflichtfelder (mit Sonderlogik für Leistung/Datum bei MaStR)."""
    required = mapping_config(dataset).get("required", [])
    missing = []
    for fld in required:
        if fld == "power_any":
            if not any(k in mapping for k in ("gross_kw", "net_kw", "gross_mw", "net_mw")):
                missing.append("Leistung (Brutto- oder Nettonennleistung)")
        elif fld == "date_any":
            if not any(k in mapping for k in ("commissioning_date", "registration_date")):
                missing.append("Datum (Inbetriebnahme oder Registrierung)")
        elif fld not in mapping:
            missing.append(field_labels(dataset).get(fld, fld))
    return missing


# ---------------------------------------------------------------------------
# Robuste Typumwandlung
# ---------------------------------------------------------------------------
_NUM_CLEAN_RE = re.compile(r"[^0-9,.\-+eE]")


_THOUSANDS_DOT = r"-?[1-9]\d{0,2}(\.\d{3})+"
_THOUSANDS_COMMA = r"-?[1-9]\d{0,2}(,\d{3})+"


def parse_numeric(series: pd.Series) -> pd.Series:
    """Wandelt Zahlen in deutschem oder englischem Format um.

    Die Entscheidung erfolgt je Spalte, damit z. B. "1.500" in einer deutsch formatierten
    Spalte als 1500 und in einer englisch formatierten Spalte als 1,5 gelesen wird:
    "1.234,5" -> 1234.5 | "1,5" -> 1.5 | "1234.5" -> 1234.5 | "1.234.567" -> 1234567
    Uneindeutige Spalten (nur Werte wie "1.500") werden als deutsche Tausenderpunkte gelesen.
    Ungültige Werte werden zu NaN.
    """
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce").astype(float)
    text = series.astype("string").str.strip().str.replace(_NUM_CLEAN_RE, "", regex=True)
    has_comma = text.str.contains(",", regex=False, na=False)
    has_dot = text.str.contains(".", regex=False, na=False)
    both = has_comma & has_dot
    german_order = both & (text.str.rfind(",") > text.str.rfind("."))
    dot_thousands = text.str.fullmatch(_THOUSANDS_DOT, na=False)
    comma_thousands = text.str.fullmatch(_THOUSANDS_COMMA, na=False)

    german_signal = german_order.any() or (has_comma & ~has_dot & ~comma_thousands).any()
    english_signal = (both & ~german_order).any() or (has_dot & ~has_comma & ~dot_thousands).any()

    def _german(t: pd.Series) -> pd.Series:
        return t.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)

    def _english(t: pd.Series) -> pd.Series:
        return t.str.replace(",", "", regex=False)

    if german_signal and not english_signal:
        out = _german(text)
    elif english_signal and not german_signal:
        out = _english(text)
    else:
        # gemischt oder uneindeutig: Entscheidung je Wert
        out = text.copy()
        out = out.mask(german_order, _german(text))
        out = out.mask(both & ~german_order, _english(text))
        only_comma = has_comma & ~has_dot
        out = out.mask(only_comma & comma_thousands & ~german_signal, _english(text))
        out = out.mask(only_comma & ~(comma_thousands & ~german_signal), text.str.replace(",", ".", regex=False))
        out = out.mask(~has_comma & dot_thousands, text.str.replace(".", "", regex=False))
    return pd.to_numeric(out, errors="coerce").astype(float)


_QUARTER_RE = re.compile(r"^(?:q([1-4])\s*[/\-. ]?\s*(\d{4})|(\d{4})\s*[/\-. ]?\s*q([1-4]))$", re.IGNORECASE)
_DATE_FORMATS = [
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%Y-%m",
    "%m/%Y",
    "%m.%Y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%Y-%m-%d %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%d.%m.%y",
    "%Y",
]


def parse_dates(series: pd.Series) -> pd.Series:
    """Verarbeitet unterschiedliche Datumsformate robust (inkl. Quartale wie "Q1 2025")."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce").dt.tz_localize(None) if getattr(series.dt, "tz", None) else pd.to_datetime(series, errors="coerce")
    text = series.astype("string").str.strip()
    text = text.mask(text.isin(["", "nan", "NaT", "None", "-", "–"]))
    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    for fmt in _DATE_FORMATS:
        todo = result.isna() & text.notna()
        if not todo.any():
            break
        parsed = pd.to_datetime(text[todo], format=fmt, errors="coerce")
        result.loc[todo] = parsed
    todo = result.isna() & text.notna()
    if todo.any():
        def _quarter(val: Any) -> Any:
            m = _QUARTER_RE.match(str(val).strip())
            if not m:
                return pd.NaT
            q = int(m.group(1) or m.group(4))
            y = int(m.group(2) or m.group(3))
            return pd.Timestamp(year=y, month=3 * (q - 1) + 1, day=1)

        result.loc[todo] = text[todo].map(_quarter).astype("datetime64[ns]")
    todo = result.isna() & text.notna()
    if todo.any():
        # Excel-Seriennummern
        nums = pd.to_numeric(text[todo], errors="coerce")
        serial = nums.between(20000, 80000)
        if serial.any():
            result.loc[serial[serial].index] = pd.to_datetime("1899-12-30") + pd.to_timedelta(nums[serial], unit="D")
    todo = result.isna() & text.notna()
    if todo.any():
        result.loc[todo] = pd.to_datetime(text[todo], errors="coerce", dayfirst=True, format="mixed")
    # Unplausible Jahre verwerfen
    result = result.where(result.dt.year.between(1950, 2100))
    return result


# ---------------------------------------------------------------------------
# Technologie-Zuordnung
# ---------------------------------------------------------------------------
def _keyword_lookup(value: Any, mapping: dict[str, list[str]]) -> str | None:
    text = fold_text(value)
    if not text:
        return None
    for target, keywords in mapping.items():
        if text in [fold_text(k) for k in keywords]:
            return target
    for target, keywords in mapping.items():
        for kw in keywords:
            kw_f = fold_text(kw)
            if len(kw_f) >= 4 and kw_f in text:
                return target
    return None


def map_technology(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Gibt (Technologie, bekannt?) zurück. Unbekannte Werte -> 'Sonstige'."""
    cfg = load_yaml("technology_mapping.yaml").get("technologies", {})
    uniques = series.dropna().astype(str).unique()
    lookup = {u: _keyword_lookup(u, cfg) for u in uniques}
    mapped = series.astype("object").map(lambda v: lookup.get(str(v)) if pd.notna(v) else None)
    known = mapped.notna()
    return mapped.fillna(TECH_OTHER), known


# ---------------------------------------------------------------------------
# Qualitätsbericht
# ---------------------------------------------------------------------------
@dataclass
class CleaningReport:
    dataset: str
    rows_in: int = 0
    rows_out: int = 0
    rows_dropped: int = 0
    duplicates: int = 0
    duplicate_ids: int = 0
    missing_operator: int = 0
    missing_date: int = 0
    invalid_numbers: int = 0
    negative_values: int = 0
    unknown_technology: int = 0
    requests_assumed: bool = False
    notes: list[str] = field(default_factory=list)
    issues: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=["zeile", "feld", "problem", "wert", "behandlung"]))

    def as_table(self) -> pd.DataFrame:
        rows = [
            ("Eingelesene Zeilen", self.rows_in),
            ("Verwendete Zeilen", self.rows_out),
            ("Verworfene Zeilen", self.rows_dropped),
            ("Doppelte Datensätze (entfernt)", self.duplicates),
            ("Doppelte IDs (entfernt)", self.duplicate_ids),
            ("Fehlender Netzbetreiber", self.missing_operator),
            ("Fehlende/ungültige Datumswerte", self.missing_date),
            ("Ungültige Zahlenwerte", self.invalid_numbers),
            ("Negative Werte (als fehlend behandelt)", self.negative_values),
            ("Unbekannte Technologie (-> Sonstige)", self.unknown_technology),
        ]
        return pd.DataFrame(rows, columns=["Prüfpunkt", "Anzahl"])


def _issue_frame(mask: pd.Series, df: pd.DataFrame, column: str | None, problem: str, action: str) -> pd.DataFrame:
    idx = mask[mask].index
    if len(idx) == 0:
        return pd.DataFrame(columns=["zeile", "feld", "problem", "wert", "behandlung"])
    values = df.loc[idx, column].astype(str) if column and column in df.columns else ""
    return pd.DataFrame(
        {
            "zeile": (idx + 2) if pd.api.types.is_integer_dtype(idx) else idx,  # +2: Kopfzeile + 1-basiert
            "feld": column or "",
            "problem": problem,
            "wert": values,
            "behandlung": action,
        }
    )


def _select(raw: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    data = {fld: raw[col] for fld, col in mapping.items() if col in raw.columns}
    return pd.DataFrame(data, index=raw.index)


def _clean_text(series: pd.Series) -> pd.Series:
    text = series.astype("string").str.normalize("NFKC").str.strip().str.replace(r"\s+", " ", regex=True)
    return text.mask(text.isin(["", "nan", "None", "-", "–", "k.A.", "n/a"]))


# ---------------------------------------------------------------------------
# Netzanschlussdaten (GFK)
# ---------------------------------------------------------------------------
GFK_COLUMNS = [
    "operator_raw", "operator_id", "month", "date", "requests", "open_requests", "closed_requests",
    "processing_days", "q25_days", "q75_days", "unchecked_share", "source_rank", "capacity_mw", "technology",
    "technology_raw", "state", "region", "voltage_level", "status", "source", "published_at",
]


def clean_gfk(raw: pd.DataFrame, mapping: dict[str, str], count_rows_as_requests: bool = True) -> tuple[pd.DataFrame, CleaningReport]:
    report = CleaningReport(dataset="gfk", rows_in=len(raw))
    issues = []
    df = _select(raw.reset_index(drop=True), mapping)

    out = pd.DataFrame(index=df.index)
    out["operator_raw"] = _clean_text(df["operator"]) if "operator" in df else pd.NA
    out["operator_id"] = _clean_text(df["operator_id"]) if "operator_id" in df else pd.NA
    out["date"] = parse_dates(df["date"]) if "date" in df else pd.NaT

    for fld in ["requests", "open_requests", "closed_requests", "processing_days", "q25_days", "q75_days",
                "unchecked_share", "source_rank"]:
        if fld in df:
            values = parse_numeric(df[fld])
            invalid = values.isna() & _clean_text(df[fld]).notna()
            negative = values < 0
            report.invalid_numbers += int(invalid.sum())
            report.negative_values += int(negative.sum())
            issues.append(_issue_frame(invalid, df, fld, "ungültige Zahl", "als fehlend behandelt"))
            issues.append(_issue_frame(negative, df, fld, "negativer Wert", "als fehlend behandelt"))
            out[fld] = values.mask(negative)
        else:
            out[fld] = np.nan

    # Anteil in Prozent (9,8) oder als Bruch (0,098) -> immer Bruch
    if out["unchecked_share"].notna().any() and out["unchecked_share"].max() > 1:
        out["unchecked_share"] = out["unchecked_share"] / 100

    if "requests" not in df and count_rows_as_requests:
        out["requests"] = 1.0
        report.requests_assumed = True
        report.notes.append("Keine Spalte für die Anzahl der Vorgänge erkannt: Jede Zeile wird als ein Vorgang gezählt.")

    if "capacity_mw" in df:
        cap = parse_numeric(df["capacity_mw"])
        cap_src = "capacity_mw"
    elif "capacity_kw" in df:
        cap = parse_numeric(df["capacity_kw"]) / 1000.0
        cap_src = "capacity_kw"
        report.notes.append("Leistung in kW erkannt und in MW umgerechnet (1 MW = 1.000 kW).")
    else:
        cap, cap_src = pd.Series(np.nan, index=df.index), None
    if cap_src:
        invalid = cap.isna() & _clean_text(df[cap_src]).notna()
        negative = cap < 0
        report.invalid_numbers += int(invalid.sum())
        report.negative_values += int(negative.sum())
        issues.append(_issue_frame(invalid, df, cap_src, "ungültige Leistung", "als fehlend behandelt"))
        issues.append(_issue_frame(negative, df, cap_src, "negative Leistung", "als fehlend behandelt"))
        cap = cap.mask(negative)
    out["capacity_mw"] = cap

    if "technology" in df:
        out["technology_raw"] = _clean_text(df["technology"])
        tech, known = map_technology(out["technology_raw"])
        unknown = ~known & out["technology_raw"].notna()
        report.unknown_technology = int(unknown.sum())
        issues.append(_issue_frame(unknown, df, "technology", "unbekannte Technologie", "als 'Sonstige' geführt"))
        out["technology"] = tech
    else:
        out["technology_raw"] = pd.NA
        out["technology"] = TECH_OTHER
        report.notes.append("Keine Technologiespalte erkannt: alle Vorgänge werden als 'Sonstige' geführt.")

    for fld in ["state", "region", "voltage_level", "status", "source"]:
        out[fld] = _clean_text(df[fld]) if fld in df else pd.NA
    out["published_at"] = parse_dates(df["published_at"]) if "published_at" in df else pd.NaT

    # Pflichtwerte prüfen
    miss_op = out["operator_raw"].isna()
    miss_date = out["date"].isna()
    report.missing_operator = int(miss_op.sum())
    report.missing_date = int(miss_date.sum())
    issues.append(_issue_frame(miss_op, df, "operator" if "operator" in df else None, "Netzbetreiber fehlt", "Zeile verworfen"))
    issues.append(_issue_frame(miss_date & ~miss_op, df, "date" if "date" in df else None, "Datum fehlt/ungültig", "Zeile verworfen"))
    keep = ~(miss_op | miss_date)
    out = out[keep].copy()

    # Duplikate (identische Zeilen nach Bereinigung)
    dup = out.duplicated(keep="first")
    report.duplicates = int(dup.sum())
    issues.append(_issue_frame(dup, df.loc[out.index], "operator" if "operator" in df else None, "doppelter Datensatz", "Duplikat entfernt"))
    out = out[~dup]

    out["month"] = out["date"].dt.to_period("M").dt.to_timestamp()
    report.rows_out = len(out)
    report.rows_dropped = report.rows_in - report.rows_out
    report.issues = pd.concat([i for i in issues if not i.empty], ignore_index=True) if any(not i.empty for i in issues) else report.issues
    return out[GFK_COLUMNS].reset_index(drop=True), report


# ---------------------------------------------------------------------------
# Marktstammdatenregister
# ---------------------------------------------------------------------------
MASTR_COLUMNS = [
    "unit_id", "technology", "subtype", "energy_carrier_raw", "capacity_mw", "power_source",
    "commissioning_date", "registration_date", "operating_status", "is_planned", "state", "district",
    "municipality", "postcode", "operator_raw", "operator_id", "bess_assumed", "n_units", "size_class_given",
]


def _subtype(values: pd.Series, mapping: dict[str, list[str]]) -> pd.Series:
    uniques = values.dropna().astype(str).unique()
    lookup = {u: _keyword_lookup(u, mapping) for u in uniques}
    return values.astype("object").map(lambda v: lookup.get(str(v)) if pd.notna(v) else None)


def clean_mastr(raw: pd.DataFrame, mapping: dict[str, str]) -> tuple[pd.DataFrame, CleaningReport]:
    report = CleaningReport(dataset="mastr", rows_in=len(raw))
    issues = []
    tcfg = load_yaml("technology_mapping.yaml")
    df = _select(raw.reset_index(drop=True), mapping)
    out = pd.DataFrame(index=df.index)

    out["unit_id"] = _clean_text(df["unit_id"]) if "unit_id" in df else pd.NA
    out["energy_carrier_raw"] = _clean_text(df["energy_carrier"]) if "energy_carrier" in df else pd.NA
    tech, known = map_technology(out["energy_carrier_raw"])

    # Speicher: Batterie vs. andere Speichertechnologien
    storage_tech = _clean_text(df["storage_tech"]) if "storage_tech" in df else pd.Series(pd.NA, index=df.index, dtype="string")
    folded = storage_tech.fillna("").map(fold_text)
    non_battery = folded.map(lambda t: any(k in t for k in tcfg.get("non_battery_storage_keywords", [])))
    is_storage = tech == TECH_BESS
    tech = tech.mask(is_storage & non_battery, TECH_OTHER)
    out["bess_assumed"] = is_storage & ~non_battery & (folded == "")
    unknown = ~known & out["energy_carrier_raw"].notna()
    report.unknown_technology = int(unknown.sum())
    issues.append(_issue_frame(unknown, df, "energy_carrier", "unbekannter Energieträger", "als 'Sonstige' geführt"))
    out["technology"] = tech

    # Untertypen
    sub = pd.Series(None, index=df.index, dtype="object")
    if "pv_type" in df:
        pv_sub = _subtype(_clean_text(df["pv_type"]), tcfg.get("pv_subtypes", {}))
        sub = sub.mask(tech.eq(TECH_PV), pv_sub)
    if "wind_location" in df:
        wind_sub = _subtype(_clean_text(df["wind_location"]), tcfg.get("wind_subtypes", {}))
        sub = sub.mask(tech.eq(TECH_WIND), wind_sub)
    if "subtype" in df:  # verdichtete Daten bringen den Untertyp bereits mit
        given = _clean_text(df["subtype"])
        sub = sub.fillna(given.where(tech.eq(TECH_BESS).eq(False)))
        if "pv_type" not in df:
            sub = sub.mask(tech.eq(TECH_PV), _subtype(given, tcfg.get("pv_subtypes", {})))
        if "wind_location" not in df:
            sub = sub.mask(tech.eq(TECH_WIND), _subtype(given, tcfg.get("wind_subtypes", {})))
    out["subtype"] = sub

    # Verdichtete Daten: Anzahl Einheiten je Zeile und vorgegebene Größenklasse
    if "unit_count" in df:
        out["n_units"] = parse_numeric(df["unit_count"]).fillna(1.0)
        out["bess_assumed"] = False
        report.notes.append("Verdichtete Registerdaten erkannt: Zeilen enthalten Anzahl Einheiten und Leistungssummen.")
    else:
        out["n_units"] = 1.0
    out["size_class_given"] = _clean_text(df["size_class"]) if "size_class" in df else pd.NA

    # Leistung: je Technologie konfigurierte Spalte, Einheit kW -> MW
    def _power(kind: str) -> pd.Series:
        if f"{kind}_kw" in df:
            return parse_numeric(df[f"{kind}_kw"]) / 1000.0
        if f"{kind}_mw" in df:
            return parse_numeric(df[f"{kind}_mw"])
        return pd.Series(np.nan, index=df.index)

    gross, net = _power("gross"), _power("net")
    pref = tech.map(tcfg.get("power_column", {})).fillna("net")
    cap = np.where(pref == "gross", gross.fillna(net), net.fillna(gross))
    cap = pd.Series(cap, index=df.index, dtype=float)
    out["power_source"] = np.where(
        pref == "gross",
        np.where(gross.notna(), "Bruttoleistung", "Nettonennleistung (Fallback)"),
        np.where(net.notna(), "Nettonennleistung", "Bruttoleistung (Fallback)"),
    )
    negative = cap < 0
    missing_cap = cap.isna()
    report.negative_values = int(negative.sum())
    report.invalid_numbers = int(missing_cap.sum())
    if "unit_count" in df:
        out["power_source"] = "Leistungssumme laut Aufbereitung (PV/Wind brutto, Speicher netto)"
    pcol = next((c for c in ("net_kw", "gross_kw", "net_mw", "gross_mw") if c in df), None)
    issues.append(_issue_frame(negative, df, pcol, "negative Leistung", "Zeile verworfen"))
    issues.append(_issue_frame(missing_cap, df, pcol, "Leistung fehlt/ungültig", "Zeile verworfen"))
    out["capacity_mw"] = cap

    out["commissioning_date"] = parse_dates(df["commissioning_date"]) if "commissioning_date" in df else pd.NaT
    out["registration_date"] = parse_dates(df["registration_date"]) if "registration_date" in df else pd.NaT
    status = _clean_text(df["operating_status"]) if "operating_status" in df else pd.Series(pd.NA, index=df.index, dtype="string")
    out["operating_status"] = status
    planned_kw = tcfg.get("planned_status_keywords", [])
    out["is_planned"] = status.fillna("").map(fold_text).map(lambda t: any(k in t for k in planned_kw)).astype(bool)

    for fld in ["state", "district", "municipality", "postcode"]:
        out[fld] = _clean_text(df[fld]) if fld in df else pd.NA
    out["operator_raw"] = _clean_text(df["operator"]) if "operator" in df else pd.NA
    out["operator_id"] = _clean_text(df["operator_id"]) if "operator_id" in df else pd.NA

    no_date = out["commissioning_date"].isna() & out["registration_date"].isna()
    report.missing_date = int(no_date.sum())
    report.missing_operator = int(out["operator_raw"].isna().sum())
    issues.append(_issue_frame(no_date, df, "commissioning_date" if "commissioning_date" in df else None, "kein Datum", "Zeile verworfen"))
    issues.append(_issue_frame(out["operator_raw"].isna(), df, "operator" if "operator" in df else None, "Netzbetreiber fehlt", "bleibt ohne Netzbetreiberzuordnung"))

    keep = ~(negative | missing_cap | no_date)
    out = out[keep].copy()

    if out["unit_id"].notna().any() and "unit_count" not in df:
        dup_id = out["unit_id"].notna() & out.duplicated(subset=["unit_id"], keep="first")
        report.duplicate_ids = int(dup_id.sum())
        issues.append(_issue_frame(dup_id, df.loc[out.index], "unit_id", "doppelte MaStR-Nummer", "Duplikat entfernt"))
        out = out[~dup_id]
    if "unit_count" not in df:  # bei verdichteten Daten sind gleiche Zeilen keine Duplikate
        dup = out.duplicated(keep="first")
        report.duplicates = int(dup.sum())
        out = out[~dup]

    if out["bess_assumed"].any():
        report.notes.append(
            f"{int(out['bess_assumed'].sum()):,} Speichereinheiten ohne Angabe der Speichertechnologie wurden als Batteriespeicher gezählt (Annahme).".replace(",", ".")
        )
    report.rows_out = len(out)
    report.rows_dropped = report.rows_in - report.rows_out
    valid_issues = [i for i in issues if not i.empty]
    if valid_issues:
        report.issues = pd.concat(valid_issues, ignore_index=True)
    out = out[MASTR_COLUMNS].reset_index(drop=True)
    if len(out) > 50_000:  # große (verdichtete) Registerdaten: Speicher sparen
        for col in ("technology", "subtype", "size_class_given", "power_source", "operating_status", "state", "district",
                    "energy_carrier_raw"):
            if col in out and out[col].dtype != bool:
                out[col] = out[col].astype("category")
    return out, report


# ---------------------------------------------------------------------------
# Klassen
# ---------------------------------------------------------------------------
def classify(values: pd.Series, classes: list[list[Any]], unknown: str = "unbekannt") -> pd.Series:
    """Ordnet Werte konfigurierbaren Klassen [untergrenze, obergrenze|None, label] zu."""
    result = pd.Series(unknown, index=values.index, dtype="object")
    for lower, upper, label in classes:
        mask = values >= lower
        if upper is not None:
            mask &= values < upper
        result = result.mask(mask, label)
    return result
