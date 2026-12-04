"""Wiederkehrende Oberflächenelemente: Kopfbereich, Filteranzeige, Quellenhinweise, KPI-Karten, Tabellen."""
from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from src.filters import describe_filters
from src.utils import COLOR_DARK_BLUE, fmt_date, fmt_datetime, fmt_month, load_yaml, settings

GPI_DISCLAIMER = (
    "Eine hohe Aktivität beziehungsweise ein hoher Grid Pressure Index ist ein analytischer Indikator "
    "und kein Nachweis einer physikalischen Netzüberlastung oder eines Bearbeitungsstaus."
)

BADGES = {
    "fakt": ("Datenwert", "#1F5FA8"),
    "proxy": ("Proxy-Kennzahl", "#B9770E"),
    "modell": ("Modellierter Index", "#7D3C98"),
    "schaetzung": ("Schätzung", "#A04000"),
}

CSS = f"""
<style>
.block-container {{padding-top: 1.6rem; max-width: 1400px;}}
h1, h2, h3 {{color: {COLOR_DARK_BLUE};}}
div[data-testid="stMetric"] {{
    background: #F4F7FB; border: 1px solid #E1E7EF; border-radius: 10px; padding: 10px 14px;
}}
div[data-testid="stMetricLabel"] p {{font-size: 0.85rem; color: #4A5563;}}
div[data-testid="stMetricValue"] {{font-size: 1.6rem;}}
.gcm-card {{background: #F4F7FB; border: 1px solid #E1E7EF; border-radius: 10px; padding: 10px 14px; height: 100%;}}
.gcm-card-label {{font-size: 0.85rem; color: #4A5563; margin-bottom: 4px;}}
.gcm-card-text {{font-size: 1.15rem; line-height: 1.3; color: #1F2933; overflow-wrap: anywhere;}}
.gcm-chips {{display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 10px 0;}}
.gcm-chip {{background: #EAF1FA; color: {COLOR_DARK_BLUE}; border-radius: 12px; padding: 2px 10px;
            font-size: 0.78rem; border: 1px solid #D3E1F2;}}
.gcm-badge {{display: inline-block; border-radius: 4px; padding: 0 6px; font-size: 0.72rem; color: white;
             margin-left: 6px; vertical-align: middle;}}
.gcm-synthetic {{background: #FFF4E5; border: 1px solid #F5C77E; border-radius: 8px; padding: 6px 12px;
                 font-size: 0.85rem; margin-bottom: 8px;}}
@media (max-width: 640px) {{ .block-container {{padding-left: 0.6rem; padding-right: 0.6rem;}} }}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def badge(kind: str) -> str:
    label, color = BADGES[kind]
    return f'<span class="gcm-badge" style="background:{color}">{label}</span>'


def page_header(title: str, description: str | None = None, ctx: Any = None) -> None:
    st.title(title)
    if description:
        st.caption(description)
    if ctx is not None:
        synthetic = [m["short"] for m in ctx.ds.meta.values() if m.get("synthetic")]
        if synthetic:
            st.markdown(
                '<div class="gcm-synthetic">⚠️ Angezeigt werden <b>synthetische, fiktive Beispieldaten</b> '
                f'({", ".join(synthetic)}). Netzbetreibernamen und Zahlen sind erfunden.</div>',
                unsafe_allow_html=True,
            )
        gfk_meta = ctx.ds.meta.get("gfk", {})
        if gfk_meta.get("loaded"):
            st.caption(f"„{ctx.count_label}“ bedeutet hier: **{gfk_meta.get('count_definition')}**.")
        filter_bar(ctx.f, ctx)


def filter_bar(f, ctx: Any = None) -> None:
    items = describe_filters(f)
    if ctx is not None and ctx.snapshot:
        # Stichtagsdaten: Zeitfenster sind bedeutungslos -> Datenstand anzeigen
        items = [f"Datenstand: {fmt_date(ctx.stand)}" if ctx.stand is not None else "Datenstand: –"] + items[2:]
        if not ctx.has_mastr:
            items = [i for i in items if not i.startswith("Register-Bezug")]
    chips = "".join(f'<span class="gcm-chip">{item}</span>' for item in items)
    st.markdown(f'<div class="gcm-chips">{chips}</div>', unsafe_allow_html=True)


def source_box(ctx, datasets: tuple[str, ...] = ("gfk", "mastr"), expanded: bool = False) -> None:
    with st.expander("Datenquellen, Datenstand & Importweg", expanded=expanded):
        rows = []
        for key in datasets:
            m = ctx.ds.meta.get(key, {})
            stand = m.get("data_stand")
            rows.append({
                "Quelle": m.get("name"),
                "Importweg": m.get("import_path"),
                "Herkunft": m.get("origin"),
                "Datenstand (jüngster Wert)": fmt_date(stand) if stand is not None else "–",
                "Letzter erfolgreicher Import": fmt_datetime(m.get("loaded_at")),
                "Nächste vorgesehene Aktualisierung": m.get("next_update"),
                "Lizenz / Nutzung": m.get("license"),
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        for key in datasets:
            err = ctx.ds.meta.get(key, {}).get("error") or st.session_state.get("source_errors", {}).get(key)
            if err:
                st.warning(f"{ctx.ds.meta.get(key, {}).get('short', key)}: {err}")


def mastr_notice(ctx) -> bool:
    """Hinweis, wenn keine Registerdaten geladen sind. Gibt True zurück, wenn Daten vorhanden sind."""
    if ctx.ds.meta.get("mastr", {}).get("loaded"):
        return True
    st.info(
        "Die Zubaudaten aus dem Marktstammdatenregister werden gerade aufbereitet und erscheinen hier nach der "
        "nächsten wöchentlichen Aktualisierung. Zum Ausprobieren der Auswertungen: in der Seitenleiste die "
        "Datenbasis „Demo“ wählen.",
        icon="🗂️",
    )
    return False


def gpi_disclaimer() -> None:
    st.info(GPI_DISCLAIMER, icon="ℹ️")


def empty_state(message: str = "Für die aktuelle Filterauswahl liegen keine Daten vor. Bitte Filter lockern.") -> None:
    st.info(message, icon="🔎")


def text_card(col, label: str, text: str | None, sub: str | None = None, help_text: str | None = None) -> None:
    """KPI-Karte für Textwerte (z. B. Netzbetreibernamen), die umbricht statt abzuschneiden."""
    title = f' title="{help_text}"' if help_text else ""
    sub_html = f'<div style="font-size:0.85rem;color:#2E8B57;margin-top:4px">{sub}</div>' if sub else ""
    col.markdown(
        f'<div class="gcm-card"{title}><div class="gcm-card-label">{label}</div>'
        f'<div class="gcm-card-text">{text or "–"}</div>{sub_html}</div>',
        unsafe_allow_html=True,
    )


def kpi(col, label: str, value: str, delta: str | None = None, help_text: str | None = None,
        delta_color: str = "normal") -> None:
    col.metric(label, value, delta=delta, help=help_text, delta_color=delta_color)


# ---------------------------------------------------------------------------
# Tabellen-Styling (deutsche Zahlenformate, Ampelfarben für GPI)
# ---------------------------------------------------------------------------
def _de(fmt: str):
    def _f(v):
        if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA:
            return "–"
        try:
            text = format(float(v), fmt)
        except (TypeError, ValueError):
            return str(v)
        return text.replace(",", "X").replace(".", ",").replace("X", ".")
    return _f


def _pct(decimals: int = 1, signed: bool = True):
    def _f(v):
        if v is None or pd.isna(v):
            return "–"
        num = float(v) * 100
        sign = "+" if signed and num > 0 else ""
        return sign + format(num, f",.{decimals}f").replace(",", "X").replace(".", ",").replace("X", ".") + " %"
    return _f


def styled_table(df: pd.DataFrame, int_cols=(), mw_cols=(), pct_cols=(), share_cols=(), dec_cols=(),
                 gpi_col: str | None = None, colors: pd.Series | None = None):
    """Formatiert Tabellen mit deutschen Trennzeichen; Sortierung erfolgt auf den Rohwerten."""
    fmt = {}
    fmt.update({c: _de(",.0f") for c in int_cols if c in df})
    fmt.update({c: _de(",.1f") for c in mw_cols if c in df})
    fmt.update({c: _de(",.1f") for c in dec_cols if c in df})
    fmt.update({c: _pct(1, True) for c in pct_cols if c in df})
    fmt.update({c: _pct(1, False) for c in share_cols if c in df})
    if gpi_col and gpi_col in df:
        fmt[gpi_col] = _de(",.1f")
    styler = df.style.format(fmt, na_rep="–")
    if gpi_col and colors is not None and gpi_col in df:
        def _bg(col):
            return [f"background-color: {c}; color: {'white' if c in ('#C0392B', '#2E8B57') else '#1F2933'}"
                    for c in colors.reindex(col.index).fillna("#FFFFFF")]
        styler = styler.apply(_bg, subset=[gpi_col])
    return styler


def gpi_legend() -> None:
    cfg = settings().get("grid_pressure_index", {})
    items = [f'<span class="gcm-chip" style="background:{c};color:{"white" if c in ("#C0392B", "#2E8B57") else "#1F2933"}">{lo}+ {lbl}</span>'
             for lo, lbl, c in cfg.get("categories", [])]
    items.append(f'<span class="gcm-chip" style="background:{cfg.get("insufficient_color", "#A0A7B0")};color:white">{cfg.get("insufficient_label")}</span>')
    st.markdown(f'<div class="gcm-chips">{"".join(items)}</div>', unsafe_allow_html=True)


def period_caption(win, ctx: Any = None) -> str:
    if ctx is not None and ctx.snapshot:
        return ""
    return (f"Aktuell: {win.label_current()} · Vorperiode: {win.label_previous()} · "
            f"Vorjahreszeitraum: {win.label_yoy()}")


def sources_config() -> dict:
    return load_yaml("sources.yaml")


def month_label(value) -> str:
    return fmt_month(value)
