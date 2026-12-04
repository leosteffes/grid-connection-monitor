"""Gemeinsamer Analysekontext für alle Seiten (einmal je Lauf berechnet, gecacht)."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import streamlit as st

from src import metrics
from src.data_loader import Datasets
from src.filters import FilterState, apply_selection, apply_table_filters, filter_gfk, filter_mastr


@dataclass
class Context:
    ds: Datasets
    f: FilterState
    win: metrics.Windows
    gfk: pd.DataFrame          # gefiltert (ohne Zeitraum/Auswahl) - Basis für Zeitfenster
    mastr: pd.DataFrame        # gefiltert inkl. ref_month (ohne Zeitraum/Auswahl)
    table_all: pd.DataFrame    # alle Netzbetreiber; GPI relativ zu allen berechnet
    gfk_view: pd.DataFrame     # wie gfk, eingeschränkt auf Auswahl (falls aktiv)
    mastr_view: pd.DataFrame
    table_view: pd.DataFrame   # Auswahl + Schwellenwerte

    @property
    def has_gfk(self) -> bool:
        return not self.ds.gfk.empty

    @property
    def has_mastr(self) -> bool:
        return not self.ds.mastr.empty

    @property
    def snapshot(self) -> bool:
        """True, wenn die Netzanschlussdaten im Zeitraum nur aus einem Stichtagsstand bestehen."""
        if not self.has_gfk or metrics.gfk_mode(self.ds.gfk) != "latest":
            return False
        rng = self.gfk_in_range(view=False)
        return rng.empty or rng["month"].nunique() <= 1

    @property
    def stand(self):
        rng = self.gfk_in_range(view=False)
        return rng["month"].max() if not rng.empty else None

    @property
    def count_label(self) -> str:
        """Bezeichnung der Zählgröße, z. B. „Geprüfte Anlagen“ oder „Vorgänge“."""
        return self.ds.meta.get("gfk", {}).get("count_label") or "Vorgänge"

    def gfk_in_range(self, view: bool = True) -> pd.DataFrame:
        df = self.gfk_view if view else self.gfk
        return df[(df["month"] >= self.win.start) & (df["month"] <= self.win.end)] if not df.empty else df

    def mastr_in_range(self, view: bool = True) -> pd.DataFrame:
        df = self.mastr_view if view else self.mastr
        return df[(df["ref_month"] >= self.win.start) & (df["ref_month"] <= self.win.end)] if not df.empty else df


@st.cache_resource(max_entries=4, show_spinner="Kennzahlen werden berechnet …")
def _compute(ds_token: str, filter_key: str, _ds: Datasets, _f: FilterState):
    op_states = _ds.operators.set_index("operator")["state"] if not _ds.operators.empty else None
    gfk = filter_gfk(_ds.gfk, _f, op_states)
    mastr_m = filter_mastr(metrics.with_ref_month(_ds.mastr, _f.mastr_basis, _f.include_planned), _f)
    win = metrics.make_windows(_f.start, _f.end, _f.window_months)
    table_all = metrics.build_operator_table(gfk, mastr_m, _ds.operators, win)
    return win, gfk, mastr_m, table_all


def build_context(ds: Datasets, f: FilterState) -> Context:
    win, gfk, mastr_m, table_all = _compute(ds.token, f.key(), ds, f)
    return Context(
        ds=ds, f=f, win=win, gfk=gfk, mastr=mastr_m, table_all=table_all,
        gfk_view=apply_selection(gfk, f), mastr_view=apply_selection(mastr_m, f),
        table_view=apply_table_filters(table_all, f),
    )


def get_context() -> Context:
    ctx = st.session_state.get("_ctx")
    if ctx is None:
        st.error("Die Daten konnten nicht geladen werden. Bitte die Seite neu laden.")
        st.stop()
    return ctx
