"""Globale Filter (Sidebar), Beobachtungsliste und URL-Parameter.

Datenschutz: Die Beobachtungsliste existiert nur in der laufenden Browser-Sitzung
(st.session_state) und optional im Link (Query-Parameter "nb"). Sie wird nicht
dauerhaft gespeichert, nicht protokolliert und nicht mit einem Auswahlgrund versehen.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd
import streamlit as st

from src.metrics import capacity_classes, capacity_classes_units
from src.name_matching import search_operators
from src.utils import TECHNOLOGIES, fmt_month, fmt_number, settings

QP_KEY = "nb"  # neutraler Query-Parameter für ausgewählte Netzbetreiber
TECH_OPTIONS = ["Alle"] + TECHNOLOGIES
VIEW_ABS = "Absolute Werte"
VIEW_IDX = "Normalisierte Entwicklung (Start = 100)"


@dataclass
class FilterState:
    start: pd.Timestamp
    end: pd.Timestamp
    window_months: int = 3
    search: str = ""
    watchlist: list[str] = field(default_factory=list)
    only_watchlist: bool = True
    states: list[str] = field(default_factory=list)
    districts: list[str] = field(default_factory=list)
    technology: str = "Alle"
    voltage_levels: list[str] = field(default_factory=list)
    statuses: list[str] = field(default_factory=list)
    cap_classes: list[str] = field(default_factory=list)
    top_n: int | None = 20
    min_requests: int = 0
    min_mw: float = 0.0
    only_matched: bool = False
    view_mode: str = VIEW_ABS
    mastr_basis: str = "Inbetriebnahme"
    include_planned: bool = False

    @property
    def selection_active(self) -> bool:
        return bool(self.watchlist) and self.only_watchlist

    def key(self) -> str:
        data = asdict(self)
        data["start"], data["end"] = str(self.start), str(self.end)
        return repr(sorted(data.items()))

    def context_slug(self) -> str:
        parts = [self.technology.lower() if self.technology != "Alle" else "alle-technologien",
                 f"{self.start:%Y-%m}-bis-{self.end:%Y-%m}"]
        if self.selection_active:
            parts.append(f"auswahl-{len(self.watchlist)}")
        if self.states:
            parts.append(f"{len(self.states)}-bundeslaender")
        return "_".join(parts).replace("ä", "ae").replace("ü", "ue").replace("ö", "oe")


# ---------------------------------------------------------------------------
# Beobachtungsliste
# ---------------------------------------------------------------------------
def max_watchlist() -> int:
    return int(settings().get("watchlist", {}).get("max_operators", 20))


def init_watchlist(names: list[str]) -> None:
    """Initialisiert die Auswahl einmalig aus dem Link (Query-Parameter)."""
    if "watchlist" in st.session_state:
        st.session_state.watchlist = [n for n in st.session_state.watchlist if n in names]
        return
    try:
        from_url = st.query_params.get_all(QP_KEY)
    except Exception:  # noqa: BLE001
        from_url = []
    st.session_state.watchlist = [n for n in dict.fromkeys(from_url) if n in names][: max_watchlist()]


def sync_query_params() -> None:
    """Schreibt die aktuelle Auswahl in die URL, damit die Ansicht per Link teilbar ist."""
    selected = st.session_state.get("watchlist", [])
    try:
        if selected:
            if st.query_params.get_all(QP_KEY) != selected:
                st.query_params[QP_KEY] = selected
        elif QP_KEY in st.query_params:
            del st.query_params[QP_KEY]
    except Exception:  # noqa: BLE001 - URL-Sync ist optional
        pass


def add_to_watchlist(names: list[str]) -> None:
    current = list(st.session_state.get("watchlist", []))
    for name in names:
        if name not in current and len(current) < max_watchlist():
            current.append(name)
    st.session_state.watchlist = current


def remove_from_watchlist(name: str) -> None:
    st.session_state.watchlist = [n for n in st.session_state.get("watchlist", []) if n != name]


def clear_watchlist() -> None:
    st.session_state.watchlist = []


def _add_visible(visible: list[str]) -> None:
    add_to_watchlist(visible)


def _save_preset() -> None:
    name = (st.session_state.get("preset_name") or "").strip()
    if name and st.session_state.get("watchlist"):
        st.session_state.setdefault("presets", {})[name] = list(st.session_state.watchlist)
        st.session_state.preset_name = ""


def _load_preset() -> None:
    name = st.session_state.get("preset_choice")
    presets = st.session_state.get("presets", {})
    if name in presets:
        st.session_state.watchlist = list(presets[name])[: max_watchlist()]


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
def _month_options(ds) -> list[pd.Timestamp]:
    months = []
    if not ds.gfk.empty:
        months += [ds.gfk["month"].min(), ds.gfk["month"].max()]
    if not ds.mastr.empty:
        ref = ds.mastr["commissioning_date"].fillna(ds.mastr["registration_date"])
        today = pd.Timestamp.today()
        ref = ref[ref <= today]
        if not ref.empty:
            months += [ref.min(), ref.max()]
    months = [pd.Timestamp(m).to_period("M").to_timestamp() for m in months if pd.notna(m)]
    if not months:
        end = pd.Timestamp.today().to_period("M").to_timestamp()
        return list(pd.date_range(end - pd.DateOffset(months=23), end, freq="MS"))
    lo, hi = min(months), max(months)
    lo = max(lo, pd.Timestamp("2010-01-01"))
    lo = min(lo, hi - pd.DateOffset(months=11))  # mindestens 12 Monate zur Auswahl
    return list(pd.date_range(lo, hi, freq="MS"))


def _default_range(ds, options: list[pd.Timestamp]) -> tuple[pd.Timestamp, pd.Timestamp]:
    end = options[-1]
    start = end - pd.DateOffset(months=23)  # Standard: letzte 24 Monate
    start = max(pd.Timestamp(start), options[0])
    return start, end


def render_sidebar(ds) -> FilterState:
    from src import bottleneck as bn
    from src.data_loader import MODE_DEMO

    cfg = settings()
    bn_ops = bn.load(st.session_state.get("data_mode") == MODE_DEMO)
    names = sorted(set(ds.operator_names) | set(bn_ops["operator"].dropna().unique() if not bn_ops.empty else []))
    init_watchlist(names)

    options = _month_options(ds)
    default = _default_range(ds, options)
    if st.session_state.get("_range_mode") != st.session_state.get("data_mode"):
        st.session_state.pop("f_range", None)  # neue Datenbasis -> Zeitraum neu setzen
        st.session_state["_range_mode"] = st.session_state.get("data_mode")
    current = st.session_state.get("f_range")
    if isinstance(current, (tuple, list)) and len(current) == 2 and (
            pd.Timestamp(current[0]) not in options or pd.Timestamp(current[1]) not in options):
        del st.session_state["f_range"]  # Zeitraum passt nicht mehr zu den geladenen Daten

    with st.sidebar:
        st.markdown("### Filter")
        with st.expander("Zeitraum für Zubau-Auswertungen", expanded=False):
            rng = st.select_slider(
                "Zeitraum von/bis", options=options, value=st.session_state.get("f_range", default),
                format_func=fmt_month, key="f_range",
                help="Gilt für Zubau- und Trendauswertungen (Markttrends). Überlastungskennzahlen beziehen sich immer auf "
                     "den Datenstand (Kapazität: 12 Monate, Zugang: 3 Monate).",
            )
            win_opts = cfg.get("analysis", {}).get("window_options", [1, 3, 6, 12])
            window = st.selectbox(
                "Aktueller Vergleichszeitraum", win_opts,
                index=win_opts.index(cfg.get("analysis", {}).get("default_window_months", 3)) if cfg.get("analysis", {}).get("default_window_months", 3) in win_opts else 0,
                format_func=lambda m: f"letzte {m} Monat{'e' if m > 1 else ''}", key="f_window",
                help="'Aktuell' = letzte Monate des gewählten Zeitraums. Vorperiode = gleich lange Periode davor; "
                     "Vorjahr = gleicher Zeitraum zwölf Monate früher.",
            )

        with st.expander("Netzbetreiber", expanded=True):
            search = st.text_input("Netzbetreiber-Suche", key="f_search", placeholder="z. B. West, Bayern …",
                                   help="Sucht nach Namensbestandteilen; kleine Tippfehler werden toleriert.")
            threshold = cfg.get("name_matching", {}).get("search_threshold", 80)
            visible = search_operators(search, names, threshold=threshold) if search else names
            if search:
                st.caption(f"{len(visible)} Treffer")
            ms_options = sorted(set(visible) | set(st.session_state.watchlist))
            st.multiselect(
                "Beobachtungsliste (Netzbetreiber-Auswahl)", ms_options, key="watchlist",
                max_selections=max_watchlist(), placeholder="Netzbetreiber auswählen …",
                help=f"1 bis {max_watchlist()} Netzbetreiber. Die Auswahl gilt auf allen Seiten und wird nicht gespeichert.",
            )
            c1, c2 = st.columns(2)
            c1.button("Alle sichtbaren auswählen", on_click=_add_visible, args=(visible,), width="stretch",
                      help=f"Fügt die sichtbaren Suchtreffer hinzu (max. {max_watchlist()}).")
            c2.button("Auswahl löschen", on_click=clear_watchlist, width="stretch")
            only_wl = st.toggle("Nur ausgewählte Netzbetreiber anzeigen", value=True, key="f_only_wl",
                                disabled=not st.session_state.watchlist)
            with st.popover("Auswahl merken (nur diese Sitzung)", width="stretch"):
                st.caption("Gemerkte Auswahlen bestehen nur, solange dieser Browser-Tab geöffnet ist.")
                st.text_input("Name", key="preset_name", placeholder="z. B. Vergleich Nord")
                st.button("Aktuelle Auswahl merken", on_click=_save_preset)
                presets = st.session_state.get("presets", {})
                if presets:
                    st.selectbox("Gemerkte Auswahl", list(presets), key="preset_choice")
                    st.button("Laden", on_click=_load_preset)

        with st.expander("Region & Technologie", expanded=False):
            states = sorted(set(ds.gfk["state"].dropna()) | set(ds.mastr["state"].dropna()))
            sel_states = st.multiselect("Bundesland", states, key="f_states", placeholder="Alle")
            districts = sorted(ds.mastr.loc[ds.mastr["state"].isin(sel_states) if sel_states else slice(None), "district"].dropna().unique())
            sel_districts = st.multiselect("Landkreis", districts, key="f_districts", placeholder="Alle",
                                           help="Wirkt auf Registerdaten (MaStR). Netzanschlussdaten enthalten meist keinen Landkreis.") if districts else []
            tech = st.selectbox("Technologie", TECH_OPTIONS, key="f_tech")
            levels = sorted(ds.gfk["voltage_level"].dropna().unique())
            sel_levels = st.multiselect("Netzebene", levels, key="f_levels", placeholder="Alle") if levels else []
            statuses = sorted(ds.gfk["status"].dropna().unique())
            sel_status = st.multiselect("Status des Vorgangs", statuses, key="f_status", placeholder="Alle") if statuses else []
            cap_labels = [c[2] for c in cfg.get("capacity_classes", [])]
            sel_caps = st.multiselect("Leistungsklasse", cap_labels, key="f_caps", placeholder="Alle",
                                      help="Register: Leistung je Einheit. Netzanschlussdaten: durchschnittliche Leistung je Vorgang (pro Zeile).")

        with st.expander("Schwellenwerte & Darstellung", expanded=False):
            top_label = st.radio("Anzahl im Ranking", ["Top 10", "Top 20", "Top 50", "Alle"], index=1, horizontal=True, key="f_top")
            min_req = st.number_input("Mindestanzahl Vorgänge (aktueller Zeitraum)", min_value=0, value=0, step=5, key="f_minreq")
            min_mw = st.number_input("Mindestleistung angefragt (MW, aktueller Zeitraum)", min_value=0.0, value=0.0, step=1.0, key="f_minmw")
            only_matched = st.checkbox("Nur Registerdaten mit sicherer Netzbetreiberzuordnung", key="f_matched",
                                       help="Blendet Einheiten mit unsicherer oder fehlender Netzbetreiberzuordnung aus.")
            view = st.radio("Darstellung", [VIEW_ABS, VIEW_IDX], key="f_view")
            basis = st.radio("Bezugsdatum Register", ["Inbetriebnahme", "Registrierung"], key="f_basis", horizontal=True,
                             help="Zeitliche Zuordnung von Anlagen aus dem Marktstammdatenregister.")
            planned = st.checkbox("Geplante Einheiten einbeziehen", key="f_planned",
                                  help="Standard: nur installierte Einheiten (ohne Status 'In Planung').")

    top_map = {"Top 10": 10, "Top 20": 20, "Top 50": 50, "Alle": None}
    return FilterState(
        start=pd.Timestamp(rng[0]), end=pd.Timestamp(rng[1]), window_months=int(window), search=search or "",
        watchlist=list(st.session_state.watchlist), only_watchlist=bool(only_wl), states=sel_states,
        districts=sel_districts, technology=tech, voltage_levels=sel_levels, statuses=sel_status,
        cap_classes=sel_caps, top_n=top_map[top_label], min_requests=int(min_req), min_mw=float(min_mw),
        only_matched=bool(only_matched), view_mode=view, mastr_basis=basis, include_planned=bool(planned),
    )


# ---------------------------------------------------------------------------
# Anwendung der Filter
# ---------------------------------------------------------------------------
def filter_gfk(gfk: pd.DataFrame, f: FilterState, operator_states: pd.Series | None = None) -> pd.DataFrame:
    """Alle Filter außer Zeitraum und Netzbetreiber-Auswahl (Zeitfenster werden in metrics berechnet)."""
    if gfk.empty:
        return gfk
    df = gfk
    if f.states:
        state = df["state"]
        if operator_states is not None:
            state = state.fillna(df["operator"].map(operator_states))
        df = df[state.isin(f.states)]
    if f.technology != "Alle":
        df = df[df["technology"] == f.technology]
    if f.voltage_levels:
        df = df[df["voltage_level"].isin(f.voltage_levels)]
    if f.statuses:
        df = df[df["status"].isin(f.statuses)]
    if f.cap_classes:
        per_request = df["capacity_mw"] / df["requests"].where(df["requests"] > 0)
        df = df[capacity_classes(per_request).isin(f.cap_classes)]
    return df


def filter_mastr(mastr_m: pd.DataFrame, f: FilterState) -> pd.DataFrame:
    if mastr_m.empty:
        return mastr_m
    df = mastr_m
    if f.states:
        df = df[df["state"].isin(f.states)]
    if f.districts:
        df = df[df["district"].isin(f.districts)]
    if f.technology != "Alle":
        df = df[df["technology"] == f.technology]
    if f.cap_classes:
        df = df[capacity_classes_units(df).isin(f.cap_classes)]
    if f.only_matched:
        df = df[df["match_status"] == "automatisch"]
    return df


def apply_selection(df: pd.DataFrame, f: FilterState, col: str = "operator") -> pd.DataFrame:
    if not f.selection_active or df.empty:
        return df
    return df[df[col].isin(f.watchlist)]


def apply_table_filters(table: pd.DataFrame, f: FilterState) -> pd.DataFrame:
    if table.empty:
        return table
    t = apply_selection(table, f)
    if f.min_requests > 0:
        t = t[t["requests_current"].fillna(0) >= f.min_requests]
    if f.min_mw > 0:
        t = t[t["capacity_current_mw"].fillna(0) >= f.min_mw]
    if f.search and not f.selection_active:
        hits = set(search_operators(f.search, t["operator"].tolist(), threshold=settings().get("name_matching", {}).get("search_threshold", 80)))
        t = t[t["operator"].isin(hits)]
    return t


def describe_filters(f: FilterState) -> list[str]:
    """Kurzbeschreibung der aktiven Filter für die Anzeige oberhalb des Inhalts."""
    items = [f"Zeitraum: {fmt_month(f.start)} – {fmt_month(f.end)}",
             f"Aktuell: letzte {f.window_months} Monat{'e' if f.window_months > 1 else ''}"]
    if f.selection_active:
        items.append(f"Auswahl: {len(f.watchlist)} Netzbetreiber")
    elif f.search:
        items.append(f"Suche: „{f.search}“")
    if f.technology != "Alle":
        items.append(f"Technologie: {f.technology}")
    if f.states:
        items.append("Bundesland: " + (", ".join(f.states) if len(f.states) <= 3 else f"{len(f.states)} ausgewählt"))
    if f.districts:
        items.append(f"Landkreise: {len(f.districts)}")
    if f.voltage_levels:
        items.append("Netzebene: " + ", ".join(f.voltage_levels))
    if f.statuses:
        items.append("Status: " + ", ".join(f.statuses))
    if f.cap_classes:
        items.append("Leistungsklasse: " + ", ".join(f.cap_classes))
    if f.min_requests:
        items.append(f"min. {f.min_requests} Vorgänge")
    if f.min_mw:
        items.append(f"min. {fmt_number(f.min_mw, 1)} MW")
    if f.only_matched:
        items.append("nur sichere Zuordnung")
    if f.include_planned:
        items.append("inkl. geplanter Einheiten")
    items.append(f"Register-Bezug: {f.mastr_basis}")
    return items


def as_dict(f: FilterState) -> dict[str, Any]:
    return {"Aktive Filter": " | ".join(describe_filters(f))}
