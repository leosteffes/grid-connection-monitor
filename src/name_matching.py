"""Normalisierung, Zuordnung und tolerante Suche von Netzbetreibernamen."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

import pandas as pd

from src.utils import CONFIG_DIR, fold_text

try:  # RapidFuzz ist optional; ohne Paket wird difflib verwendet.
    from rapidfuzz import fuzz

    HAS_RAPIDFUZZ = True
except ImportError:  # pragma: no cover - Fallback
    import difflib

    HAS_RAPIDFUZZ = False

# Rechtsformen und Füllwörter, die für den Vergleich entfernt werden.
# Reihenfolge: lange Varianten zuerst.
_LEGAL_FORMS = [
    r"gmbh\s*&\s*co\.?\s*kgaa",
    r"gmbh\s*&\s*co\.?\s*kg",
    r"ag\s*&\s*co\.?\s*kg",
    r"se\s*&\s*co\.?\s*kg",
    r"mbh\s*&\s*co\.?\s*kg",
    r"kgaa",
    r"gmbh",
    r"mbh",
    r"ag",
    r"se",
    r"kg",
    r"eg",
    r"e\.?\s*g\.?",
    r"e\.?\s*v\.?",
    r"ug",
    r"ohg",
    r"co",
]
_LEGAL_RE = re.compile(r"(?<![a-z0-9])(" + "|".join(_LEGAL_FORMS) + r")(?![a-z0-9])")
_PUNCT_RE = re.compile(r"[^a-z0-9 ]+")


def normalize_operator_name(name: object) -> str:
    """Erzeugt einen vergleichbaren Schlüssel aus einem Netzbetreibernamen.

    Schritte: Kleinbuchstaben, Umlaute (ä->ae, ß->ss), Rechtsformen entfernen
    (GmbH, AG, SE, GmbH & Co. KG ...), Satzzeichen entfernen, Leerzeichen vereinheitlichen.
    """
    text = fold_text(name)
    if not text:
        return ""
    text = text.replace("+", " ")
    text = _LEGAL_RE.sub(" ", text)
    text = text.replace("&", " ")
    text = _PUNCT_RE.sub(" ", text)
    text = _LEGAL_RE.sub(" ", text)  # zweiter Durchlauf nach Entfernen von Satzzeichen
    return re.sub(r"\s+", " ", text).strip()


def load_alias_table(path: Path | None = None) -> dict[str, str]:
    """Liest die Alias-Tabelle (alias;canonical) und gibt normalisierter Alias -> kanonischer Name zurück."""
    path = path or CONFIG_DIR / "operator_aliases.csv"
    if not path.exists():
        return {}
    try:
        table = pd.read_csv(path, sep=None, engine="python", dtype=str, encoding="utf-8-sig")
    except Exception:  # noqa: BLE001 - defekte Alias-Datei darf App nicht stoppen
        return {}
    cols = {c.lower().strip(): c for c in table.columns}
    if "alias" not in cols or "canonical" not in cols:
        return {}
    result: dict[str, str] = {}
    for alias, canonical in zip(table[cols["alias"]], table[cols["canonical"]]):
        if isinstance(alias, str) and isinstance(canonical, str) and alias.strip() and canonical.strip():
            result[normalize_operator_name(alias)] = canonical.strip()
    return result


# Allgemeine Begriffe, die in vielen Netzbetreibernamen vorkommen. Sie werden beim
# Fuzzy-Vergleich zusätzlich ausgeblendet, damit z. B. "Netzbetreiber Nordost H" und
# "Netzbetreiber Nordost HH" nicht wegen des langen gemeinsamen Präfixes automatisch
# gleichgesetzt werden.
GENERIC_TOKENS = {
    "netzbetreiber", "netz", "netze", "netzgesellschaft", "verteilnetz", "verteilnetze", "stromnetz",
    "stromnetze", "energienetz", "energienetze", "stadtwerke", "energie", "energieversorgung",
    "versorgung", "versorgungsbetriebe", "werke", "strom", "gesellschaft", "service", "der", "die", "und",
}


def _distinctive(norm: str) -> str:
    tokens = [t for t in norm.split() if t not in GENERIC_TOKENS]
    return " ".join(tokens) if tokens else norm


def _ratio(a: str, b: str) -> float:
    if HAS_RAPIDFUZZ:
        return float(fuzz.token_sort_ratio(a, b))
    a_sorted = " ".join(sorted(a.split()))  # pragma: no cover
    b_sorted = " ".join(sorted(b.split()))  # pragma: no cover
    return difflib.SequenceMatcher(None, a_sorted, b_sorted).ratio() * 100  # pragma: no cover


def similarity(a: str, b: str) -> float:
    """Ähnlichkeit 0-100 zweier normalisierter Namen.

    Konservativ: Minimum aus dem Vergleich der vollständigen Namen und dem Vergleich
    der unterscheidenden Namensbestandteile (ohne allgemeine Begriffe wie "Netz", "Stadtwerke").
    """
    if not a or not b:
        return 0.0
    return min(_ratio(a, b), _ratio(_distinctive(a), _distinctive(b)))


def canonicalize_names(names: Iterable[str], aliases: dict[str, str]) -> pd.DataFrame:
    """Vereinheitlicht Namen einer Quelle (z. B. GFK) untereinander.

    Gleiche normalisierte Namen werden zu einem kanonischen Namen zusammengefasst
    (der häufigste bzw. erste Originalname). Aliase haben Vorrang.
    """
    series = pd.Series(list(names), dtype="object").dropna().astype(str).str.strip()
    series = series[series != ""]
    if series.empty:
        return pd.DataFrame(columns=["raw_name", "norm_name", "canonical"])
    frame = pd.DataFrame({"raw_name": series})
    frame["norm_name"] = frame["raw_name"].map(normalize_operator_name)
    counts = frame.groupby(["norm_name", "raw_name"]).size().reset_index(name="n")
    counts = counts.sort_values(["norm_name", "n", "raw_name"], ascending=[True, False, True])
    representative = counts.drop_duplicates("norm_name").set_index("norm_name")["raw_name"]
    unique = frame.drop_duplicates("raw_name").copy()
    unique["canonical"] = unique["norm_name"].map(
        lambda key: aliases.get(key, representative.get(key))
    )
    return unique.reset_index(drop=True)


def match_operators(
    source_names: Iterable[str],
    master_names: Iterable[str],
    aliases: dict[str, str] | None = None,
    auto_threshold: float = 95,
    review_threshold: float = 85,
    source_ids: dict[str, str] | None = None,
    master_ids: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Ordnet Namen einer Quelle einer Stammliste zu.

    Reihenfolge: eindeutige ID -> exakter normalisierter Name -> Alias -> Fuzzy Matching.
    Fuzzy-Treffer unter ``auto_threshold`` werden NICHT automatisch übernommen:
    85-94 = "Prüfbedarf", darunter = "nicht zugeordnet".
    """
    aliases = aliases or {}
    source_ids = source_ids or {}
    master_ids = master_ids or {}
    masters = sorted({str(m).strip() for m in master_names if isinstance(m, str) and str(m).strip()})
    master_norm = {normalize_operator_name(m): m for m in masters}
    id_to_master = {v: k for k, v in master_ids.items() if isinstance(v, str) and v}
    norm_keys = list(master_norm.keys())

    rows = []
    for raw in sorted({str(s).strip() for s in source_names if isinstance(s, str) and str(s).strip()}):
        norm = normalize_operator_name(raw)
        candidate, score, method = None, 0.0, "keine"
        raw_id = source_ids.get(raw)
        if raw_id and raw_id in id_to_master:
            candidate, score, method = id_to_master[raw_id], 100.0, "ID"
        elif norm in master_norm:
            candidate, score, method = master_norm[norm], 100.0, "Name (normalisiert)"
        elif norm in aliases and aliases[norm] in masters:
            candidate, score, method = aliases[norm], 100.0, "Alias-Tabelle"
        elif norm and norm_keys:
            scored = [(k, similarity(norm, k)) for k in norm_keys]
            key, score = max(scored, key=lambda item: item[1])
            candidate = master_norm[key]
            method = "Fuzzy Matching"

        if score >= auto_threshold:
            status = "automatisch"
        elif score >= review_threshold:
            status = "Prüfbedarf"
        else:
            status = "nicht zugeordnet"
        rows.append(
            {
                "source_name": raw,
                "source_norm": norm,
                "candidate": candidate,
                "score": round(score, 1),
                "method": method,
                "status": status,
                "matched_operator": candidate if status == "automatisch" else None,
            }
        )
    return pd.DataFrame(
        rows,
        columns=["source_name", "source_norm", "candidate", "score", "method", "status", "matched_operator"],
    )


def search_operators(query: str, names: Iterable[str], threshold: float = 75, limit: int = 50) -> list[str]:
    """Tolerante Suche: Namensbestandteile und Tippfehler.

    1. Treffer, deren normalisierter Name alle Suchwörter enthält (beste Treffer).
    2. Fuzzy-Teilstring-Treffer ab ``threshold`` (z. B. "Bayren" findet "Bayern").
    """
    names = [n for n in dict.fromkeys(names) if isinstance(n, str)]
    q = normalize_operator_name(query) or fold_text(query)
    if not q:
        return names[:limit]

    def _plain(text: str) -> str:  # "sued" und "sud" gleich behandeln
        return text.replace("ae", "a").replace("oe", "o").replace("ue", "u")

    tokens = [_plain(t) for t in q.split()]
    exact, fuzzy_hits = [], []
    for name in names:
        norm = _plain(normalize_operator_name(name))
        if all(tok in norm for tok in tokens):
            exact.append((0, norm.find(tokens[0]), name))
            continue
        if any(len(tok) < 4 for tok in tokens):
            continue  # sehr kurze Suchbegriffe nur exakt als Namensbestandteil
        if HAS_RAPIDFUZZ:
            score = min(max(fuzz.ratio(tok, w) for w in norm.split()) if norm else 0 for tok in tokens)
            score = max(score, min(fuzz.partial_ratio(tok, norm) for tok in tokens) - 5)
        else:  # pragma: no cover
            score = min(
                max(difflib.SequenceMatcher(None, tok, w).ratio() * 100 for w in norm.split()) for tok in tokens
            )
        if score >= threshold:
            fuzzy_hits.append((-score, name))
    exact.sort()
    fuzzy_hits.sort()
    return ([n for *_, n in exact] + [n for _, n in fuzzy_hits])[:limit]
