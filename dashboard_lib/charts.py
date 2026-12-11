import pandas as pd
import plotly.graph_objects as go

BLUE = "#091785"
INK_SECONDARY = "#666666"
GRID = "rgba(128,128,128,0.18)"

# Sequential blue ramp
BLUES = ["#eef5fe", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#091785"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _layout(fig: go.Figure, height: int = 360, **kwargs) -> go.Figure:
    kwargs.setdefault("hovermode", "closest")
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=8, b=8),
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", size=13),
        **kwargs,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=INK_SECONDARY))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=INK_SECONDARY))
    return fig


def hour_tick(hour: int) -> str:
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


# One-hour window as text: 0 -> '12 - 1 AM', 11 -> '11 AM - 12 PM'
def hour_range(hour: int) -> str:
    start, end = hour_tick(hour), hour_tick((hour + 1) % 24)
    if start[-2:] == end[-2:]:                                 
        return f"{start[:-3]} – {end}"
    return f"{start} – {end}"


HOUR_TICKS = dict(tickmode="array", tickvals=list(range(0, 24, 2)),
                  ticktext=[hour_tick(h) for h in range(0, 24, 2)])

# Crimes per day or per month
def trend_line(trend: pd.DataFrame, grain: str) -> go.Figure:
    df = trend.copy()
    df["period"] = pd.to_datetime(df["period"])
    if not df.empty:
        df = df.set_index("period")["crimes"].asfreq("D" if grain == "day" else "MS").reset_index()
    date_fmt = "%a %d %b %Y" if grain == "day" else "%B %Y"
    fig = go.Figure(go.Scatter(
        x=df["period"], y=df["crimes"], mode="lines" if grain == "day" else "lines+markers",
        connectgaps=False, line=dict(color=BLUE, width=2), marker=dict(size=6, color=BLUE),
        hovertemplate=f"%{{x|{date_fmt}}}<br><b>%{{y:,}} crimes</b><extra></extra>",
    ))
    fig.update_yaxes(rangemode="tozero", tickformat=",")
    if grain == "day" and not df.empty:
        days = (df["period"].max() - df["period"].min()).days + 1
        # one tick per day (or per week for longer periods) instead of 00:00 / 06:00 / 12:00
        fig.update_xaxes(tickformat="%d %b", dtick=86_400_000 * (1 if days <= 21 else 7),
                         tick0=df["period"].min())
    return _layout(fig, hovermode="x unified")


# Sorted horizontal bars, largest on top
def horizontal_bar(df: pd.DataFrame, label: str, value: str, value_format: str = ",",
                   hover_name: str = "crimes", height: int | None = None) -> go.Figure:
    df = df.sort_values(value)
    text = df[value].map((lambda v: f"{v:.0%}") if value_format.endswith("%") else (lambda v: f"{v:,.0f}"))
    fig = go.Figure(go.Bar(
        x=df[value], y=df[label].astype(str), orientation="h",
        marker=dict(color=BLUE, cornerradius=4), text=text, textposition="outside",
        textfont=dict(color=INK_SECONDARY, size=12), cliponaxis=False,
        hovertemplate=f"<b>%{{y}}</b><br>%{{x:{value_format}}} {hover_name}<extra></extra>",
    ))
    # leave 25% headroom on the right so the value labels are never clipped
    fig.update_xaxes(tickformat=value_format, showgrid=True, range=[0, df[value].max() * 1.25])
    fig.update_yaxes(showgrid=False, type="category")   # label every bar, even numeric ones like years
    return _layout(fig, height=height or max(260, 28 * len(df) + 40), bargap=0.3)


def weekday_hour_heatmap(hw: pd.DataFrame) -> go.Figure:
    grid = (hw.groupby(["day_of_week", "hour"])["crimes"].sum()
              .unstack(fill_value=0).reindex(index=range(1, 8), columns=range(24), fill_value=0))
    fig = go.Figure(go.Heatmap(
        z=grid.values, x=list(grid.columns), y=DAY_NAMES,
        customdata=[[hour_range(h) for h in grid.columns] for _ in DAY_NAMES],
        colorscale=[[i / (len(BLUES) - 1), c] for i, c in enumerate(BLUES)],
        xgap=2, ygap=2, colorbar=dict(title="Crimes", thickness=10, tickformat=","),
        hovertemplate="%{y}, %{customdata}<br><b>%{z:,} crimes</b><extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=False, **HOUR_TICKS)
    return _layout(fig, height=330)


def hourly_bar(hw: pd.DataFrame) -> go.Figure:
    by_hour = hw.groupby("hour", as_index=False)["crimes"].sum()
    fig = go.Figure(go.Bar(
        x=by_hour["hour"], y=by_hour["crimes"], marker=dict(color=BLUE, cornerradius=4),
        customdata=[hour_range(h) for h in by_hour["hour"]],
        hovertemplate="%{customdata}<br><b>%{y:,} crimes</b><extra></extra>",
    ))
    fig.update_xaxes(showgrid=False, **HOUR_TICKS)
    fig.update_yaxes(tickformat=",")
    return _layout(fig, height=260, bargap=0.15)


def _compact(n: float) -> str:
    if n >= 100_000:
        return f"{n / 1000:.0f}k"
    if n >= 1_000:
        return f"{n / 1000:.1f}k"
    return f"{n:,.0f}"

# Crimes per year, oldest first; an unfinished year is lighter so it isn't read as a drop
def yearly_columns(by_year: pd.DataFrame, partial_year: int | None = None,
                   partial_label: str = "") -> go.Figure:
    df = by_year.sort_values("year")
    years = df["year"].astype(int)
    is_partial = years == partial_year
    labels = [f"{_compact(v)}<br>(partial)" if p else _compact(v) for v, p in zip(df["crimes"], is_partial)]
    hover = [f"{y}{' ' + partial_label if p else ''}" for y, p in zip(years, is_partial)]
    fig = go.Figure(go.Bar(
        x=years.astype(str), y=df["crimes"], text=labels, textposition="outside",
        textfont=dict(color=INK_SECONDARY, size=12), cliponaxis=False,
        marker=dict(color=BLUE, opacity=[0.45 if p else 1.0 for p in is_partial], cornerradius=4),
        customdata=hover,
        hovertemplate="<b>%{customdata}</b><br>%{y:,} crimes<extra></extra>",
    ))
    fig.update_xaxes(type="category", showgrid=False)
    fig.update_yaxes(tickformat=",", rangemode="tozero", range=[0, df["crimes"].max() * 1.18])
    return _layout(fig, height=380, bargap=0.25)