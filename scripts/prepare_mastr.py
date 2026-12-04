"""Lädt den MaStR-Gesamtdatenexport und verdichtet ihn auf eine kleine Datei für das Dashboard.

Ergebnisse (typisch wenige MB statt mehrerer GB):
  data/mastr/mastr_aggregiert.csv.gz  – Zubau (siehe unten)
  data/mastr/mastr_rueckstau.csv.gz   – offene Netzbetreiberprüfungen je Netzbetreiber und Monat (Engpass-Monitor)
  data/mastr/mastr_pruefdauer.csv.gz  – Dauer der Netzbetreiberprüfung je Netzbetreiber und Technologie
                                        (Methodik wie GFK-Netzanschluss-Monitor; je Monat ein Stand, Historie bleibt)
Eine Zeile = Netzbetreiber × Bundesland × Landkreis × Inbetriebnahmemonat × Registrierungsmonat
             × Technologie × Untertyp × Größenklasse × Status, mit Anzahl Einheiten und Leistung (MW).

Datenquelle: Marktstammdatenregister, © Bundesnetzagentur, Datenlizenz Deutschland –
Namensnennung – Version 2.0 (dl-de/by-2-0). Download/Import über das Paket open-mastr.

Aufruf:
    pip install open-mastr pandas
    python scripts/prepare_mastr.py --download              # lädt den aktuellen Export (~3 GB, Dauer 1–3 h)
    python scripts/prepare_mastr.py --db ~/.open-MaStR/data/sqlite/open-mastr.db   # vorhandene Datenbank
Optionen:  --since 2023-01-01   (Zeitraum, Standard: ab 01.01.2023)
           --out data/mastr/mastr_aggregiert.csv.gz
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "mastr" / "mastr_aggregiert.csv.gz"
PRUEF_FILE = "mastr_pruefdauer.csv.gz"
RUECK_FILE = "mastr_rueckstau.csv.gz"
# Rückstau-Zeitreihe: alle Technologien zusammen (PV ab 2 kW, Wind, Batteriespeicher), Monatswerte ab RUECK_FROM.
# Einheiten werden ab RUECK_SINCE geladen, damit offene Altfälle zu Beginn der Zeitreihe mitzählen.
RUECK_SINCE = "2023-01-01"
RUECK_FROM = "2024-01"
RUECK_AGE_DAYS = 60
RUECK_MIN_UNITS = 10
# Methodik wie GFK-Netzanschluss-Monitor: PV 2–100 kWp, registriert seit 01.01.2024, in Betrieb;
# Wind und Speicher zusätzlich (alle Größen). Netzbetreiber erst ab MIN_CHECKED geprüften Anlagen.
PRUEF_SINCE = "2024-01-01"
PV_KW_RANGE = (2, 100)
UNCHECKED_MIN_AGE_DAYS = 182

# Tabellennamen: Original (deutsch), Sicht-Name von open-mastr, englische Übersetzung
TABLES = {
    "Batteriespeicher": ["EinheitenStromSpeicher", "storage_extended", "units_electricity_storage"],
    "Photovoltaik": ["EinheitenSolar", "solar_extended", "units_solar"],
    "Windenergie": ["EinheitenWind", "wind_extended", "units_wind"],
}
GRID_CONN = ["Netzanschlusspunkte", "grid_connections"]
GRIDS = ["Netze", "grids"]
ACTORS = ["Marktakteure", "market_actors"]

# Spaltennamen: deutsch (open-mastr Standard) bzw. englisch (english=True)
COLS = {
    "lok": ["LokationMastrNummer", "locationMastrNumber"],
    "state": ["Bundesland", "state"],
    "district": ["Landkreis", "district"],
    "comm": ["Inbetriebnahmedatum", "commissioningDate"],
    "reg": ["Registrierungsdatum", "registrationDate"],
    "status": ["EinheitBetriebsstatus", "unitOperationalStatus"],
    "gross": ["Bruttoleistung", "grossCapacity"],
    "net": ["Nettonennleistung", "netCapacity"],
    "pv_type": ["ArtDerSolaranlage", "typeOfSolarInstallation"],
    "wind_pos": ["Lage", "position"],
    "battery": ["Batterietechnologie", "batteryTechnology"],
    "op_nr": ["NetzbetreiberMastrNummer", "gridOperatorMastrNumber"],
    "check_status": ["NetzbetreiberpruefungStatus", "gridOperatorCheckStatus"],
    "check_date": ["NetzbetreiberpruefungDatum", "gridOperatorCheckDate"],
    "grid_nr": ["NetzMastrNummer", "networkMastrNumber"],
    "voltage": ["Spannungsebene", "voltageLevel"],
    "actor_nr": ["MastrNummer", "mastrNumber"],
    "company": ["Firmenname", "companyName"],
}
# Leistungsspalte je Technologie (wie im Dashboard: PV/Wind brutto, Speicher netto)
POWER = {"Photovoltaik": "gross", "Windenergie": "gross", "Batteriespeicher": "net"}

SIZE_CASE = """CASE
    WHEN p < 30 THEN '01 unter 30 kW'
    WHEN p < 1000 THEN '02 30 kW bis unter 1 MW'
    WHEN p < 10000 THEN '03 1 bis unter 10 MW'
    WHEN p < 50000 THEN '04 10 bis unter 50 MW'
    WHEN p < 100000 THEN '05 50 bis unter 100 MW'
    ELSE '06 ab 100 MW' END"""


def log(msg: str) -> None:
    print(f"[prepare_mastr] {msg}", flush=True)


def pick(existing: set[str], candidates: list[str], what: str, required: bool = True) -> str | None:
    for c in candidates:
        if c in existing:
            return c
    if required:
        raise SystemExit(f"FEHLER: {what} nicht gefunden (gesucht: {candidates}). Vorhanden: {sorted(existing)[:40]} …")
    return None


def table_columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in con.execute(f'PRAGMA table_info("{table}")')}


def objects(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}


def build_operator_lookup(con: sqlite3.Connection) -> str:
    """Erzeugt die Hilfstabelle lok_op(lok, op_nr, op_name): Lokation -> Anschlussnetzbetreiber."""
    objs = objects(con)
    gc = pick(objs, GRID_CONN, "Tabelle Netzanschlusspunkte")
    gc_cols = table_columns(con, gc)
    lok = pick(gc_cols, COLS["lok"], "Spalte LokationMastrNummer in Netzanschlusspunkte")
    op = pick(gc_cols, COLS["op_nr"], "NetzbetreiberMastrNummer", required=False)
    volt = pick(gc_cols, COLS["voltage"], "Spannungsebene", required=False)
    volt_sql = f'MIN("{volt}")' if volt else "NULL"
    con.execute("DROP TABLE IF EXISTS lok_op_nr")
    if op:
        con.execute(f'CREATE TEMP TABLE lok_op_nr AS SELECT "{lok}" AS lok, MIN("{op}") AS op_nr, {volt_sql} AS volt '
                    f'FROM "{gc}" WHERE "{lok}" IS NOT NULL GROUP BY "{lok}"')
    else:
        grid_nr = pick(gc_cols, COLS["grid_nr"], "NetzMastrNummer in Netzanschlusspunkte")
        grids = pick(objs, GRIDS, "Tabelle Netze")
        g_cols = table_columns(con, grids)
        g_nr = pick(g_cols, COLS["grid_nr"] + ["MastrNummer"], "Netz-Nummer in Netze")
        g_op = pick(g_cols, COLS["op_nr"], "NetzbetreiberMastrNummer in Netze")
        volt_c = f'MIN(c."{volt}")' if volt else "NULL"
        con.execute(f'CREATE TEMP TABLE lok_op_nr AS SELECT c."{lok}" AS lok, MIN(g."{g_op}") AS op_nr, {volt_c} AS volt '
                    f'FROM "{gc}" c JOIN "{grids}" g ON c."{grid_nr}" = g."{g_nr}" '
                    f'WHERE c."{lok}" IS NOT NULL GROUP BY c."{lok}"')
    actors = pick(objs, ACTORS, "Tabelle Marktakteure")
    a_cols = table_columns(con, actors)
    a_nr = pick(a_cols, COLS["actor_nr"], "MastrNummer in Marktakteure")
    a_name = pick(a_cols, COLS["company"], "Firmenname in Marktakteure")
    con.execute("DROP TABLE IF EXISTS lok_op")
    con.execute(f'CREATE TEMP TABLE lok_op AS SELECT l.lok, l.op_nr, l.volt, a."{a_name}" AS op_name '
                f'FROM lok_op_nr l LEFT JOIN "{actors}" a ON l.op_nr = a."{a_nr}"')
    con.execute("CREATE INDEX IF NOT EXISTS idx_lok_op ON lok_op(lok)")
    n = con.execute("SELECT COUNT(*) FROM lok_op").fetchone()[0]
    log(f"Netzbetreiber-Zuordnung für {n:,} Lokationen aufgebaut.")
    return "lok_op"


def aggregate(con: sqlite3.Connection, tech: str, since: str) -> pd.DataFrame:
    objs = objects(con)
    table = pick(objs, TABLES[tech], f"Tabelle für {tech}")
    cols = table_columns(con, table)
    c = {k: pick(cols, v, k, required=False) for k, v in COLS.items()}
    for need in ("lok", "state", "comm", "reg", POWER[tech]):
        if not c.get(need):
            raise SystemExit(f"FEHLER: Pflichtspalte '{need}' fehlt in {table}.")
    power = c[POWER[tech]]
    fallback = c["net" if POWER[tech] == "gross" else "gross"]
    p_expr = f'COALESCE(u."{power}", u."{fallback}")' if fallback else f'u."{power}"'
    sub_expr = "NULL"
    where_tech = ""
    if tech == "Photovoltaik" and c.get("pv_type"):
        sub_expr = f'u."{c["pv_type"]}"'
    elif tech == "Windenergie" and c.get("wind_pos"):
        sub_expr = f'u."{c["wind_pos"]}"'
    elif tech == "Batteriespeicher" and c.get("battery"):
        # nur Batteriespeicher (Batterietechnologie gesetzt); Pumpspeicher u. ä. haben keine Batterietechnologie
        sub_expr = f'u."{c["battery"]}"'
        where_tech = f' AND u."{c["battery"]}" IS NOT NULL'
    district = f'u."{c["district"]}"' if c.get("district") else "NULL"
    status = f'u."{c["status"]}"' if c.get("status") else "NULL"
    sql = f"""
    WITH base AS (
      SELECT o.op_name AS op_name, o.op_nr AS op_nr, u."{c['state']}" AS state, {district} AS district,
             substr(u."{c['comm']}", 1, 7) AS comm_m, substr(u."{c['reg']}", 1, 7) AS reg_m,
             {sub_expr} AS subtype, {status} AS status, {p_expr} AS p
      FROM "{table}" u LEFT JOIN lok_op o ON u."{c['lok']}" = o.lok
      WHERE (u."{c['reg']}" >= :since OR u."{c['comm']}" >= :since){where_tech}
    )
    SELECT op_name, op_nr, state, district, comm_m, reg_m, subtype, status,
           {SIZE_CASE} AS size_class, COUNT(*) AS n_units, SUM(p) / 1000.0 AS mw
    FROM base WHERE p IS NOT NULL AND p >= 0
    GROUP BY op_name, op_nr, state, district, comm_m, reg_m, subtype, status, size_class
    """
    df = pd.read_sql_query(sql, con, params={"since": since})
    df.insert(6, "technology", tech)
    log(f"{tech}: {int(df['n_units'].sum()):,} Einheiten -> {len(df):,} verdichtete Zeilen.")
    return df


def pruefdauer(con: sqlite3.Connection, tech: str, stand: date, min_checked: int) -> pd.DataFrame:
    """Dauer Registrierung -> abgeschlossene Netzbetreiberprüfung je Netzbetreiber (Median, Quartile, Ungeprüft-Anteil)."""
    objs = objects(con)
    table = pick(objs, TABLES[tech], f"Tabelle für {tech}")
    cols = table_columns(con, table)
    c = {k: pick(cols, v, k, required=False) for k, v in COLS.items()}
    if not c.get("check_date") or not c.get("reg"):
        log(f"{tech}: keine Spalte NetzbetreiberpruefungDatum – Prüfdauer wird übersprungen.")
        return pd.DataFrame()
    power = c[POWER[tech]] or c["gross"] or c["net"]
    status = f'u."{c["status"]}"' if c.get("status") else "NULL"
    check_status = f'u."{c["check_status"]}"' if c.get("check_status") else "NULL"
    where = [f'u."{c["reg"]}" >= :since']
    if tech == "Photovoltaik":
        where.append(f'u."{power}" >= {PV_KW_RANGE[0]} AND u."{power}" <= {PV_KW_RANGE[1]}')
    if tech == "Batteriespeicher" and c.get("battery"):
        where.append(f'u."{c["battery"]}" IS NOT NULL')
    sql = f"""
      SELECT o.op_name AS op_name, o.op_nr AS op_nr, u."{c['state']}" AS state, u."{c['reg']}" AS reg,
             u."{c['check_date']}" AS check_date, {check_status} AS check_status, {status} AS status
      FROM "{table}" u JOIN lok_op o ON u."{c['lok']}" = o.lok
      WHERE {' AND '.join(where)}"""
    df = pd.read_sql_query(sql, con, params={"since": PRUEF_SINCE})
    if df.empty:
        return df
    st_ = df["status"].fillna("").str.lower()
    df = df[~st_.str.contains("planung|stillgelegt")]  # nur Anlagen in Betrieb (wie GFK)
    df["reg"] = pd.to_datetime(df["reg"], errors="coerce")
    df["check_date"] = pd.to_datetime(df["check_date"], errors="coerce")
    cs = df["check_status"].astype(str).str.lower()
    df["checked"] = df["check_date"].notna() & ~cs.str.contains("ungepr|in pr")
    df["days"] = (df["check_date"] - df["reg"]).dt.days.where(df["checked"])
    df = df[df["days"].isna() | (df["days"] >= 0)]
    cutoff = pd.Timestamp(stand) - pd.Timedelta(days=UNCHECKED_MIN_AGE_DAYS)
    old = df[df["reg"] <= cutoff]
    g = df[df["checked"]].groupby(["op_nr", "op_name"])["days"]
    res = pd.DataFrame({
        "median": g.median(), "q25": g.quantile(0.25), "q75": g.quantile(0.75), "n": g.size(),
    })
    res["unchecked"] = (1 - old.groupby(["op_nr", "op_name"])["checked"].mean()) * 100
    res["state"] = df.groupby(["op_nr", "op_name"])["state"].agg(lambda s_: s_.mode().iat[0] if s_.notna().any() else None)
    res = res[res["n"] >= min_checked].reset_index()
    res["technology"] = tech
    log(f"{tech}: Prüfdauer für {len(res):,} Netzbetreiber (≥ {min_checked} geprüfte Anlagen).")
    return res


def load_check_units(con: sqlite3.Connection, since: str, techs: list[str] | None = None) -> pd.DataFrame:
    """Eine Zeile je Einheit: Netzbetreiber, Bundesland, Registrierungsdatum, Datum der abgeschlossenen Prüfung (sonst leer)."""
    frames = []
    objs = objects(con)
    for tech in techs or list(TABLES):
        table = pick(objs, TABLES[tech], f"Tabelle für {tech}")
        cols = table_columns(con, table)
        c = {k: pick(cols, v, k, required=False) for k, v in COLS.items()}
        if not c.get("check_date") or not c.get("reg"):
            log(f"{tech}: keine Prüfspalten – für den Rückstau übersprungen.")
            continue
        power = c[POWER[tech]] or c["gross"] or c["net"]
        status = f'u."{c["status"]}"' if c.get("status") else "NULL"
        check_status = f'u."{c["check_status"]}"' if c.get("check_status") else "NULL"
        where = [f'u."{c["reg"]}" >= :since']
        if tech == "Photovoltaik" and power:
            where.append(f'u."{power}" >= {PV_KW_RANGE[0]}')  # ohne Steckersolargeräte
        if tech == "Batteriespeicher" and c.get("battery"):
            where.append(f'u."{c["battery"]}" IS NOT NULL')
        sql = f"""
          SELECT o.op_name AS op_name, o.op_nr AS op_nr, o.volt AS volt, u."{c['state']}" AS state,
                 u."{c['reg']}" AS reg, u."{c['check_date']}" AS check_date, {check_status} AS check_status, {status} AS status
          FROM "{table}" u JOIN lok_op o ON u."{c['lok']}" = o.lok
          WHERE {' AND '.join(where)}"""
        df = pd.read_sql_query(sql, con, params={"since": since})
        st_ = df["status"].fillna("").str.lower()
        df = df[~st_.str.contains("planung|endgültig")].drop(columns=["status"])
        for col in ("op_name", "op_nr", "volt", "state"):
            df[col] = df[col].astype("category")
        frames.append(df)
        log(f"Rückstau: {tech} – {len(df):,} Einheiten geladen.")
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True).dropna(subset=["op_nr"])
    df["reg"] = pd.to_datetime(df["reg"], errors="coerce")
    df["check_date"] = pd.to_datetime(df["check_date"], errors="coerce")
    cs = df["check_status"].astype(str).str.lower()
    df.loc[cs.str.contains("ungepr|in pr"), "check_date"] = pd.NaT
    df = df.dropna(subset=["reg"])
    df["check_date"] = df["check_date"].where(df["check_date"].isna() | (df["check_date"] >= df["reg"]), df["reg"])
    df["level"] = df["volt"].astype(str).map(voltage_level).astype("category")
    return df[["op_nr", "op_name", "state", "level", "reg", "check_date"]]


def voltage_level(value) -> str:
    """Spannungsebene laut Netzanschlusspunkt -> Niederspannung / Mittelspannung / Hoch- und Höchstspannung.

    Umspannebene Mittel-/Niederspannung zählt zur Mittelspannung, Umspannebenen darüber zur Hoch-/Höchstspannung.
    """
    t = str(value or "").lower()
    if "hoch" in t or "höchst" in t:
        return "Hoch-/Höchstspannung"
    if "mittel" in t:
        return "Mittelspannung"
    if "nieder" in t:
        return "Niederspannung"
    return "unbekannt"


def rueckstau(units: pd.DataFrame, stand: date, min_units: int | None = None) -> pd.DataFrame:
    """Monatliche Rückstau-Zeitreihe je Netzbetreiber, rekonstruiert aus Registrierungs- und Prüfdatum.

    Offen am Stichtag t = registriert bis t und Prüfung nicht bis t abgeschlossen.
    """
    import numpy as np

    if units.empty:
        return pd.DataFrame()
    stand_ts = pd.Timestamp(stand)
    units = units.assign(key=units["op_nr"].astype(str) + "\x1f" + units["level"].astype(str))
    codes, ops = pd.factorize(units["key"])
    n_ops = len(ops)
    reg = units["reg"].to_numpy()
    chk = units["check_date"].to_numpy()
    chk_filled = np.where(pd.isna(chk), np.datetime64("2262-01-01"), chk).astype("datetime64[ns]")
    reg_m = units["reg"].dt.to_period("M")
    chk_m = units["check_date"].dt.to_period("M")
    days = (units["check_date"] - units["reg"]).dt.days
    months = pd.period_range(RUECK_FROM, stand_ts.to_period("M"), freq="M")
    rows = []
    for m in months:
        t = min(m.to_timestamp(how="end").normalize(), stand_ts)
        t64 = np.datetime64(t)
        open_mask = (reg <= t64) & (chk_filled > t64)
        aged_mask = open_mask & (reg <= np.datetime64(t - pd.Timedelta(days=RUECK_AGE_DAYS)))
        new_mask = (reg_m == m).to_numpy()
        done_mask = (chk_m == m).to_numpy()
        med = days[done_mask].groupby(codes[done_mask]).median()
        frame = pd.DataFrame({
            "code": np.arange(n_ops), "month": str(m),
            "new": np.bincount(codes[new_mask], minlength=n_ops),
            "done": np.bincount(codes[done_mask], minlength=n_ops),
            "open": np.bincount(codes[open_mask], minlength=n_ops),
            "open60": np.bincount(codes[aged_mask], minlength=n_ops),
        })
        frame["median_done"] = frame["code"].map(med)
        rows.append(frame)
    res = pd.concat(rows, ignore_index=True)
    names = units.groupby("op_nr")["op_name"].agg(lambda s_: s_.dropna().iat[0] if s_.notna().any() else None)
    states = units.groupby("op_nr")["state"].agg(lambda s_: s_.mode().iat[0] if s_.notna().any() else None)
    total = units.groupby("op_nr").size()
    keys = pd.Series(ops[res["code"]]).str.split("\x1f", n=1, expand=True)
    res["op_nr"], res["level"] = keys[0].to_numpy(), keys[1].to_numpy()
    res = res[(res[["new", "done", "open"]].sum(axis=1) > 0) | (res["month"] == res["month"].max())]
    res["op_name"] = res["op_nr"].map(names)
    res["state"] = res["op_nr"].map(states)
    res = res[res["op_nr"].map(total) >= (RUECK_MIN_UNITS if min_units is None else min_units)].dropna(subset=["op_name"])
    log(f"Rückstau-Zeitreihe: {res['op_nr'].nunique():,} Netzbetreiber × {len(months)} Monate.")
    return res


def rueckstau_all(con: sqlite3.Connection, stand: date) -> pd.DataFrame:
    """Rückstau je Technologie berechnen (spart Arbeitsspeicher) und anschließend zusammenführen."""
    parts = []
    for tech in TABLES:
        units = load_check_units(con, RUECK_SINCE, [tech])
        if units.empty:
            continue
        r = rueckstau(units, stand, min_units=0)
        r["w"] = r["median_done"] * r["done"]
        parts.append(r)
        del units
    if not parts:
        return pd.DataFrame()
    res = pd.concat(parts, ignore_index=True)
    keys = ["op_nr", "level", "month"]
    out = res.groupby(keys, as_index=False, observed=True)[["new", "done", "open", "open60", "w"]].sum()
    out["median_done"] = out["w"] / out["done"].where(out["done"] > 0)
    info = res.groupby("op_nr", observed=True).agg(op_name=("op_name", "first"), state=("state", "first"))
    out = out.join(info, on="op_nr")
    total = out.groupby("op_nr")["new"].sum() + out[out["month"] == out["month"].min()].groupby("op_nr")["open"].sum()
    keep = total[total >= RUECK_MIN_UNITS].index
    out = out[out["op_nr"].isin(keep)]
    log(f"Rückstau-Zeitreihe gesamt: {out['op_nr'].nunique():,} Netzbetreiber.")
    return out.drop(columns="w")


def write_rueckstau(res: pd.DataFrame, out_dir: Path, stand: date) -> Path | None:
    if res.empty:
        return None
    out = pd.DataFrame({
        "Monat": res["month"], "Netzbetreiber": res["op_name"], "Netzbetreiber MaStR-Nr": res["op_nr"],
        "Bundesland": res["state"], "Spannungsebene": res["level"], "Neu registriert": res["new"], "Prüfungen abgeschlossen": res["done"],
        "Offen gesamt": res["open"], f"Offen > {RUECK_AGE_DAYS} Tage": res["open60"],
        "Prüfdauer Median abgeschlossen (Tage)": res["median_done"].round(1), "Stand": stand.isoformat(),
    })
    path = out_dir / RUECK_FILE
    out.to_csv(path, sep=";", index=False, encoding="utf-8", compression="gzip")
    log(f"Rückstau gespeichert: {path} ({len(out):,} Zeilen).")
    return path


def write_pruefdauer(frames: list[pd.DataFrame], out_dir: Path, stand: date) -> Path | None:
    df = pd.concat([f for f in frames if not f.empty], ignore_index=True) if any(not f.empty for f in frames) else pd.DataFrame()
    if df.empty:
        return None
    df = df.dropna(subset=["op_name"])
    df["rank"] = df.groupby("technology")["median"].rank(method="first").astype(int)
    out = pd.DataFrame({
        "Rang": df["rank"], "Netzbetreiber": df["op_name"], "Netzbetreiber MaStR-Nr": df["op_nr"],
        "Bundesland": df["state"], "Stand": stand.isoformat(), "Technologie": df["technology"],
        "Prüfdauer Median (Tage)": df["median"].round(1), "Prüfdauer Q25 (Tage)": df["q25"].round(1),
        "Prüfdauer Q75 (Tage)": df["q75"].round(1), "Ungeprüft-Anteil (%)": df["unchecked"].round(1),
        "Geprüfte Anlagen": df["n"].astype(int),
        "Quelle": "Eigene Auswertung des Marktstammdatenregisters (© Bundesnetzagentur, dl-de/by-2-0)",
    })
    path = out_dir / PRUEF_FILE
    if path.exists():  # Historie behalten: frühere Stände bleiben, pro Monat nur der jüngste Stand
        old = pd.read_csv(path, sep=";", dtype=str)
        old = old[pd.to_datetime(old["Stand"]).dt.to_period("M") != pd.Timestamp(stand).to_period("M")]
        out = pd.concat([old, out.astype(str)], ignore_index=True)
    out.to_csv(path, sep=";", index=False, encoding="utf-8", compression="gzip")
    log(f"Prüfdauer gespeichert: {path} ({len(out):,} Zeilen inkl. Historie).")
    return path


BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36")


def mastr_version(when, use_version: str = "current") -> str:
    """MaStR-Versionsnummer nach festem Release-Zyklus (Releases am 1. April und 1. Oktober, wirksam ab Folgetag)."""
    year, release = when.tm_year, 1
    if when.tm_mon < 4 or (when.tm_mon == 4 and when.tm_mday == 1):
        year, release = year - 1, 2
    elif when.tm_mon > 10 or (when.tm_mon == 10 and when.tm_mday > 1):
        release = 2
    if use_version == "before":
        year, release = (year - 1, 2) if release == 1 else (year, 1)
    return f"{year % 100}.{release}"


def export_url(when, use_version: str = "current") -> str:
    """Öffentliche Download-Adresse des Gesamtdatenexports (Schema seit 2024, wie in open-mastr)."""
    return (f"https://download.marktstammdatenregister.de/Gesamtdatenexport_"
            f"{when.tm_year:04d}{when.tm_mon:02d}{when.tm_mday:02d}_{mastr_version(when, use_version)}.zip")


def predownload_export(output_dir: str, attempts: int = 6) -> Path:
    """Lädt den Gesamtdatenexport robust herunter (Wiederholungen, Fortsetzen, Vortags-Dateien).

    Die Datei wird dort abgelegt, wo open-mastr sie erwartet; open-mastr lädt dann nicht erneut.
    """
    import time
    import zipfile
    from datetime import datetime, timedelta

    import requests

    today = datetime.now()
    target = Path(output_dir) / "data" / "xml_download" / f"Gesamtdatenexport_{today:%Y%m%d}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and zipfile.is_zipfile(target):
        log(f"Export bereits vorhanden: {target}")
        return target

    urls = []
    for days_back in (0, 1, 2):
        when = (today - timedelta(days=days_back)).timetuple()
        for version in ("current", "before"):
            url = export_url(when, version)
            if url not in urls:
                urls.append(url)

    part = target.with_suffix(".part")
    last_error = "unbekannt"
    for url in urls:
        for attempt in range(1, attempts + 1):
            headers = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
            done = part.stat().st_size if part.exists() else 0
            if done:
                headers["Range"] = f"bytes={done}-"
            try:
                log(f"Download {url} (Versuch {attempt}/{attempts}, bereits {done / 1e6:.0f} MB)")
                with requests.get(url, headers=headers, stream=True, timeout=(30, 300)) as r:
                    if r.status_code == 404:
                        last_error = "404"
                        break  # nächste URL
                    if r.status_code == 200 and done:
                        part.unlink()  # Server ignoriert Range -> neu beginnen
                    r.raise_for_status()
                    total = done + int(r.headers.get("Content-Length", 0) or 0)
                    start, got, next_log = time.monotonic(), 0, 0.0
                    with part.open("ab") as fh:
                        for chunk in r.iter_content(chunk_size=8 << 20):
                            fh.write(chunk)
                            got += len(chunk)
                            if time.monotonic() >= next_log:  # Fortschritt etwa jede Minute ins Protokoll
                                speed = got / max(time.monotonic() - start, 1) / 1e6
                                of = f" von {total / 1e9:.2f} GB" if total > done else ""
                                log(f"  {(done + got) / 1e9:.2f} GB{of} geladen ({speed:.1f} MB/s)")
                                next_log = time.monotonic() + 60
                if zipfile.is_zipfile(part):
                    part.rename(target)
                    log(f"Download abgeschlossen: {target.stat().st_size / 1e9:.2f} GB")
                    return target
                last_error = "Datei unvollständig"
            except requests.RequestException as exc:
                last_error = f"{exc.__class__.__name__}: {exc}"
                log(f"Fehler: {last_error}")
            time.sleep(min(30 * 2 ** (attempt - 1), 600))
    raise SystemExit(
        "FEHLER: Der MaStR-Gesamtdatenexport konnte nicht geladen werden "
        f"(letzter Fehler: {last_error}). Möglicherweise lässt der Server Verbindungen aus diesem Netz nicht zu. "
        "Alternative: das Skript lokal ausführen: python scripts/prepare_mastr.py --download"
    )


def run(db_path: Path, since: str, out: Path, min_checked: int = 150, stand: date | None = None) -> None:
    con = sqlite3.connect(str(db_path))
    build_operator_lookup(con)
    stand = stand or date.today()
    out.parent.mkdir(parents=True, exist_ok=True)
    write_pruefdauer([pruefdauer(con, tech, stand, min_checked) for tech in TABLES], out.parent, stand)
    write_rueckstau(rueckstau_all(con, stand), out.parent, stand)
    frames = [aggregate(con, tech, since) for tech in TABLES]
    df = pd.concat(frames, ignore_index=True)
    df["size_class"] = df["size_class"].str[3:]
    df = df.rename(columns={
        "op_name": "Netzbetreiber", "op_nr": "Netzbetreiber MaStR-Nr", "state": "Bundesland", "district": "Landkreis",
        "comm_m": "Inbetriebnahmemonat", "reg_m": "Registrierungsmonat", "technology": "Technologie",
        "subtype": "Untertyp", "status": "Status", "size_class": "Größenklasse", "n_units": "Anzahl Einheiten",
        "mw": "Leistung MW",
    })
    # Ohne Landkreis verdichten: halbiert die Datei und den Arbeitsspeicherbedarf der App (Streamlit Cloud: max. 2,7 GB)
    keys = [c for c in df.columns if c not in ("Anzahl Einheiten", "Leistung MW", "Landkreis")]
    df = df.groupby(keys, dropna=False, as_index=False, sort=False)[["Anzahl Einheiten", "Leistung MW"]].sum()
    df["Leistung MW"] = df["Leistung MW"].round(4)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, sep=";", index=False, encoding="utf-8", compression="gzip")
    meta = {
        "quelle": "Marktstammdatenregister (Gesamtdatenexport), © Bundesnetzagentur, dl-de/by-2-0",
        "verarbeitet_am": date.today().isoformat(),
        "zeitraum_ab": since,
        "zeilen": len(df),
        "einheiten": int(df["Anzahl Einheiten"].sum()),
    }
    out.with_name("mastr_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Fertig: {out} ({out.stat().st_size / 1e6:.1f} MB, {len(df):,} Zeilen).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--download", action="store_true", help="aktuellen Gesamtdatenexport über open-mastr laden")
    ap.add_argument("--db", type=Path, help="Pfad zu einer vorhandenen open-mastr SQLite-Datenbank")
    ap.add_argument("--since", default="2023-01-01")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--min-checked", type=int, default=150, help="Mindestzahl geprüfter Anlagen je Netzbetreiber")
    ap.add_argument("--nur-rueckstau", action="store_true", help="nur mastr_rueckstau.csv.gz neu berechnen (schnell)")
    args = ap.parse_args()
    if args.download:
        from open_mastr import Mastr  # erst hier importieren: nur für den Download nötig

        db = Mastr()
        predownload_export(db.output_dir)
        db.download(data=["storage", "solar", "wind", "grid", "market"], bulk_cleansing=True)
        db_path = Path(str(db.engine.url).replace("sqlite:///", ""))
    elif args.db:
        db_path = args.db.expanduser()
    else:
        ap.error("Bitte --download oder --db angeben.")
        return
    if not db_path.exists():
        sys.exit(f"FEHLER: Datenbank {db_path} nicht gefunden.")
    if args.nur_rueckstau:
        con = sqlite3.connect(str(db_path))
        build_operator_lookup(con)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        write_rueckstau(rueckstau_all(con, date.today()), args.out.parent, date.today())
        return
    run(db_path, args.since, args.out, args.min_checked)


if __name__ == "__main__":
    main()
