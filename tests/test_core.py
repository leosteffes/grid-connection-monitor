"""Tests der wichtigsten Berechnungen.  Ausführen:  python -m pytest -q"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src import data_cleaning as dc
from src import metrics, scoring
from src.data_loader import link_sources, prepare_gfk, prepare_mastr, read_table
from src.name_matching import match_operators, normalize_operator_name, search_operators
from src.utils import DATA_DIR, fmt_mw, fmt_pct, fmt_int, safe_div


# ---------------------------------------------------------------------------
# Formate und Hilfsfunktionen
# ---------------------------------------------------------------------------
def test_german_formats():
    assert fmt_int(1234567) == "1.234.567"
    assert fmt_mw(1234.56) == "1.234,6 MW"
    assert fmt_pct(0.184) == "+18,4 %"
    assert fmt_pct(-0.05) == "-5,0 %"
    assert fmt_pct(float("nan")) == "–"


def test_safe_div_handles_zero_and_nan():
    assert math.isnan(safe_div(5, 0))
    assert math.isnan(safe_div(None, 2))
    assert safe_div(6, 3) == 2


# ---------------------------------------------------------------------------
# Typumwandlung
# ---------------------------------------------------------------------------
def test_parse_numeric_column_level_decision():
    german = dc.parse_numeric(pd.Series(["1.500", "2,5", "10"]))
    assert german.tolist() == [1500.0, 2.5, 10.0]
    english = dc.parse_numeric(pd.Series(["1.500", "2.25", "10"]))
    assert english.tolist() == [1.5, 2.25, 10.0]
    only_thousands = dc.parse_numeric(pd.Series(["1.500", "12.000"]))
    assert only_thousands.tolist() == [1500.0, 12000.0]  # uneindeutig -> deutsche Tausenderpunkte


def test_parse_numeric_german_and_english():
    s = pd.Series(["1.234,5", "1234.5", "1,5", "1.234.567", "abc", "", "-3", "2 500"])
    out = dc.parse_numeric(s)
    assert out.iloc[0] == pytest.approx(1234.5)
    assert out.iloc[1] == pytest.approx(1234.5)
    assert out.iloc[2] == pytest.approx(1.5)
    assert out.iloc[3] == pytest.approx(1234567)
    assert np.isnan(out.iloc[4]) and np.isnan(out.iloc[5])
    assert out.iloc[6] == -3
    assert out.iloc[7] == 2500


def test_parse_dates_mixed_formats():
    s = pd.Series(["2025-03", "01.03.2025", "Q1 2025", "2025-03-15", "03/2025", "unbekannt", None, "45717"])
    out = dc.parse_dates(s)
    months = out.dt.to_period("M").astype(str).tolist()
    assert months[:5] == ["2025-03", "2025-03", "2025-01", "2025-03", "2025-03"]
    assert pd.isna(out.iloc[5]) and pd.isna(out.iloc[6])
    assert out.iloc[7] == pd.Timestamp("2025-03-01")  # Excel-Seriennummer


def test_detect_mapping_variants():
    cols = ["Network Operator", "Berichtsmonat", "Anzahl Anfragen", "offene Anfragen", "Leistung MW", "Technologie"]
    m = dc.detect_mapping(cols, "gfk")
    assert m["operator"] == "Network Operator"
    assert m["date"] == "Berichtsmonat"
    assert m["requests"] == "Anzahl Anfragen"
    assert m["open_requests"] == "offene Anfragen"
    assert m["capacity_mw"] == "Leistung MW"
    assert dc.missing_required(m, "gfk") == []
    assert dc.missing_required({"date": "x"}, "gfk") == ["Netzbetreiber"]


def test_clean_gfk_handles_errors_and_kw():
    raw = pd.DataFrame({
        "VNB": ["A GmbH", "A GmbH", "", "B AG", "B AG"],
        "Datum": ["2025-01", "2025-01", "2025-01", "kaputt", "2025-02"],
        "Anfragen": ["3", "3", "1", "2", "-4"],
        "Leistung kW": ["1.500", "1.500", "10", "5", "2.000,5"],
        "Technologie": ["PV", "PV", "Wind", "BESS", "Fusion"],
    })
    clean, rep = dc.clean_gfk(raw, dc.detect_mapping(list(raw.columns), "gfk"))
    assert rep.missing_operator == 1 and rep.missing_date == 1 and rep.duplicates == 1
    assert rep.negative_values == 1 and rep.unknown_technology == 1
    assert len(clean) == 2
    assert clean.iloc[0]["capacity_mw"] == pytest.approx(1.5)  # kW -> MW
    assert pd.isna(clean.iloc[1]["requests"])                 # negativer Wert -> fehlend
    assert clean.iloc[1]["technology"] == "Sonstige"
    assert not rep.issues.empty


def test_clean_mastr_power_column_and_duplicates():
    raw = pd.DataFrame({
        "MaStR-Nr. der Einheit": ["E1", "E1", "E2", "E3", "E4"],
        "Energieträger": ["Speicher", "Speicher", "Solare Strahlungsenergie", "Speicher", "Wind"],
        "Batterietechnologie": ["Lithium-Batterie", "Lithium-Batterie", "", "Pumpspeicher", ""],
        "Bruttoleistung der Einheit": ["12", "12", "1.000", "50000", "4200"],
        "Nettonennleistung der Einheit": ["10", "10", "800", "50000", "-1"],
        "Inbetriebnahmedatum der Einheit": ["01.02.2025"] * 5,
        "Name des Anschluss-Netzbetreibers": ["X"] * 5,
    })
    clean, rep = dc.clean_mastr(raw, dc.detect_mapping(list(raw.columns), "mastr"))
    assert rep.duplicate_ids == 1
    bess = clean[clean["unit_id"] == "E1"].iloc[0]
    assert bess["technology"] == "Batteriespeicher" and bess["capacity_mw"] == pytest.approx(0.010)  # Netto
    pv = clean[clean["unit_id"] == "E2"].iloc[0]
    assert pv["technology"] == "Photovoltaik" and pv["capacity_mw"] == pytest.approx(1.0)  # Brutto
    assert clean[clean["unit_id"] == "E3"].iloc[0]["technology"] == "Sonstige"  # Pumpspeicher
    wind = clean[clean["unit_id"] == "E4"].iloc[0]
    assert wind["capacity_mw"] == pytest.approx(4.2)  # Wind nutzt Bruttoleistung


# ---------------------------------------------------------------------------
# Namenszuordnung und Suche
# ---------------------------------------------------------------------------
def test_normalize_operator_name():
    assert normalize_operator_name("Netzbetreiber Süd C GmbH") == "netzbetreiber sued c"
    assert normalize_operator_name("NETZBETREIBER SUED C gmbh") == "netzbetreiber sued c"
    assert normalize_operator_name("Netz Ost D GmbH & Co. KG") == "netz ost d"
    assert normalize_operator_name("Netz Ost D GmbH & Co KG") == "netz ost d"
    assert normalize_operator_name("Werk SE") == "werk"


def test_match_thresholds_are_conservative():
    masters = ["Netzbetreiber Nordost H", "Netzbetreiber West B AG"]
    res = match_operators(
        ["Netzbetreiber Nordost HH GmbH", "NETZBETREIBER WEST B", "Völlig anderer Name GmbH"], masters, {}, 95, 85
    ).set_index("source_name")
    assert res.loc["NETZBETREIBER WEST B", "status"] == "automatisch"
    assert res.loc["Netzbetreiber Nordost HH GmbH", "status"] == "Prüfbedarf"
    assert pd.isna(res.loc["Netzbetreiber Nordost HH GmbH", "matched_operator"])  # nicht übernommen
    assert res.loc["Völlig anderer Name GmbH", "status"] == "nicht zugeordnet"


def test_alias_and_id_matching():
    res = match_operators(["NB Kurz", "Irgendwas"], ["Netzbetreiber Lang GmbH"],
                          {normalize_operator_name("NB Kurz"): "Netzbetreiber Lang GmbH"},
                          source_ids={"Irgendwas": "SNB1"}, master_ids={"Netzbetreiber Lang GmbH": "SNB1"}).set_index("source_name")
    assert res.loc["NB Kurz", "method"] == "Alias-Tabelle"
    assert res.loc["Irgendwas", "method"] == "ID"


def test_search_tolerant():
    names = ["Netzbetreiber West B AG", "Netzbetreiber Südwest G GmbH", "Netzbetreiber Bayern-Land S GmbH", "Netzbetreiber Küste O"]
    assert set(search_operators("West", names)) == {"Netzbetreiber West B AG", "Netzbetreiber Südwest G GmbH"}
    assert search_operators("Bayren", names) == ["Netzbetreiber Bayern-Land S GmbH"]
    assert search_operators("sud", names) == ["Netzbetreiber Südwest G GmbH"]
    assert search_operators("xyz", names) == []


# ---------------------------------------------------------------------------
# Grid Pressure Index
# ---------------------------------------------------------------------------
def _gpi_table():
    return pd.DataFrame({
        "operator": list("ABCDE"),
        "requests_current": [10, 20, 30, 40, 50],
        "request_growth": [0.1, 0.2, 0.3, 0.4, 0.5],
        "bess_mw_gpi": [1, 2, 3, 4, 5],
        "pv_wind_mw_gpi": [5, 4, 3, 2, 1],
    })


def test_gpi_formula_and_range():
    out = scoring.compute_gpi(_gpi_table()).set_index("operator")
    # E: Perzentile 100/100/100/20 -> 0.45*100 + 0.25*100 + 0.20*100 + 0.10*20 = 92
    assert out.loc["E", "gpi"] == pytest.approx(92.0)
    # A: 20/20/20/100 -> 0.45*20 + 0.25*20 + 0.20*20 + 0.10*100 = 28
    assert out.loc["A", "gpi"] == pytest.approx(28.0)
    assert out["gpi"].between(0, 100).all()
    assert out.loc["E", "gpi_category"] == "sehr hohe Aktivität"
    assert not out["gpi_complete"].any()  # Prüfdauer-Komponente fehlt -> als unvollständig gekennzeichnet


def test_gpi_with_processing_component():
    t = _gpi_table().assign(processing_days=[10, 20, 30, 40, 50])
    out = scoring.compute_gpi(t).set_index("operator")
    # E: alle Perzentile 100 -> 100; A: (0.45+0.25+0.20)*20 + 0.10*100 + 0.25*20 = 33 / 1.25 = 26,4
    assert out.loc["E", "gpi"] == pytest.approx(100.0 * (0.45 + 0.25 + 0.20 + 0.25) / 1.25 + 0.10 * 20 / 1.25)
    assert out.loc["A", "gpi"] == pytest.approx((0.90 * 20 + 0.10 * 100 + 0.25 * 20) / 1.25)
    assert out["gpi_complete"].all()


def test_gpi_robust_to_outliers():
    t = _gpi_table()
    t.loc[4, "requests_current"] = 1_000_000  # Extremwert verändert nur die Rangfolge nicht
    a = scoring.compute_gpi(_gpi_table())["gpi"]
    b = scoring.compute_gpi(t)["gpi"]
    assert a.tolist() == b.tolist()


def test_gpi_incomplete_and_insufficient():
    t = _gpi_table()
    t["bess_mw_gpi"] = np.nan
    t["pv_wind_mw_gpi"] = np.nan
    out = scoring.compute_gpi(t).set_index("operator")
    # nur 2 Komponenten -> Gewichte neu skaliert: (0.45*100 + 0.25*100) / 0.70 = 100
    assert out.loc["E", "gpi"] == pytest.approx(100.0)
    assert not out.loc["E", "gpi_complete"]
    t["request_growth"] = np.nan
    out2 = scoring.compute_gpi(t)
    assert out2["gpi"].isna().all()  # weniger als 2 Komponenten
    assert (out2["gpi_category"] == "unzureichende Datengrundlage").all()


def test_gpi_requires_min_operators():
    out = scoring.compute_gpi(_gpi_table().head(3))
    assert out["gpi"].isna().all()


# ---------------------------------------------------------------------------
# Kennzahlen auf den Beispieldaten
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sample():
    g = read_table((DATA_DIR / "demo" / "sample_gfk_data.csv").read_bytes(), "g.csv")
    m = read_table((DATA_DIR / "demo" / "sample_mastr_data.csv").read_bytes(), "m.csv")
    gfk, *_ = prepare_gfk(g, None)
    mastr, *_ = prepare_mastr(m, None)
    return link_sources(gfk, mastr)


def test_windows():
    w = metrics.make_windows("2024-06-01", "2026-11-01", 3)
    assert w.cur_start == pd.Timestamp("2026-09-01")
    assert (w.prev_start, w.prev_end) == (pd.Timestamp("2026-06-01"), pd.Timestamp("2026-08-01"))
    assert (w.yoy_start, w.yoy_end) == (pd.Timestamp("2025-09-01"), pd.Timestamp("2025-11-01"))
    assert w.range_months == 30


def test_operator_table_consistency(sample):
    gfk, mastr, matches, ops = sample
    assert len(ops) >= 15
    w = metrics.make_windows(gfk["month"].min(), gfk["month"].max(), 3)
    mm = metrics.with_ref_month(mastr, "Inbetriebnahme")
    t = metrics.build_operator_table(gfk, mm, ops, w)
    cur = gfk[(gfk["month"] >= w.cur_start) & (gfk["month"] <= w.end)]["requests"].sum()
    assert t["requests_current"].sum() == pytest.approx(cur)
    assert t["share_range"].sum() == pytest.approx(1.0)
    assert t["gpi"].dropna().between(0, 100).all()
    # Betreiber ohne sichere Registerzuordnung haben keinen Zubau-Score
    no_mastr = t[~t["has_mastr"]]
    assert no_mastr["score_bess"].isna().all()


def test_insights_use_real_values(sample):
    gfk, mastr, matches, ops = sample
    w = metrics.make_windows(gfk["month"].min(), gfk["month"].max(), 3)
    mm = metrics.with_ref_month(mastr, "Inbetriebnahme")
    t = metrics.build_operator_table(gfk, mm, ops, w)
    k = metrics.overview_kpis(gfk, mm, t, w)
    texts = metrics.key_insights(k, t, gfk, w)
    assert 3 <= len(texts) <= 5
    assert fmt_pct(abs(k["change_prev"]), signed=False) in texts[0]


def test_index_to_start():
    df = pd.DataFrame({"period": pd.to_datetime(["2025-01-01", "2025-02-01", "2025-01-01", "2025-02-01"]),
                       "operator": ["A", "A", "B", "B"], "requests": [10, 15, 0, 4]})
    out = metrics.index_to_start(df, "operator", "requests").set_index(["operator", "period"])["index"]
    assert out[("A", pd.Timestamp("2025-02-01"))] == pytest.approx(150)
    assert out[("B", pd.Timestamp("2025-02-01"))] == pytest.approx(100)  # erste Periode > 0 = Basis


def test_bess_size_classes():
    s = pd.DataFrame({"capacity_mw": [0.01, 0.5, 5, 50]})
    classes = metrics.bess_size_classes(s).tolist()
    assert classes[0].startswith("Heimspeicher") and classes[1].startswith("Gewerbespeicher")
    assert classes[2] == "Großspeicher (1 bis unter 10 MW)" and classes[3] == "Großspeicher (ab 10 MW)"


def test_real_gfk_file_checksums():
    """Die eingelesenen GFK-Daten müssen den Kennzahlen der Quelle entsprechen (609 Netzbetreiber, 1.186.869 Anlagen)."""
    files = sorted((DATA_DIR / "gfk").glob("gfk_netzanschluss_monitor_*.csv"))
    assert files
    raw = read_table(files[0].read_bytes(), files[0].name)
    gfk, rep, mapping, missing, _ = prepare_gfk(raw, None)
    assert missing == []
    assert mapping["processing_days"] == "Prüfdauer Median (Tage)" and mapping["q25_days"] == "Prüfdauer Q25 (Tage)"
    assert len(gfk) == 609 and gfk["requests"].sum() == 1_186_869
    assert gfk["unchecked_share"].between(0, 1).all()
    assert (gfk["q25_days"] <= gfk["processing_days"]).all() and (gfk["processing_days"] <= gfk["q75_days"]).all()


def test_snapshot_mode_uses_latest_stand():
    base = pd.DataFrame({"operator": ["A", "A", "B"], "month": pd.to_datetime(["2026-09-01", "2026-10-01", "2026-10-01"]),
                         "requests": [100.0, 120.0, 50.0], "capacity_mw": np.nan, "processing_days": [30.0, 35.0, 60.0],
                         "q25_days": [10.0, 12.0, 20.0], "q75_days": [50.0, 55.0, 90.0], "unchecked_share": 0.1,
                         "source_rank": [1.0, 1.0, 2.0], "open_requests": np.nan, "technology": "Photovoltaik"})
    w = metrics.make_windows("2026-09-01", "2026-10-01", 1)
    t = metrics.operator_request_table(base, w).set_index("operator")
    assert t.loc["A", "requests_range"] == 120  # jüngster Stand, nicht 220
    assert t.loc["A", "requests_previous"] == 100 and t.loc["A", "change_prev"] == pytest.approx(0.2)
    assert t.loc["A", "processing_days"] == 35


def test_aggregated_mastr_rows():
    raw = pd.DataFrame({
        "Netzbetreiber": ["X GmbH", "X GmbH"], "Netzbetreiber MaStR-Nr": ["SNB1", "SNB1"], "Bundesland": ["Bayern"] * 2,
        "Landkreis": ["K"] * 2, "Inbetriebnahmemonat": ["2025-01", "2025-02"], "Registrierungsmonat": ["2025-01", "2025-02"],
        "Technologie": ["Batteriespeicher", "Photovoltaik"], "Untertyp": ["Lithium-Batterie", "Freifläche"],
        "Status": ["In Betrieb"] * 2, "Größenklasse": ["unter 30 kW", "1 bis unter 10 MW"],
        "Anzahl Einheiten": ["120", "3"], "Leistung MW": ["1,2", "15"],
    })
    clean, rep = dc.clean_mastr(raw, dc.detect_mapping(list(raw.columns), "mastr"))
    assert clean["n_units"].tolist() == [120.0, 3.0]
    assert clean["capacity_mw"].tolist() == [1.2, 15.0]
    assert clean.loc[1, "subtype"] == "Freiflächenanlage"
    assert metrics.bess_size_classes(clean).iloc[0] == "Heimspeicher (unter 30 kW)"
    assert not clean["bess_assumed"].any()


def test_sample_data_is_synthetic_and_fictional():
    g = pd.read_csv(DATA_DIR / "demo" / "sample_gfk_data.csv", sep=";", dtype=str)
    m = pd.read_csv(DATA_DIR / "demo" / "sample_mastr_data.csv", sep=";", dtype=str)
    assert g["Hinweis"].str.contains("SYNTHETISCH").all()
    assert m["Hinweis"].str.contains("SYNTHETISCH").all()
    names = set(g["Network Operator"].dropna()) | set(m["Name des Anschluss-Netzbetreibers"].dropna())
    assert all(any(t in n.lower() for t in ("netzbetreiber", "netzbetr.", "beispiel", "rhein-netz j")) for n in names)


def test_prepare_mastr_script(tmp_path):
    """Verdichtung und Prüfdauer-Auswertung an einer Mini-Datenbank im open-mastr-Schema."""
    import sqlite3
    import sys
    from datetime import date as _date

    sys.path.insert(0, str(DATA_DIR.parent / "scripts"))
    import prepare_mastr

    db = tmp_path / "mini.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE Netzanschlusspunkte(LokationMastrNummer, NetzbetreiberMastrNummer)")
    con.execute("CREATE TABLE Marktakteure(MastrNummer, Firmenname)")
    con.execute("INSERT INTO Marktakteure VALUES ('SNB1', 'Netz Eins GmbH')")
    cols = ("EinheitMastrNummer, LokationMastrNummer, Bundesland, Landkreis, Inbetriebnahmedatum, Registrierungsdatum, "
            "EinheitBetriebsstatus, Bruttoleistung, Nettonennleistung, NetzbetreiberpruefungStatus, NetzbetreiberpruefungDatum")
    for table, extra in [("EinheitenStromSpeicher", "Batterietechnologie"), ("EinheitenSolar", "ArtDerSolaranlage"),
                         ("EinheitenWind", "Lage")]:
        con.execute(f"CREATE TABLE {table}({cols}, {extra})")
    con.execute("INSERT INTO Netzanschlusspunkte VALUES ('SEL1', 'SNB1')")
    ins = "INSERT INTO EinheitenStromSpeicher VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
    con.execute(ins, ("S1", "SEL1", "Bayern", "K", "2025-02-10", "2025-02-01", "In Betrieb", 12, 10, "Geprüft", "2025-03-03", "Lithium-Batterie"))
    con.execute(ins, ("S2", "SEL1", "Bayern", "K", "2025-02-11", "2025-02-01", "In Betrieb", 12, 10, "Ungeprüft", None, "Lithium-Batterie"))
    con.execute(ins, ("S3", "SEL1", "Bayern", "K", "2025-02-11", "2025-02-01", "In Betrieb", 9000, 9000, "Geprüft", "2025-02-05", None))
    pv = "INSERT INTO EinheitenSolar VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
    con.execute(pv, ("P0", "SEL1", "Bayern", "K", "2022-05-01", "2022-05-01", "In Betrieb", 10, 9, "Geprüft", "2022-06-01", "Freifläche"))
    for i, days in enumerate([10, 20, 30, 40]):  # PV 2–100 kWp seit 2024
        con.execute(pv, (f"P{i + 1}", "SEL1", "Bayern", "K", "2025-01-01", "2025-01-01", "In Betrieb", 10, 9, "Geprüft",
                         str((pd.Timestamp("2025-01-01") + pd.Timedelta(days=days)).date()), "Bauliche Anlagen"))
    con.execute(pv, ("P9", "SEL1", "Bayern", "K", "2025-01-01", "2025-01-01", "In Betrieb", 500, 450, "Geprüft", "2025-12-01", "Freifläche"))
    con.commit()
    out = tmp_path / "agg.csv.gz"
    prepare_mastr.RUECK_MIN_UNITS = 1
    prepare_mastr.run(db, "2023-01-01", out, min_checked=1, stand=_date(2026, 10, 1))

    rs = pd.read_csv(tmp_path / "mastr_rueckstau.csv.gz", sep=";").set_index("Monat")
    assert rs.loc["2025-01", "Neu registriert"] == 5 and rs.loc["2025-01", "Offen gesamt"] == 2   # P4 und 500-kW-Anlage
    assert rs.loc["2025-03", "Offen > 60 Tage"] == 1 and rs.loc["2025-04", "Offen > 60 Tage"] == 2  # + ungeprüfter Speicher
    assert rs.loc["2025-01", "Prüfungen abgeschlossen"] == 3 and rs.loc["2025-01", "Prüfdauer Median abgeschlossen (Tage)"] == 20

    df = pd.read_csv(out, sep=";")
    bess = df[df["Technologie"] == "Batteriespeicher"]
    assert bess["Anzahl Einheiten"].sum() == 2 and bess.iloc[0]["Netzbetreiber"] == "Netz Eins GmbH"

    pr = pd.read_csv(tmp_path / "mastr_pruefdauer.csv.gz", sep=";")
    pv_row = pr[pr["Technologie"] == "Photovoltaik"].iloc[0]
    assert pv_row["Geprüfte Anlagen"] == 4            # 500-kW-Anlage und Anlage von 2022 ausgeschlossen
    assert pv_row["Prüfdauer Median (Tage)"] == 25    # Median aus 10/20/30/40 Tagen
    b_row = pr[pr["Technologie"] == "Batteriespeicher"].iloc[0]
    assert b_row["Geprüfte Anlagen"] == 1 and b_row["Ungeprüft-Anteil (%)"] == 50

    # lässt sich als Netzanschlussdatei in die App einlesen
    gfk, rep, mapping, missing, _ = prepare_gfk(read_table((tmp_path / "mastr_pruefdauer.csv.gz").read_bytes(), "p.csv.gz"), None)
    assert missing == [] and mapping["operator_id"] == "Netzbetreiber MaStR-Nr"
    assert set(gfk["technology"]) == {"Photovoltaik", "Batteriespeicher"}


def test_bottleneck_assessment():
    """Überlastung: Kapazität (Ø Prüfungen 12 Mon.) vs. Zugang (Ø 3 Mon.) und offene Prüfungen."""
    from src import bottleneck as bn
    months = pd.period_range("2025-01", "2025-12", freq="M").to_timestamp()
    rows = []
    for i, m in enumerate(months):
        rows.append(("Netz A", m, 80, 100, 50))                       # im Rahmen
        rows.append(("Netz B", m, 100, 60, 400))                      # Arbeitsvorrat 400/60 ≈ 6,7 Monate
        rows.append(("Netz C", m, 150 if i >= 9 else 100, 100, 50))   # Zugang zuletzt 150 % der Kapazität
    df = pd.DataFrame(rows, columns=["operator", "month", "new", "done", "open"])
    df["open60"], df["state"], df["operator_id"], df["median_done"] = 0, "Bayern", "x", 30.0
    df["stand"] = pd.Timestamp("2025-12-31")
    a = bn.assess(df).set_index("operator")
    assert a.loc["Netz A", "status"] == "ok"
    assert a.loc["Netz B", "status"] == "overloaded" and round(a.loc["Netz B", "backlog_months"], 1) == 6.7
    assert a.loc["Netz C", "status"] == "rising" and a.loc["Netz C", "load"] == 1.5
    assert a.index[0] == "Netz B"
