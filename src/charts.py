"""Plotly-Diagramme mit einheitlichem, seriösem Erscheinungsbild und deutschen Zahlenformaten."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from src.utils import (
    COLOR_BLUE,
    COLOR_DARK_BLUE,
    COLOR_GREY,
    COLOR_LIGHT_BLUE,
    TECH_COLORS,
    fmt_int,
    fmt_mw,
    fmt_pct,
)

SEQUENCE = [COLOR_DARK_BLUE, "#4A90C2", "#F2B134", "#7FA7D6", "#2E8B57", "#8E6BB8", "#E67E22",
            "#5DADA6", "#B0546C", "#6B7785", "#1F5FA8", "#C9A227", "#3C9D6B", "#9DB4CF", "#A0522D",
            "#4D4D8F", "#D98880", "#2C7873", "#B7950B", "#566573"]


def plotly_config(filename: str = "grid_connection_monitor") -> dict:
    """Modebar mit PNG-Export (läuft im Browser, ohne zusätzliche Server-Abhängigkeiten)."""
    return {
        "displaylogo": False,
        "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
        "toImageButtonOptions": {"format": "png", "filename": filename, "scale": 2},
    }


def style(fig: go.Figure, height: int = 380, title: str | None = None, y_title: str | None = None,
          x_title: str | None = None, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height,
        title={"text": title, "font": {"size": 15, "color": COLOR_DARK_BLUE}} if title else None,
        separators=",.",
        font={"family": "Source Sans Pro, Arial, sans-serif", "size": 12, "color": "#1F2933"},
        margin={"l": 10, "r": 10, "t": 50 if title else 20, "b": 30},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend={"orientation": "h", "yanchor": "top", "y": -0.3 if x_title else -0.12, "xanchor": "left", "x": 0, "title": None},
        showlegend=legend,
        hoverlabel={"bgcolor": "white", "font_size": 12},
        colorway=SEQUENCE,
    )
    fig.update_xaxes(showgrid=False, linecolor="#C9D1DB", title=x_title)
    fig.update_yaxes(gridcolor="#E6EAF0", zerolinecolor="#C9D1DB", title=y_title, tickformat=",.0f")
    return fig


def _date_axis(fig: go.Figure, df: pd.DataFrame, x: str) -> None:
    if x in df and pd.api.types.is_datetime64_any_dtype(df[x]):
        fig.update_xaxes(tickformat="%m/%Y", hoverformat="%m/%Y")


def line(df: pd.DataFrame, x: str, y: str, color: str | None = None, title: str | None = None,
         y_title: str | None = None, height: int = 380, percent: bool = False, markers: bool = False) -> go.Figure:
    fig = px.line(df, x=x, y=y, color=color, markers=markers,
                  color_discrete_map=TECH_COLORS if color == "technology" else None,
                  color_discrete_sequence=SEQUENCE)
    fig.update_traces(line={"width": 2.2}, hovertemplate="%{x|%m/%Y}<br>%{y:,.1f}<extra>%{fullData.name}</extra>")
    style(fig, height, title, y_title)
    _date_axis(fig, df, x)
    if percent:
        fig.update_yaxes(tickformat=".0%")
    return fig


def bar(df: pd.DataFrame, x: str, y: str, color: str | None = None, title: str | None = None,
        y_title: str | None = None, x_title: str | None = None, height: int = 380, orientation: str = "v",
        barmode: str = "stack", percent: bool = False, color_map: dict | None = None, text: str | None = None) -> go.Figure:
    cmap = color_map or (TECH_COLORS if color == "technology" else None)
    fig = px.bar(df, x=x, y=y, color=color, orientation=orientation, barmode=barmode, text=text,
                 color_discrete_map=cmap, color_discrete_sequence=SEQUENCE if color else [COLOR_BLUE])
    style(fig, height, title, y_title, x_title, legend=color is not None)
    _date_axis(fig, df, x)
    if orientation == "h":
        fig.update_yaxes(categoryorder="total ascending", tickformat=None)
        fig.update_xaxes(tickformat=".0%" if percent else ",.0f", gridcolor="#E6EAF0")
    elif percent:
        fig.update_yaxes(tickformat=".0%")
    if text:
        fig.update_traces(textposition="outside", cliponaxis=False, texttemplate="%{text:,.0f}")
    return fig


def processing_bars(df: pd.DataFrame, title: str | None = None, height: int | None = None) -> go.Figure:
    """Prüfdauer (Median) je Netzbetreiber mit Spanne 25-%- bis 75-%-Quartil als Fehlerbalken."""
    d = df.sort_values("processing_days")
    fig = go.Figure(go.Bar(
        x=d["processing_days"], y=d["operator"], orientation="h", marker_color=COLOR_BLUE,
        error_x={"type": "data", "symmetric": False, "array": (d["q75_days"] - d["processing_days"]).clip(lower=0),
                 "arrayminus": (d["processing_days"] - d["q25_days"]).clip(lower=0), "color": "#6B7785", "thickness": 1.2},
        customdata=d[["q25_days", "q75_days"]].to_numpy(),
        hovertemplate="%{y}<br>Median: %{x:,.0f} Tage<br>Spanne (25–75 %): %{customdata[0]:,.0f}–%{customdata[1]:,.0f} Tage<extra></extra>",
    ))
    style(fig, height or max(300, 30 * len(d) + 110), title, x_title="Tage (Median; Linie = 25–75-%-Spanne)", legend=False)
    fig.update_yaxes(tickformat=None)
    return fig


def histogram(values: pd.Series, title: str | None = None, x_title: str | None = None, bins: int = 30,
              height: int = 380) -> go.Figure:
    fig = go.Figure(go.Histogram(x=values, nbinsx=bins, marker_color=COLOR_BLUE,
                                 hovertemplate="%{x}<br>Anzahl: %{y}<extra></extra>"))
    style(fig, height, title, y_title="Anzahl Netzbetreiber", x_title=x_title, legend=False)
    return fig


def heatmap(pivot: pd.DataFrame, title: str | None = None, height: int | None = None, value_label: str = "Wert",
            colorscale: str | list = "Blues", zfmt: str = ",.0f") -> go.Figure:
    labels = [c.strftime("%m/%Y") if isinstance(c, pd.Timestamp) else str(c) for c in pivot.columns]
    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=labels, y=pivot.index.tolist(), colorscale=colorscale,
        hovertemplate="%{y}<br>%{x}<br>" + value_label + ": %{z:" + zfmt + "}<extra></extra>",
        colorbar={"title": value_label, "thickness": 12},
    ))
    style(fig, height or max(300, 28 * len(pivot) + 120), title, legend=False)
    fig.update_yaxes(autorange="reversed", tickformat=None, gridcolor="rgba(0,0,0,0)")
    return fig


def donut(df: pd.DataFrame, names: str, values: str, title: str | None = None, height: int = 330) -> go.Figure:
    fig = px.pie(df, names=names, values=values, hole=0.55,
                 color=names, color_discrete_map=TECH_COLORS if names == "technology" else None,
                 color_discrete_sequence=SEQUENCE)
    fig.update_traces(texttemplate="%{percent:.1%}", hovertemplate="%{label}<br>%{value:,.0f} (%{percent:.1%})<extra></extra>")
    return style(fig, height, title)


def share_area(df: pd.DataFrame, x: str, y: str, color: str, title: str | None = None, height: int = 360) -> go.Figure:
    fig = px.area(df, x=x, y=y, color=color, groupnorm="fraction",
                  color_discrete_map=TECH_COLORS if color == "technology" else None)
    style(fig, height, title)
    _date_axis(fig, df, x)
    fig.update_yaxes(tickformat=".0%")
    fig.update_traces(hovertemplate="%{x|%m/%Y}<br>%{y:.1%}<extra>%{fullData.name}</extra>")
    return fig


def gpi_components(df: pd.DataFrame, title: str | None = None) -> go.Figure:
    """Gestapelte, gewichtete Beiträge der Komponenten zum Grid Pressure Index."""
    fig = px.bar(df, x="contribution", y="operator", color="component", orientation="h",
                 color_discrete_sequence=[COLOR_DARK_BLUE, COLOR_BLUE, "#F2B134", COLOR_LIGHT_BLUE, "#B0546C"])
    style(fig, max(260, 34 * df["operator"].nunique() + 120), title, x_title="Beitrag zum Index (Punkte)")
    fig.update_yaxes(categoryorder="total ascending", tickformat=None, title=None)
    fig.update_traces(hovertemplate="%{y}<br>%{fullData.name}: %{x:,.1f} Punkte<extra></extra>")
    return fig


# Schematische Lage der Bundesländer in einem Raster (Spalte, Zeile) - keine Geometrien
STATE_TILES = {
    "Schleswig-Holstein": ("SH", 2, 0), "Mecklenburg-Vorpommern": ("MV", 3, 0),
    "Bremen": ("HB", 1, 1), "Hamburg": ("HH", 2, 1), "Brandenburg": ("BB", 3, 1), "Berlin": ("BE", 4, 1),
    "Nordrhein-Westfalen": ("NW", 0, 2), "Niedersachsen": ("NI", 1, 2), "Sachsen-Anhalt": ("ST", 2, 2), "Sachsen": ("SN", 3, 2),
    "Rheinland-Pfalz": ("RP", 0, 3), "Hessen": ("HE", 1, 3), "Thüringen": ("TH", 2, 3),
    "Saarland": ("SL", 0, 4), "Baden-Württemberg": ("BW", 1, 4), "Bayern": ("BY", 2, 4),
}


def _hover_lines(r: pd.Series) -> str:
    if isinstance(r.get("hover"), str):
        return r["hover"]
    parts = [f"<b>{r['state']}</b>"]
    if pd.notna(r.get("requests_current")):
        parts.append(f"Vorgänge (aktuell): {fmt_int(r.get('requests_current'))}")
    if "change_prev" in r:
        parts.append(f"Veränderung ggü. Vorperiode: {fmt_pct(r.get('change_prev'))}")
    if "capacity_current_mw" in r:
        parts.append(f"Angefragte Leistung: {fmt_mw(r.get('capacity_current_mw'))}")
    if "bess_mw" in r:
        parts.append(f"BESS-Zubau: {fmt_mw(r.get('bess_mw'))}")
    if "n_operators" in r:
        parts.append(f"Netzbetreiber: {fmt_int(r.get('n_operators'))} (aktivster: {r.get('top_operator') or '–'})")
    if "gpi_mean" in r:
        parts.append(f"Ø Grid Pressure Index: {fmt_int(r.get('gpi_mean'))} (modelliert)")
    if "stand" in r:
        parts.append(f"Datenstand: {r.get('stand')}")
    return "<br>".join(parts)


def state_tile_map(df: pd.DataFrame, value: str, title: str | None = None, value_label: str = "Wert",
                   height: int = 470) -> go.Figure | None:
    """Schematische Kachelkarte der Bundesländer (funktioniert ohne externe Kartendaten)."""
    data = df[df["state"].isin(STATE_TILES)].copy()
    if data.empty:
        return None
    base = pd.DataFrame([{"state": s, "abbr": a, "x": x, "y": y} for s, (a, x, y) in STATE_TILES.items()])
    data = base.merge(data, on="state", how="left")
    has = data[value].notna() & (data[value] > 0)
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=data.loc[~has, "x"], y=data.loc[~has, "y"], mode="markers+text", text=data.loc[~has, "abbr"],
        marker={"symbol": "square", "size": 62, "color": "#EEF1F5", "line": {"width": 1, "color": "#C9D1DB"}},
        textfont={"color": "#9AA5B1", "size": 12}, hovertext=[f"<b>{s}</b><br>keine Daten" for s in data.loc[~has, "state"]],
        hoverinfo="text", showlegend=False,
    ))
    sub = data[has]
    labels = [f"<b>{a}</b><br>{fmt_int(v)}" for a, v in zip(sub["abbr"], sub[value])]
    fig.add_trace(go.Scatter(
        x=sub["x"], y=sub["y"], mode="markers+text", text=labels,
        marker={"symbol": "square", "size": 62, "color": sub[value], "colorscale": [[0, "#DCE8F5"], [1, COLOR_DARK_BLUE]],
                "line": {"width": 1, "color": "white"}, "colorbar": {"title": value_label, "thickness": 12}},
        textfont={"color": ["white" if v > sub[value].max() * 0.55 else COLOR_DARK_BLUE for v in sub[value]], "size": 11},
        hovertext=[_hover_lines(r) for _, r in sub.iterrows()], hoverinfo="text", showlegend=False,
    ))
    style(fig, height, title, legend=False)
    fig.update_xaxes(visible=False, range=[-0.6, 4.6])
    fig.update_yaxes(visible=False, autorange="reversed", range=[4.6, -0.6], scaleanchor="x", scaleratio=1)
    return fig


def empty_figure(message: str = "Keine Daten für die aktuelle Auswahl") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font={"size": 14, "color": COLOR_GREY})
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return style(fig, 220, legend=False)
