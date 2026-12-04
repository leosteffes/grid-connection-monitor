"""Ruft das Netzbetreiber-Ranking des GFK-Netzanschluss-Monitors ab und speichert einen neuen Datenstand.

Quelle: https://www.gfk-solar.de/netzanschluss-monitor/  (Nutzung freigegeben; Quellenangabe:
„GFK Solar, Auswertung des Marktstammdatenregisters“ mit Link auf die Seite).

Die Seite hat keine API: Die Tabelle wird im Browser (Playwright/Chromium) vollständig aufgeklappt und ausgelesen.
Ergebnis: data/gfk/gfk_netzanschluss_monitor_<Stand>.csv  – nur wenn der Stand neu ist und die Prüfsummen stimmen
(Anzahl Netzbetreiber und Summe der Anlagen müssen mit den Kennzahlen auf der Seite übereinstimmen).

Aufruf:
    pip install playwright && python -m playwright install chromium
    python scripts/scrape_gfk.py
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

URL = "https://www.gfk-solar.de/netzanschluss-monitor/"
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "gfk"
SOURCE = f"GFK Solar, Auswertung des Marktstammdatenregisters ({URL})"


def _int(text: str) -> int:
    return int(re.sub(r"[^\d]", "", text))


def clean_name(name: str) -> str:
    name = name.replace("＆", "&").replace("\n", " ")
    name = re.sub(r"Region Berlin/Brandenburg\s*$", "", name)  # Hervorhebungs-Etikett der Seite
    name = re.sub(r"(?<=\w)-\s+(?=[A-ZÄÖÜ])", "-", name)      # "Miltenberg- Bürgstadt" -> "Miltenberg-Bürgstadt"
    return re.sub(r"\s+", " ", name).strip()


def parse_row(cells: list[str]) -> dict:
    """Zellen: Rang | Netzbetreiber | Bundesland | Median ("12 T.") | Spanne ("4–40 T.") | Ungeprüft ("7,8 %") | Anlagen."""
    if len(cells) < 7:
        raise ValueError(f"Unerwartete Zeile: {cells}")
    rank, name, state, median, span, unchecked, plants = [c.strip() for c in cells[:7]]
    q = re.findall(r"\d+", span)
    if len(q) < 2:
        raise ValueError(f"Spanne nicht lesbar: {span}")
    return {
        "Rang": _int(rank),
        "Netzbetreiber": clean_name(name),
        "Bundesland": state,
        "Prüfdauer Median (Tage)": _int(median),
        "Prüfdauer Q25 (Tage)": int(q[0]),
        "Prüfdauer Q75 (Tage)": int(q[1]),
        "Ungeprüft-Anteil (%)": float(unchecked.replace("%", "").replace(",", ".").strip()),
        "Geprüfte Anlagen": _int(plants),
    }


def parse_header_figures(text: str) -> dict:
    """Kennzahlen der Seite für die Prüfsumme: Stand, Anzahl Netzbetreiber, Summe Anlagen."""
    out = {}
    m = re.search(r"Stand\s+(\d{2}\.\d{2}\.\d{4})", text)
    if m:
        out["stand"] = datetime.strptime(m.group(1), "%d.%m.%Y").date()
    m = re.search(r"(\d+)\s+Netzbetreiber\s+mit mindestens", text) or re.search(r"Im Ranking\s+(\d+)\s+Netzbetreiber", text)
    if m:
        out["n_operators"] = int(m.group(1))
    m = re.search(r"Datenbasis\s+([\d.]+)", text)
    if m:
        out["n_plants"] = _int(m.group(1))
    return out


def validate(df: pd.DataFrame, figures: dict) -> list[str]:
    problems = []
    if df.empty:
        return ["keine Zeilen gelesen"]
    if "n_operators" in figures and len(df) != figures["n_operators"]:
        problems.append(f"{len(df)} Zeilen gelesen, Seite nennt {figures['n_operators']} Netzbetreiber")
    if "n_plants" in figures and int(df["Geprüfte Anlagen"].sum()) != figures["n_plants"]:
        problems.append(f"Summe Anlagen {int(df['Geprüfte Anlagen'].sum())} ≠ {figures['n_plants']} laut Seite")
    if not df["Rang"].is_unique:
        problems.append("Ränge nicht eindeutig")
    if ((df["Prüfdauer Q25 (Tage)"] > df["Prüfdauer Median (Tage)"]) | (df["Prüfdauer Median (Tage)"] > df["Prüfdauer Q75 (Tage)"])).any():
        problems.append("Quartile unplausibel")
    return problems


def scrape() -> tuple[pd.DataFrame, dict]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="de-DE")
        page.goto(URL, wait_until="networkidle", timeout=90_000)
        button = page.get_by_role("button", name=re.compile(r"Alle .*Netzbetreiber anzeigen"))
        if button.count():
            button.first.click()
            page.wait_for_timeout(3000)
        table = page.locator("table").filter(has_text="Prüfdauer (Median)").first
        rows = table.locator("tbody tr").evaluate_all(
            "rows => rows.map(r => Array.from(r.querySelectorAll('td')).map(td => td.innerText))"
        )
        text = page.locator("body").inner_text()
        browser.close()
    df = pd.DataFrame([parse_row(cells) for cells in rows])
    return df, parse_header_figures(text)


def main() -> int:
    df, figures = scrape()
    problems = validate(df, figures)
    if problems:
        print("ABBRUCH – Prüfung fehlgeschlagen, es wird nichts gespeichert:", "; ".join(problems))
        return 1
    stand = figures.get("stand")
    if not stand:
        print("ABBRUCH – Datenstand auf der Seite nicht gefunden.")
        return 1
    out = OUT_DIR / f"gfk_netzanschluss_monitor_{stand.isoformat()}.csv"
    if out.exists():
        print(f"Datenstand {stand:%d.%m.%Y} ist bereits vorhanden ({out.name}) – keine Änderung.")
        return 0
    df.insert(3, "Stand", stand.isoformat())
    df["Technologie"] = "Photovoltaik"
    df["Quelle"] = SOURCE
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, sep=";", index=False, decimal=",", encoding="utf-8")
    print(f"Neuer Datenstand gespeichert: {out} ({len(df)} Netzbetreiber, {int(df['Geprüfte Anlagen'].sum()):,} Anlagen)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
