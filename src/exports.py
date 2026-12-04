"""CSV- und Excel-Exporte der aktuell gefilterten Daten."""
from __future__ import annotations

import io
from typing import Any

import pandas as pd
import streamlit as st

from src.utils import fmt_datetime, now, today_iso

# Deutsche Spaltenbezeichnungen für Tabellen und Exporte
COLUMN_LABELS = {
    "rank": "Rang",
    "operator": "Netzbetreiber",
    "state": "Bundesland",
    "requests_range": "Vorgänge im Zeitraum",
    "requests_current": "Vorgänge aktuell",
    "requests_previous": "Vorgänge Vorperiode",
    "requests_yoy": "Vorgänge Vorjahreszeitraum",
    "change_prev": "Veränderung Vorperiode",
    "change_yoy": "Veränderung Vorjahr",
    "capacity_range_mw": "Angefragte Leistung im Zeitraum (MW)",
    "capacity_current_mw": "Leistung MW (aktuell)",
    "share_range": "Marktanteil an erfassten Vorgängen",
    "avg_monthly_change": "Ø monatliche Veränderung",
    "processing_days": "Prüfdauer Median (Tage)",
    "q25_days": "Prüfdauer 25-%-Quartil (Tage)",
    "q75_days": "Prüfdauer 75-%-Quartil (Tage)",
    "unchecked_share": "Ungeprüft-Anteil",
    "source_rank": "Rang in der Quelle",
    "score_processing": "Score Prüfdauer",
    "open_current": "Offene Vorgänge (aktuell)",
    "pv_mw": "PV-Zubau (MW)",
    "wind_mw": "Wind-Zubau (MW)",
    "bess_mw": "BESS-Zubau (MW)",
    "pv_n": "PV-Einheiten (neu)",
    "wind_n": "Wind-Einheiten (neu)",
    "bess_n": "BESS-Einheiten (neu)",
    "gpi": "Grid Pressure Index",
    "gpi_category": "Aktivitätskategorie",
    "gpi_note": "Index-Berechnung",
    "score_requests": "Score Vorgangsvolumen",
    "score_growth": "Score Wachstum",
    "score_bess": "Score BESS",
    "score_renewables": "Score PV/Wind",
    "months_with_data": "Monate mit Daten",
    "completeness": "Datenvollständigkeit",
    "data_quality": "Datenqualität",
}


def labelled(df: pd.DataFrame, columns: list[str] | None = None) -> pd.DataFrame:
    cols = [c for c in (columns or df.columns) if c in df.columns]
    return df[cols].rename(columns=COLUMN_LABELS)


def make_filename(base: str, context: str = "", ext: str = "csv") -> str:
    parts = [base, today_iso()] + ([context] if context else [])
    return "_".join(parts) + f".{ext}"


def csv_bytes(df: pd.DataFrame) -> bytes:
    """CSV im deutschen Excel-Format (Semikolon, Dezimalkomma, UTF-8 mit BOM)."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.strftime("%Y-%m-%d")
    return out.to_csv(sep=";", decimal=",", index=False, float_format="%.4f").encode("utf-8-sig")


def excel_bytes(sheets: dict[str, pd.DataFrame], info: dict[str, Any] | None = None) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        meta = {"Erstellt": fmt_datetime(now()), "Anwendung": "Grid Connection Monitor Germany"}
        meta.update(info or {})
        pd.DataFrame(list(meta.items()), columns=["Angabe", "Wert"]).to_excel(writer, sheet_name="Info", index=False)
        for name, df in sheets.items():
            safe = "".join(ch for ch in name if ch not in "[]:*?/\\")[:31] or "Daten"
            frame = df.copy()
            for col in frame.columns:
                if pd.api.types.is_datetime64_any_dtype(frame[col]):
                    frame[col] = frame[col].dt.tz_localize(None) if getattr(frame[col].dt, "tz", None) else frame[col]
            frame.to_excel(writer, sheet_name=safe, index=False)
        for ws in writer.book.worksheets:
            for col_cells in ws.columns:
                width = max((len(str(c.value)) for c in col_cells[:200] if c.value is not None), default=8)
                ws.column_dimensions[col_cells[0].column_letter].width = min(max(10, width + 2), 60)
            ws.freeze_panes = "A2"
    return buffer.getvalue()


def download_buttons(df: pd.DataFrame | dict[str, pd.DataFrame], base: str, context: str, key: str,
                     info: dict[str, Any] | None = None, label: str = "Daten") -> None:
    """Zeigt CSV- und Excel-Download nebeneinander. Bei mehreren Tabellen: CSV der ersten Tabelle."""
    sheets = df if isinstance(df, dict) else {label: df}
    first = next(iter(sheets.values())) if sheets else pd.DataFrame()
    if first is None or first.empty:
        st.caption("Keine Daten zum Herunterladen.")
        return
    c1, c2 = st.columns(2)
    c1.download_button(
        f"⬇ {label} als CSV", data=csv_bytes(first), file_name=make_filename(base, context, "csv"),
        mime="text/csv", key=f"{key}_csv", width="stretch",
    )
    c2.download_button(
        f"⬇ {label} als Excel", data=excel_bytes(sheets, info), file_name=make_filename(base, context, "xlsx"),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"{key}_xlsx",
        width="stretch",
    )
