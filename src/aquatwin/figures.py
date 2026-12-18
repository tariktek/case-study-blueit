"""Plotly figures shared by the evaluation report and the Streamlit app."""

import pandas as pd
import plotly.graph_objects as go

from aquatwin.detect import Event, EventKind

INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
SERIES = "#257de0"
REFERENCE = "#8a8a8a"
# Status colors always come with an icon and a text label, never color alone.
KIND_STYLE: dict[EventKind, tuple[str, str, str]] = {
    "leak": ("#dc3c3d", "✖", "Kaçak"),
    "meter_drift": ("#fbb315", "▲", "Sayaç sapması"),
    "excess_use": ("#f18a59", "●", "Aşırı tüketim"),
    "unclassified": ("#8a8a8a", "?", "Sınıflandırılmamış"),
}


def _layout(fig: go.Figure, title: str, height: int, y_title: str | None = None) -> go.Figure:
    fig.update_layout(
        title={"text": title, "font": {"size": 15, "color": INK}, "x": 0, "xanchor": "left"},
        height=height,
        margin={"l": 50, "r": 20, "t": 60, "b": 40},
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        font={"color": MUTED, "size": 12},
        hovermode="x unified",
        separators=",.",
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 1, "xanchor": "right"},
    )
    fig.update_xaxes(gridcolor=GRID, showline=False, zeroline=False, tickformat="%d.%m", hoverformat="%d.%m.%Y %H:%M")
    fig.update_yaxes(gridcolor=GRID, zeroline=False, title=y_title)
    return fig


def _add_bands(fig: go.Figure, events: list[Event], index: pd.DatetimeIndex) -> None:
    label_width = (index[-1] - index[0]) * 0.12  # roughly one label at dashboard width
    last_label: pd.Timestamp | None = None
    for event in sorted(events, key=lambda e: e.start):
        color, icon, label = KIND_STYLE[event.kind]
        # A label that would collide is dropped; the band stays and the alarm table has the details.
        crowded = last_label is not None and event.start - last_label < label_width
        last_label = last_label if crowded else event.start
        fig.add_vrect(
            x0=event.start,
            x1=event.end + pd.Timedelta(hours=1),
            fillcolor=color,
            opacity=0.18,
            line_width=0,
            annotation_text="" if crowded else f"{icon} {label}",
            annotation_position="top left",
            annotation_font={"size": 11, "color": INK},
        )


def timeseries_figure(actual: pd.Series, title: str, events: list[Event], expected: pd.Series | None = None) -> go.Figure:
    """Meter reading with event bands and, for units, the production-based expectation."""
    fig = go.Figure()
    _add_bands(fig, events, actual.index)
    if expected is not None:
        fig.add_scatter(
            x=expected.index, y=expected, name="Üretime göre beklenen", mode="lines",
            line={"color": REFERENCE, "width": 1.5, "dash": "dot"}, hovertemplate="%{y:.1f} m³/h",
        )
    fig.add_scatter(
        x=actual.index, y=actual, name="Ölçülen", mode="lines", line={"color": SERIES, "width": 2},
        hovertemplate="%{y:.1f} m³/h", showlegend=expected is not None,
    )
    return _layout(fig, title, 320, "m³/h")


def residual_figure(residual: pd.Series, smooth_h: int, title: str, events: list[Event]) -> go.Figure:
    """Hourly balance residual with its trailing rolling median."""
    fig = go.Figure()
    _add_bands(fig, events, residual.index)
    fig.add_hline(y=0, line={"color": REFERENCE, "width": 1})
    fig.add_scatter(
        x=residual.index, y=residual, name="Saatlik", mode="lines", line={"color": "#b6d5f8", "width": 1},
        hovertemplate="%{y:.1f} m³/h",
    )
    smooth = residual.rolling(smooth_h, min_periods=1).median()
    fig.add_scatter(
        x=smooth.index, y=smooth, name=f"{smooth_h} saatlik medyan", mode="lines",
        line={"color": SERIES, "width": 2}, hovertemplate="%{y:.1f} m³/h",
    )
    return _layout(fig, title, 320, "Açıklanamayan su (m³/h)")
