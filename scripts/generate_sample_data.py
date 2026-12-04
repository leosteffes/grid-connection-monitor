"""Erzeugt SYNTHETISCHE Beispieldaten für den Grid Connection Monitor.

Alle Netzbetreiber, Landkreise und Zahlen sind FIKTIV. Sie dienen ausschließlich zum Testen.
Aufruf:  python scripts/generate_sample_data.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "data" / "demo"
RNG = np.random.default_rng(42)
MONTHS = pd.date_range("2024-06-01", "2026-11-01", freq="MS")  # 30 Monate
NOTE = "SYNTHETISCH - fiktive Beispieldaten"

# name, Bundesland, Basisniveau Anfragen/Monat, Trend p.a., Mix (PV, Wind, BESS), Variante im MaStR-Export
OPERATORS = [
    ("Netzbetreiber Nord A GmbH", "Schleswig-Holstein", 120, 0.35, (0.35, 0.35, 0.30), "Netzbetreiber Nord A"),
    ("Netzbetreiber West B AG", "Nordrhein-Westfalen", 260, 0.10, (0.60, 0.10, 0.30), "NETZBETREIBER WEST B AG"),
    ("Netzbetreiber Süd C GmbH", "Bayern", 310, 0.05, (0.70, 0.05, 0.25), "Netzbetreiber Sued C GmbH"),
    ("Netzbetreiber Ost D GmbH & Co. KG", "Brandenburg", 140, 0.60, (0.40, 0.25, 0.35), "Netzbetreiber Ost D GmbH & Co KG"),
    ("Netzbetreiber Mitte E GmbH", "Hessen", 90, 0.00, (0.60, 0.15, 0.25), "Netzbetr. Mitte E GmbH"),
    ("Netzbetreiber Nordwest F", "Niedersachsen", 180, 0.25, (0.30, 0.45, 0.25), "Netzbetreiber Nordwst F"),
    ("Netzbetreiber Südwest G GmbH", "Baden-Württemberg", 220, -0.10, (0.75, 0.05, 0.20), "Netzbetreiber Suedwest G GmbH"),
    ("Netzbetreiber Nordost H", "Mecklenburg-Vorpommern", 70, 0.80, (0.35, 0.30, 0.35), "Netzbetreiber Nordost H"),
    ("Netzbetreiber Südost I SE", "Sachsen", 110, 0.15, (0.55, 0.15, 0.30), "Netzbetreiber Südost I SE"),
    ("Netzbetreiber Rhein J GmbH", "Rheinland-Pfalz", 60, -0.20, (0.60, 0.25, 0.15), "Rhein-Netz J"),
    ("Netzbetreiber Elbe K GmbH", "Sachsen-Anhalt", 85, 0.45, (0.35, 0.35, 0.30), "Netzbetreiber Elbe K GmbH"),
    ("Netzbetreiber Main L AG", "Hessen", 45, 0.05, (0.70, 0.05, 0.25), "Netzbetreiber Main L AG"),
    ("Netzbetreiber Donau M GmbH", "Bayern", 150, 0.20, (0.65, 0.05, 0.30), "Netzbetreiber Donau M"),
    ("Netzbetreiber Weser N GmbH", "Bremen", 25, 0.00, (0.50, 0.20, 0.30), "Netzbetreiber Weser N GmbH"),
    ("Netzbetreiber Küste O GmbH", "Schleswig-Holstein", 55, 0.30, (0.25, 0.50, 0.25), "Netzbetreiber Kueste O GmbH"),
    ("Netzbetreiber Bergland P", "Thüringen", 35, -0.05, (0.55, 0.25, 0.20), "Netzbetreiber Bergland P"),
    ("Netzbetreiber Heide Q GmbH", "Niedersachsen", 15, 0.10, (0.40, 0.40, 0.20), "Netzbetreiber Heide-Q GmbH"),
    ("Netzbetreiber Tal R eG", "Saarland", 8, 0.00, (0.60, 0.10, 0.30), "Netzbetreiber Tal R eG"),
    ("Netzbetreiber Bayern-Land S GmbH", "Bayern", 95, 0.40, (0.55, 0.05, 0.40), "Netzbetreiber Bayern Land S GmbH"),
]
# Nur im Register vorkommende Betreiber (testen "Prüfbedarf" und "nicht zugeordnet")
EXTRA_MASTR = [
    ("Netzbetreiber Nordost HH GmbH", "Mecklenburg-Vorpommern"),  # ähnlich -> Prüfbedarf
    ("Stadtnetz Beispielstadt T GmbH", "Hessen"),                  # ohne Gegenstück -> nicht zugeordnet
]
TECHS = ["Photovoltaik", "Windenergie", "Batteriespeicher"]
LEVELS = ["Niederspannung", "Mittelspannung", "Hochspannung"]


def gfk_data() -> pd.DataFrame:
    rows = []
    for name, state, base, trend, mix, _ in OPERATORS:
        bess_boost = 1.0 + RNG.uniform(0.2, 1.2)  # BESS wächst überall stärker
        for i, month in enumerate(MONTHS):
            years = i / 12
            season = 1 + 0.15 * np.sin((month.month - 3) / 12 * 2 * np.pi)
            for tech, share in zip(TECHS, mix):
                growth = (1 + trend) ** years
                if tech == "Batteriespeicher":
                    growth *= bess_boost ** years
                scale = 0.08 if tech == "Windenergie" else 1.0  # Wind: deutlich weniger, aber größere Anfragen
                lam = max(base * share * scale * growth * (season if tech == "Photovoltaik" else 1), 0.2)
                n = int(RNG.poisson(lam))
                if n == 0 and RNG.random() < 0.5:
                    continue
                avg_mw = {"Photovoltaik": RNG.uniform(0.02, 0.4), "Windenergie": RNG.uniform(2, 6),
                          "Batteriespeicher": RNG.uniform(0.02, 1.5)}[tech]
                closed = int(n * RNG.uniform(0.55, 0.95))
                rows.append({
                    "Network Operator": name,
                    "Berichtsmonat": month.strftime("%Y-%m"),
                    "Technologie": tech,
                    "Bundesland": state,
                    "Netzebene": RNG.choice(LEVELS, p=[0.55, 0.35, 0.10]),
                    "Anzahl Anfragen": n,
                    "offene Anfragen": n - closed,
                    "abgeschlossene Anfragen": closed,
                    "Ø Bearbeitungszeit (Tage)": round(float(RNG.normal(70 + base / 6, 15)), 1),
                    "Leistung MW": round(n * avg_mw, 2),
                    "Quelle": NOTE,
                    "Veröffentlichungsdatum": "2026-11-28",
                })
    df = pd.DataFrame(rows)
    # Datumsformate bewusst gemischt
    idx = df.sample(frac=0.05, random_state=1).index
    df.loc[idx, "Berichtsmonat"] = pd.to_datetime(df.loc[idx, "Berichtsmonat"]).dt.strftime("01.%m.%Y")
    # Absichtliche Fehler zur Prüfung der Fehlerbehandlung
    df.loc[df.sample(6, random_state=2).index, "Network Operator"] = ""
    df.loc[df.sample(5, random_state=3).index, "Anzahl Anfragen"] = None
    df.loc[df.sample(4, random_state=4).index, "Leistung MW"] = -1.5
    df.loc[df.sample(3, random_state=5).index, "Berichtsmonat"] = "unbekannt"
    df.loc[df.sample(3, random_state=6).index, "Technologie"] = "Kombiprojekt (unbekannt)"
    df["Hinweis"] = NOTE
    df = pd.concat([df, df.sample(5, random_state=7)], ignore_index=True)  # Duplikate
    # Deutsches Zahlenformat (Dezimalkomma)
    for col in ["Leistung MW", "Ø Bearbeitungszeit (Tage)"]:
        df[col] = df[col].map(lambda v: "" if pd.isna(v) else f"{v:.2f}".replace(".", ","))
    return df


def mastr_data() -> pd.DataFrame:
    rows = []
    uid = 100000
    all_ops = [(variant, state, base, trend, mix) for _, state, base, trend, mix, variant in OPERATORS]
    all_ops += [(n, s, 12, 0.3, (0.4, 0.2, 0.4)) for n, s in EXTRA_MASTR]
    reg_months = pd.date_range("2024-01-01", "2026-11-01", freq="MS")
    for op_i, (op_name, state, base, trend, mix) in enumerate(all_ops):
        kreise = [f"Beispielkreis {state[:3]}-{k}" for k in range(1, 4)]
        for i, month in enumerate(reg_months):
            g = (1 + trend) ** (i / 12)
            counts = {
                "Photovoltaik": RNG.poisson(base * mix[0] * 0.25 * g),
                "Windenergie": RNG.poisson(base * mix[1] * 0.012 * g),
                "Batteriespeicher": RNG.poisson(base * mix[2] * 0.2 * g * (1 + i / 24)),
            }
            for tech, n in counts.items():
                for _ in range(int(n)):
                    uid += 1
                    reg = month + pd.Timedelta(days=int(RNG.integers(0, 28)))
                    comm = reg - pd.Timedelta(days=int(RNG.integers(0, 60)))
                    status = RNG.choice(["In Betrieb", "In Planung", "Vorübergehend stillgelegt"], p=[0.9, 0.08, 0.02])
                    rec = {
                        "MaStR-Nr. der Einheit": f"SYN{uid:09d}",
                        "Bundesland": state,
                        "Landkreis": RNG.choice(kreise),
                        "Gemeinde": f"Beispielgemeinde {RNG.integers(1, 9)}",
                        "Postleitzahl": "",
                        "Name des Anschluss-Netzbetreibers": op_name,
                        "Betriebs-Status": status,
                        "Registrierungsdatum der Einheit": reg.strftime("%d.%m.%Y"),
                        "Inbetriebnahmedatum der Einheit": "" if status == "In Planung" else comm.strftime("%d.%m.%Y"),
                        "Art der Solaranlage": "",
                        "Lage der Einheit": "",
                        "Batterietechnologie": "",
                    }
                    if tech == "Photovoltaik":
                        free = RNG.random() < 0.06
                        kw = RNG.uniform(750, 25000) if free else RNG.lognormal(2.4, 0.7)
                        rec.update({"Energieträger": "Solare Strahlungsenergie",
                                    "Art der Solaranlage": "Freifläche" if free else "Bauliche Anlagen (Hausdach, Gebäude und Fassade)",
                                    "Bruttoleistung der Einheit": kw, "Nettonennleistung der Einheit": kw * 0.9})
                    elif tech == "Windenergie":
                        kw = float(RNG.choice([3000, 4200, 5600, 6000, 7000]))
                        rec.update({"Energieträger": "Wind", "Lage der Einheit": "Windkraft an Land",
                                    "Bruttoleistung der Einheit": kw, "Nettonennleistung der Einheit": kw})
                    else:
                        r = RNG.random()
                        kw = (RNG.uniform(4, 20) if r < 0.85 else RNG.uniform(30, 900) if r < 0.97
                              else RNG.uniform(1000, 9000) if r < 0.995 else RNG.uniform(10000, 100000))
                        rec.update({"Energieträger": "Speicher",
                                    "Batterietechnologie": RNG.choice(["Lithium-Batterie", "Lithium-Batterie", "Blei-Batterie", ""], p=[0.6, 0.3, 0.05, 0.05]),
                                    "Bruttoleistung der Einheit": kw, "Nettonennleistung der Einheit": kw})
                    rows.append(rec)
    df = pd.DataFrame(rows)
    # Absichtliche Fehler
    df.loc[df.sample(8, random_state=11).index, "Nettonennleistung der Einheit"] = -5
    df.loc[df.sample(6, random_state=12).index, ["Registrierungsdatum der Einheit", "Inbetriebnahmedatum der Einheit"]] = ""
    df.loc[df.sample(10, random_state=13).index, "Name des Anschluss-Netzbetreibers"] = ""
    df = pd.concat([df, df.sample(12, random_state=14)], ignore_index=True)  # doppelte IDs
    # einige Pumpspeicher (kein Batteriespeicher)
    pump = df[df["Energieträger"] == "Speicher"].sample(3, random_state=15).index
    df.loc[pump, "Batterietechnologie"] = "Pumpspeicher"
    for col in ["Bruttoleistung der Einheit", "Nettonennleistung der Einheit"]:
        df[col] = df[col].map(lambda v: "" if pd.isna(v) else f"{float(v):.3f}".replace(".", ","))
    df["Hinweis"] = NOTE
    cols = ["MaStR-Nr. der Einheit", "Energieträger", "Batterietechnologie", "Art der Solaranlage", "Lage der Einheit",
            "Bruttoleistung der Einheit", "Nettonennleistung der Einheit", "Inbetriebnahmedatum der Einheit",
            "Registrierungsdatum der Einheit", "Betriebs-Status", "Bundesland", "Landkreis", "Gemeinde",
            "Postleitzahl", "Name des Anschluss-Netzbetreibers", "Hinweis"]
    return df[cols]


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    g = gfk_data()
    g.to_csv(OUT / "sample_gfk_data.csv", sep=";", index=False, encoding="utf-8")
    m = mastr_data()
    m.to_csv(OUT / "sample_mastr_data.csv", sep=";", index=False, encoding="utf-8")
    print(f"GFK-Beispieldaten: {len(g)} Zeilen | MaStR-Beispieldaten: {len(m)} Zeilen")
