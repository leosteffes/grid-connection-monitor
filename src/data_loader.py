"""Einlesen von Dateien (CSV, Excel, ZIP), optionaler Download und Aufbau des Datenmodells.

Importwege:
  A) Manueller Upload (Standard für Quellen ohne stabile API)
  B) Öffentlicher Download-Link (nur wenn in Secrets/Config hinterlegt und rechtlich geprüft)
  C) Offizielle API: bewusst NICHT implementiert, solange keine geeignete, frei nutzbare
     Schnittstelle vorliegt (MaStR-Webdienste erfordern Registrierung + API-Schlüssel).
Ohne Upload/Download werden die synthetischen Beispieldaten verwendet.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from src import data_cleaning as dc
from src.name_matching import canonicalize_names, load_alias_table, match_operators
from src.utils import DATA_DIR, load_yaml, settings

DEMO_FILES = {"gfk": "demo/sample_gfk_data.csv", "mastr": "demo/sample_mastr_data.csv"}
REAL_DIRS = {"gfk": "gfk", "mastr": "mastr"}
SUPPORTED_EXT = (".csv", ".txt", ".xlsx", ".xlsm", ".zip")
MODE_REAL = "Echte Daten"
MODE_DEMO = "Demo (synthetische Daten)"
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024


class DataSourceError(Exception):
    """Verständliche Fehlermeldung für nicht technische Nutzer."""


# ---------------------------------------------------------------------------
# Datei lesen
# ---------------------------------------------------------------------------
def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DataSourceError("Die Datei konnte nicht gelesen werden (unbekannte Zeichenkodierung).")


def _decodes(data: bytes, enc: str) -> bool:
    """Prüft die Kodierung blockweise, ohne die ganze Datei als Text zu kopieren."""
    import codecs

    dec = codecs.getincrementaldecoder(enc)()
    try:
        for i in range(0, len(data), 1 << 22):
            dec.decode(data[i:i + (1 << 22)])
        dec.decode(b"", final=True)
        return True
    except UnicodeDecodeError:
        return False


def _sniff_separator(text: str) -> str:
    sample = "\n".join(text[:20000].splitlines()[:50])
    try:
        return csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:
        counts = {sep: sample.count(sep) for sep in (";", ",", "\t", "|")}
        return max(counts, key=counts.get)


def _fix_header(df: pd.DataFrame) -> pd.DataFrame:
    """Erkennt Titelzeilen oberhalb der eigentlichen Kopfzeile (häufig in Excel-Exporten)."""
    unnamed = sum(str(c).startswith("Unnamed") or str(c).strip() == "" for c in df.columns)
    if len(df.columns) == 0 or unnamed / len(df.columns) < 0.5:
        return df
    for i in range(min(15, len(df))):
        row = df.iloc[i]
        if row.notna().mean() >= 0.6:
            new = df.iloc[i + 1:].copy()
            new.columns = [str(v).strip() if pd.notna(v) else f"Spalte_{j + 1}" for j, v in enumerate(row)]
            return new.reset_index(drop=True)
    return df


def list_sheets(data: bytes, filename: str) -> list[str]:
    """Tabellenblätter einer Excel-Datei bzw. Dateien in einem ZIP-Archiv."""
    name = filename.lower()
    try:
        if name.endswith((".xlsx", ".xlsm")):
            return list(pd.ExcelFile(io.BytesIO(data), engine="openpyxl").sheet_names)
        if name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                return [n for n in zf.namelist() if n.lower().endswith(SUPPORTED_EXT[:-1])]
    except Exception:  # noqa: BLE001
        return []
    return []


def read_table(data: bytes, filename: str, sheet: str | None = None) -> pd.DataFrame:
    """Liest CSV/Excel/ZIP und gibt alle Werte als Text zurück (Typumwandlung erfolgt später)."""
    if not data:
        raise DataSourceError("Die Datei ist leer.")
    name = filename.lower()
    if name.endswith(".gz"):
        import gzip

        try:
            return read_table(gzip.decompress(data), filename[:-3], sheet)
        except OSError as exc:
            raise DataSourceError("Die gz-Datei ist beschädigt.") from exc
    try:
        if name.endswith((".csv", ".txt")):
            head = _decode(data[:20000]) if len(data) > 20000 else _decode(data)
            if not data.strip():
                raise DataSourceError("Die Datei ist leer.")
            sep = _sniff_separator(head)
            # direkt aus den Bytes lesen (spart bei großen Dateien mehrere Kopien im Speicher)
            enc = next((e for e in ("utf-8-sig", "cp1252", "latin-1") if _decodes(data, e)), "latin-1")
            df = pd.read_csv(io.BytesIO(data), sep=sep, dtype=str, keep_default_na=False, na_values=[""],
                             low_memory=False, encoding=enc)
        elif name.endswith((".xlsx", ".xlsm")):
            sheets = list_sheets(data, filename)
            target = sheet if sheet in sheets else (sheets[0] if sheets else 0)
            df = pd.read_excel(io.BytesIO(data), sheet_name=target, dtype=str, engine="openpyxl")
            df = _fix_header(df)
        elif name.endswith(".zip"):
            members = list_sheets(data, filename)
            if not members:
                raise DataSourceError("Das ZIP-Archiv enthält keine CSV- oder Excel-Datei.")
            member = sheet if sheet in members else members[0]
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                inner = zf.read(member)
            return read_table(inner, member)
        elif name.endswith(".xls"):
            raise DataSourceError("Das alte Excel-Format .xls wird nicht unterstützt. Bitte als .xlsx oder .csv speichern.")
        else:
            raise DataSourceError("Unbekanntes Dateiformat. Unterstützt werden CSV, XLSX und ZIP.")
    except DataSourceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Die Datei konnte nicht gelesen werden: {exc}") from exc
    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all")
    if df.empty:
        raise DataSourceError("Die Datei enthält keine Datenzeilen.")
    return df


# ---------------------------------------------------------------------------
# Weg B: öffentlicher Download-Link
# ---------------------------------------------------------------------------
def _secret_download_url(dataset: str) -> str:
    try:
        return str(st.secrets.get("sources", {}).get(f"{dataset}_download_url", "") or "")
    except Exception:  # noqa: BLE001 - keine secrets.toml vorhanden
        return ""


def configured_download_url(dataset: str) -> str:
    return _secret_download_url(dataset) or str(load_yaml("sources.yaml").get(dataset, {}).get("download_url", "") or "")


@st.cache_data(ttl=settings().get("download_cache_ttl_seconds", 86400), show_spinner="Datei wird heruntergeladen …")
def fetch_url(url: str) -> tuple[bytes, str]:
    """Download mit Timeout, Retry (inkl. Rate-Limit/Retry-After) und Größenbegrenzung."""
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    try:
        with session.get(url, timeout=(10, 120), stream=True, headers={"User-Agent": "grid-connection-monitor/1.0"}) as resp:
            if resp.status_code == 429:
                raise DataSourceError("Die Datenquelle meldet zu viele Anfragen (Rate Limit). Bitte später erneut versuchen.")
            resp.raise_for_status()
            chunks, size = [], 0
            for chunk in resp.iter_content(chunk_size=1 << 20):
                size += len(chunk)
                if size > MAX_DOWNLOAD_BYTES:
                    raise DataSourceError("Die Datei ist für die Verarbeitung in der Cloud zu groß. Bitte lokal vorverarbeiten.")
                chunks.append(chunk)
    except DataSourceError:
        raise
    except requests.Timeout as exc:
        raise DataSourceError("Zeitüberschreitung beim Abruf der Datenquelle.") from exc
    except requests.RequestException as exc:
        raise DataSourceError(f"Die Datenquelle ist derzeit nicht erreichbar ({exc.__class__.__name__}).") from exc
    return b"".join(chunks), datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Quellenauflösung
# ---------------------------------------------------------------------------
@dataclass
class SourceSpec:
    dataset: str
    data: bytes
    filename: str
    sheet: str | None
    import_path: str           # "Beispieldaten" | "Manueller Upload" | "Download-Link"
    origin: str
    loaded_at: str
    mapping_override: dict[str, str] | None = None
    synthetic: bool = False

    @property
    def token(self) -> str:
        digest = hashlib.sha1(self.data).hexdigest()[:12]
        return f"{self.dataset}:{digest}:{self.sheet}:{json.dumps(self.mapping_override, sort_keys=True)}"


def data_mode() -> str:
    return st.session_state.get("data_mode", MODE_REAL)


PRUEF_FILE = DATA_DIR / "mastr" / "mastr_pruefdauer.csv.gz"
RUECK_FILE = DATA_DIR / "mastr" / "mastr_rueckstau.csv.gz"


def _real_files(dataset: str) -> list:
    """Netzanschlussdaten: bevorzugt die eigene MaStR-Prüfdauer-Auswertung; GFK-Dateien nur als Rückfall."""
    if dataset == "gfk" and PRUEF_FILE.exists():
        return [PRUEF_FILE]
    folder = DATA_DIR / REAL_DIRS[dataset]
    if not folder.exists():
        return []
    files = [p for p in folder.iterdir() if p.is_file() and p.name.lower().endswith((".csv", ".csv.gz", ".xlsx", ".zip"))
             and p not in (PRUEF_FILE, RUECK_FILE)]
    return sorted(files)


def _combined_bytes(files: list) -> tuple[bytes, str]:
    """Mehrere Dateien (z. B. GFK-Stände) zu einer CSV zusammenführen."""
    if len(files) == 1:
        return files[0].read_bytes(), files[0].name
    frames = [read_table(f.read_bytes(), f.name) for f in files]
    merged = pd.concat(frames, ignore_index=True)
    return merged.to_csv(sep=";", index=False).encode("utf-8"), f"{len(files)} Dateien kombiniert.csv"


def resolve_source(dataset: str) -> SourceSpec | None:
    """Reihenfolge: Upload (Sitzung) -> Demo-Modus -> Dateien in data/<quelle>/ -> Download-Link -> keine Daten."""
    uploads = st.session_state.get("uploads", {})
    up = uploads.get(dataset)
    if up:
        return SourceSpec(dataset, up["bytes"], up["name"], up.get("sheet"), "Manueller Upload",
                          f"Upload: {up['name']}", up["uploaded_at"], up.get("mapping"), synthetic=False)
    if data_mode() == MODE_DEMO:
        path = DATA_DIR / DEMO_FILES[dataset]
        if not path.exists():
            raise DataSourceError(f"Beispieldatei {path.name} fehlt im Ordner data/demo/.")
        loaded = datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
        return SourceSpec(dataset, path.read_bytes(), path.name, None, "Beispieldaten",
                          "Synthetische Beispieldaten (fiktiv)", loaded, None, synthetic=True)
    files = _real_files(dataset)
    if files:
        data, name = _combined_bytes(files)
        loaded = datetime.fromtimestamp(max(f.stat().st_mtime for f in files)).isoformat(timespec="seconds")
        meta_file = DATA_DIR / REAL_DIRS[dataset] / "mastr_meta.json"
        if meta_file.exists():
            try:
                loaded = json.loads(meta_file.read_text(encoding="utf-8")).get("verarbeitet_am", loaded)
            except ValueError:
                pass
        return SourceSpec(dataset, data, name, None, "Datei im Repository",
                          f"data/{REAL_DIRS[dataset]}/: " + ", ".join(f.name for f in files), loaded, None)
    url = configured_download_url(dataset)
    if url:
        try:
            data, fetched = fetch_url(url)
            fname = url.split("?")[0].rsplit("/", 1)[-1] or f"{dataset}.csv"
            return SourceSpec(dataset, data, fname, None, "Download-Link", url, fetched, None, synthetic=False)
        except DataSourceError as exc:
            st.session_state.setdefault("source_errors", {})[dataset] = str(exc)
    return None


# ---------------------------------------------------------------------------
# Datenmodell
# ---------------------------------------------------------------------------
@dataclass
class Datasets:
    gfk: pd.DataFrame
    mastr: pd.DataFrame
    gfk_report: dc.CleaningReport
    mastr_report: dc.CleaningReport
    gfk_mapping: dict[str, str]
    mastr_mapping: dict[str, str]
    gfk_missing: list[str]
    mastr_missing: list[str]
    gfk_columns: list[str]
    mastr_columns: list[str]
    matches: pd.DataFrame
    operators: pd.DataFrame
    meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    token: str = ""

    @property
    def operator_names(self) -> list[str]:
        return self.operators["operator"].tolist() if not self.operators.empty else []


def _empty_gfk() -> pd.DataFrame:
    return pd.DataFrame(columns=dc.GFK_COLUMNS + ["operator"])


def _empty_mastr() -> pd.DataFrame:
    return pd.DataFrame(columns=dc.MASTR_COLUMNS + ["operator", "match_status", "match_score"])


def prepare_gfk(raw: pd.DataFrame | None, mapping_override: dict[str, str] | None):
    if raw is None:
        return _empty_gfk(), dc.CleaningReport("gfk"), {}, [], []
    columns = list(raw.columns)
    mapping = mapping_override or dc.detect_mapping(columns, "gfk")
    mapping = {k: v for k, v in mapping.items() if v in columns}
    missing = dc.missing_required(mapping, "gfk")
    if missing:
        return _empty_gfk(), dc.CleaningReport("gfk", rows_in=len(raw)), mapping, missing, columns
    clean, report = dc.clean_gfk(raw, mapping)
    return clean, report, mapping, [], columns


def prepare_mastr(raw: pd.DataFrame | None, mapping_override: dict[str, str] | None):
    if raw is None:
        return _empty_mastr(), dc.CleaningReport("mastr"), {}, [], []
    columns = list(raw.columns)
    mapping = mapping_override or dc.detect_mapping(columns, "mastr")
    mapping = {k: v for k, v in mapping.items() if v in columns}
    missing = dc.missing_required(mapping, "mastr")
    if missing:
        return _empty_mastr(), dc.CleaningReport("mastr", rows_in=len(raw)), mapping, missing, columns
    clean, report = dc.clean_mastr(raw, mapping)
    return clean, report, mapping, [], columns


def link_sources(gfk: pd.DataFrame, mastr: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Verbindet beide Quellen über normalisierte Netzbetreibernamen (bzw. IDs)."""
    cfg = settings().get("name_matching", {})
    aliases = load_alias_table()
    gfk = gfk.copy()
    mastr = mastr.copy()

    canon = canonicalize_names(gfk["operator_raw"].dropna().tolist(), aliases) if not gfk.empty else pd.DataFrame()
    if not canon.empty:
        gfk["operator"] = gfk["operator_raw"].map(dict(zip(canon["raw_name"], canon["canonical"])))
        masters = sorted(gfk["operator"].dropna().unique())
        master_ids = (
            gfk.dropna(subset=["operator_id"]).drop_duplicates("operator").set_index("operator")["operator_id"].astype(str).to_dict()
            if gfk["operator_id"].notna().any() else {}
        )
    else:
        gfk["operator"] = pd.Series(dtype="object")
        mcanon = canonicalize_names(mastr["operator_raw"].dropna().tolist(), aliases) if not mastr.empty else pd.DataFrame()
        masters = sorted(mcanon["canonical"].dropna().unique()) if not mcanon.empty else []
        master_ids = {}

    if not mastr.empty and mastr["operator_raw"].notna().any():
        source_ids = (
            mastr.dropna(subset=["operator_id", "operator_raw"]).drop_duplicates("operator_raw").set_index("operator_raw")["operator_id"].astype(str).to_dict()
            if mastr["operator_id"].notna().any() else {}
        )
        matches = match_operators(
            mastr["operator_raw"].dropna().unique(), masters, aliases,
            auto_threshold=cfg.get("auto_threshold", 95), review_threshold=cfg.get("review_threshold", 85),
            source_ids=source_ids, master_ids=master_ids,
        )
        units = mastr.groupby("operator_raw").agg(n_units=("n_units", "sum"), mw=("capacity_mw", "sum"))
        matches = matches.merge(units, left_on="source_name", right_index=True, how="left")
        lookup = matches.set_index("source_name")
        mastr["operator"] = mastr["operator_raw"].map(lookup["matched_operator"])
        mastr["match_status"] = mastr["operator_raw"].map(lookup["status"]).fillna("ohne Netzbetreiberangabe")
        mastr["match_score"] = mastr["operator_raw"].map(lookup["score"])
    else:
        matches = pd.DataFrame(columns=["source_name", "source_norm", "candidate", "score", "method", "status", "matched_operator", "n_units", "mw"])
        mastr["operator"] = pd.Series(dtype="object")
        mastr["match_status"] = "ohne Netzbetreiberangabe"
        mastr["match_score"] = pd.Series(dtype=float)

    # Netzbetreiber-Stammliste mit Haupt-Bundesland
    names = sorted(set(masters))
    ops = pd.DataFrame({"operator": names})
    if not ops.empty:
        state_g = gfk.dropna(subset=["operator", "state"]).groupby("operator")["state"].agg(lambda s: s.mode().iat[0]) if not gfk.empty else pd.Series(dtype=object)
        state_m = mastr.dropna(subset=["operator", "state"]).groupby("operator")["state"].agg(lambda s: s.mode().iat[0]) if not mastr.empty else pd.Series(dtype=object)
        ops["state"] = ops["operator"].map(state_g).fillna(ops["operator"].map(state_m))
        ops["in_gfk"] = ops["operator"].isin(set(gfk["operator"].dropna()))
        ops["in_mastr"] = ops["operator"].isin(set(mastr["operator"].dropna()))
    else:
        ops = pd.DataFrame(columns=["operator", "state", "in_gfk", "in_mastr"])
    return gfk, mastr, matches, ops


def _data_stand(df: pd.DataFrame, cols: list[str]) -> Any:
    today = pd.Timestamp.today().normalize()
    values = [df[c][df[c] <= today].max() for c in cols if c in df and df[c].notna().any()]
    values = [v for v in values if pd.notna(v)]
    return max(values) if values else None


def _next_update(spec: SourceSpec) -> str:
    if spec.import_path == "Download-Link":
        ttl = settings().get("download_cache_ttl_seconds", 86400)
        nxt = datetime.fromisoformat(spec.loaded_at) + timedelta(seconds=ttl)
        return nxt.strftime("%d.%m.%Y, %H:%M Uhr") + " (automatischer Neuabruf nach Cache-Ablauf)"
    if spec.import_path == "Manueller Upload":
        return "bei nächstem manuellen Upload (kein automatischer Abruf)"
    if spec.import_path == "Datei im Repository":
        return "bei nächstem Lauf der GitHub Action bzw. nächster Aktualisierung der Datei im Repository"
    return "– (synthetische Beispieldaten, keine Aktualisierung)"


# cache_resource: ein gemeinsames Objekt statt einer Kopie je Seitenaufruf (wichtig für den Arbeitsspeicher).
# Die Datenrahmen werden in der App nicht verändert (pandas Copy-on-Write).
@st.cache_resource(ttl=settings().get("cache_ttl_seconds", 21600), show_spinner="Daten werden aufbereitet …", max_entries=4)
def _build(gfk_token: str, mastr_token: str, _gfk: SourceSpec | None, _mastr: SourceSpec | None) -> Datasets:
    errors: dict[str, str] = {}
    raw = {"gfk": None, "mastr": None}
    for key, spec in (("gfk", _gfk), ("mastr", _mastr)):
        if spec is None:
            continue
        try:
            raw[key] = read_table(spec.data, spec.filename, spec.sheet)
        except DataSourceError as exc:
            errors[key] = str(exc)

    gfk, gfk_rep, gfk_map, gfk_missing, gfk_cols = prepare_gfk(raw["gfk"], _gfk.mapping_override if _gfk else None)
    mastr, m_rep, m_map, m_missing, m_cols = prepare_mastr(raw["mastr"], _mastr.mapping_override if _mastr else None)
    gfk, mastr, matches, ops = link_sources(gfk, mastr)

    srcs = load_yaml("sources.yaml")
    processed = datetime.now().isoformat(timespec="seconds")
    meta = {}
    for key, spec, df, cols in (("gfk", _gfk, gfk, ["month"]), ("mastr", _mastr, mastr, ["registration_date", "commissioning_date"])):
        src_key = "gfk_demo" if key == "gfk" and spec is not None and spec.synthetic else key
        if key == "gfk" and spec is not None and spec.filename == PRUEF_FILE.name:
            src_key = "mastr_pruefdauer"
        info = {**srcs.get(key, {}), **srcs.get(src_key, {})}
        if key == "gfk" and spec is not None and spec.import_path == "Manueller Upload":
            info["count_definition"] = "Vorgänge laut hochgeladener Datei (Spalte für die Anzahl)"
        meta[key] = {
            "name": info.get("name", key),
            "short": info.get("short", key),
            "license": info.get("license", ""),
            "publishable": info.get("publishable", False),
            "info_url": info.get("info_url", ""),
            "count_definition": info.get("count_definition", "Vorgänge"),
            "count_label": info.get("count_label", "Vorgänge"),
            "import_path": spec.import_path if spec else "nicht geladen",
            "origin": spec.origin if spec else "keine Datei vorhanden",
            "filename": spec.filename if spec else "–",
            "loaded_at": spec.loaded_at if spec else None,
            "processed_at": processed,
            "data_stand": _data_stand(df, cols),
            "next_update": _next_update(spec) if spec else "nach Bereitstellung einer Datei (siehe Daten-Import)",
            "synthetic": bool(spec and spec.synthetic),
            "loaded": spec is not None and not df.empty,
            "error": errors.get(key),
            "rows": len(df),
        }
    return Datasets(
        gfk=gfk, mastr=mastr, gfk_report=gfk_rep, mastr_report=m_rep, gfk_mapping=gfk_map, mastr_mapping=m_map,
        gfk_missing=gfk_missing if raw["gfk"] is not None else ([errors["gfk"]] if "gfk" in errors else []),
        mastr_missing=m_missing if raw["mastr"] is not None else ([errors["mastr"]] if "mastr" in errors else []),
        gfk_columns=gfk_cols, mastr_columns=m_cols, matches=matches, operators=ops, meta=meta,
        token=f"{gfk_token}|{mastr_token}",
    )


def get_datasets() -> Datasets:
    """Liefert das aktuelle Datenmodell der Sitzung (gecacht nach Dateiinhalt und Zuordnung)."""
    gfk_spec = resolve_source("gfk")
    mastr_spec = resolve_source("mastr")
    return _build(gfk_spec.token if gfk_spec else "none", mastr_spec.token if mastr_spec else "none", gfk_spec, mastr_spec)
