"""Lädt den MaStR-Gesamtdatenexport und verdichtet ihn auf eine kleine Datei für das Dashboard.

Ergebnis: data/mastr/mastr_aggregiert.csv.gz  (typisch wenige MB statt mehrerer GB)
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
    "grid_nr": ["NetzMastrNummer", "networkMastrNumber"],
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
    con.execute("DROP TABLE IF EXISTS lok_op_nr")
    if op:
        con.execute(f'CREATE TEMP TABLE lok_op_nr AS SELECT "{lok}" AS lok, MIN("{op}") AS op_nr FROM "{gc}" '
                    f'WHERE "{lok}" IS NOT NULL GROUP BY "{lok}"')
    else:
        grid_nr = pick(gc_cols, COLS["grid_nr"], "NetzMastrNummer in Netzanschlusspunkte")
        grids = pick(objs, GRIDS, "Tabelle Netze")
        g_cols = table_columns(con, grids)
        g_nr = pick(g_cols, COLS["grid_nr"] + ["MastrNummer"], "Netz-Nummer in Netze")
        g_op = pick(g_cols, COLS["op_nr"], "NetzbetreiberMastrNummer in Netze")
        con.execute(f'CREATE TEMP TABLE lok_op_nr AS SELECT c."{lok}" AS lok, MIN(g."{g_op}") AS op_nr '
                    f'FROM "{gc}" c JOIN "{grids}" g ON c."{grid_nr}" = g."{g_nr}" '
                    f'WHERE c."{lok}" IS NOT NULL GROUP BY c."{lok}"')
    actors = pick(objs, ACTORS, "Tabelle Marktakteure")
    a_cols = table_columns(con, actors)
    a_nr = pick(a_cols, COLS["actor_nr"], "MastrNummer in Marktakteure")
    a_name = pick(a_cols, COLS["company"], "Firmenname in Marktakteure")
    con.execute("DROP TABLE IF EXISTS lok_op")
    con.execute(f'CREATE TEMP TABLE lok_op AS SELECT l.lok, l.op_nr, a."{a_name}" AS op_name '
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


def run(db_path: Path, since: str, out: Path) -> None:
    con = sqlite3.connect(str(db_path))
    build_operator_lookup(con)
    frames = [aggregate(con, tech, since) for tech in TABLES]
    df = pd.concat(frames, ignore_index=True)
    df["size_class"] = df["size_class"].str[3:]
    df = df.rename(columns={
        "op_name": "Netzbetreiber", "op_nr": "Netzbetreiber MaStR-Nr", "state": "Bundesland", "district": "Landkreis",
        "comm_m": "Inbetriebnahmemonat", "reg_m": "Registrierungsmonat", "technology": "Technologie",
        "subtype": "Untertyp", "status": "Status", "size_class": "Größenklasse", "n_units": "Anzahl Einheiten",
        "mw": "Leistung MW",
    })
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
    args = ap.parse_args()
    if args.download:
        from open_mastr import Mastr  # erst hier importieren: nur für den Download nötig

        db = Mastr()
        db.download(data=["storage", "solar", "wind", "grid", "market"], bulk_cleansing=True)
        db_path = Path(str(db.engine.url).replace("sqlite:///", ""))
    elif args.db:
        db_path = args.db.expanduser()
    else:
        ap.error("Bitte --download oder --db angeben.")
        return
    if not db_path.exists():
        sys.exit(f"FEHLER: Datenbank {db_path} nicht gefunden.")
    run(db_path, args.since, args.out)


if __name__ == "__main__":
    main()
