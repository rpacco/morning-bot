"""Extra chart options for the consumer price indices (facts from insights.py)."""
import textwrap
from io import BytesIO

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patheffects import withStroke
from matplotlib.ticker import FuncFormatter, MaxNLocator

from src.ibge.insights import GroupContributions, YearlyRate, month_short, number

HANDLE = "@EconDataViz"
SOURCE = "Fonte: IBGE"

INK = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
BLUE = "#257de0"
ORANGE = "#f47230"

HISTORY_MONTHS = 120
TITLE_WIDTH = 46  # characters per line at the title's size


def wrap_title(title: str) -> list[str]:
    """Lines of similar length, instead of a full line and a last one with a single word."""
    lines = textwrap.wrap(title, width=TITLE_WIDTH)
    for width in range(TITLE_WIDTH - 1, 0, -1):
        tighter = textwrap.wrap(title, width=width)
        if len(tighter) > len(lines):
            break
        lines = tighter
    return lines


def figure_with_header(title: str, subtitle: str, source: str = SOURCE):
    """A 1280 px wide figure (what Telegram keeps) with our header and footer."""
    fig, ax = plt.subplots(figsize=(10.24, 7.62), dpi=125)
    fig.patch.set_facecolor("white")
    lines = wrap_title(title)
    fig.text(0.04, 0.955, "\n".join(lines), fontsize=23, fontweight="bold", color=INK, va="top", linespacing=1.2)
    below = 0.955 - 0.058 * len(lines)
    fig.text(0.04, below, subtitle, fontsize=13, color=MUTED, va="top")
    fig.text(0.04, 0.025, source, fontsize=12, color=MUTED)
    fig.text(0.96, 0.025, HANDLE, fontsize=13, fontweight="heavy", color=INK, ha="right")
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, labelsize=13, labelcolor=MUTED)
    return fig, ax, below - 0.075


def to_jpg(fig) -> BytesIO:
    buffer = BytesIO()
    fig.savefig(buffer, format="jpg", pil_kwargs={"quality": 92})
    plt.close(fig)
    buffer.seek(0)
    return buffer


def yearly_rate_chart(insight: YearlyRate) -> BytesIO:
    """12-month rate over 10 years (more if the record is older), with the points the title is about."""
    series, record = insight.series, insight.record
    start = max(len(series) - HISTORY_MONTHS, 0)
    if record:
        since = series.index.get_loc(record.since) if record.since is not None else 0
        start = min(start, max(since - 12, 0))
    shown = series.iloc[start:]

    fig, ax, top = figure_with_header(insight.title, f"Variação acumulada em 12 meses, em %, desde {month_short(shown.index[0])}")
    fig.subplots_adjust(left=0.07, right=0.86, top=top, bottom=0.12)
    ax.plot(shown.index, shown.values, color=BLUE, linewidth=2.2, solid_joinstyle="round", solid_capstyle="round")
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%".replace("-", "−")))
    ax.margins(x=0.01, y=0.12)

    last = shown.index[-1]
    if record and record.since is not None:
        # Nothing between the two points goes beyond this line.
        ax.plot([record.since, last], [shown[last]] * 2, color=MUTED, linewidth=1)

    labelled = [last]
    if record and record.since is not None:
        labelled.append(record.since)
    for extreme in (shown.idxmax(), shown.idxmin()):
        # The peak and the trough give the scale, unless they crowd another label.
        if all(abs((extreme - other).days) > 365 for other in labelled):
            labelled.append(extreme)

    for when in labelled:
        value = shown[when]
        ax.plot(when, value, "o", color=BLUE, markersize=10, markeredgecolor="white", markeredgewidth=2, zorder=3)
        if when == last:
            ax.annotate(f"{number(value)}%", (when, value), xytext=(10, 0), textcoords="offset points",
                        fontsize=17, fontweight="bold", color=INK, va="center", annotation_clip=False)
            ax.annotate(month_short(when), (when, value), xytext=(10, -18), textcoords="offset points",
                        fontsize=12, color=MUTED, va="center", annotation_clip=False)
            continue
        around = shown.iloc[max(shown.index.get_loc(when) - 3, 0):shown.index.get_loc(when) + 4]
        above = value >= around.mean()
        ax.annotate(f"{month_short(when)}: {number(value)}%", (when, value), xytext=(0, 12 if above else -12),
                    textcoords="offset points", fontsize=13, color=INK, ha="center", va="bottom" if above else "top",
                    path_effects=[withStroke(linewidth=4, foreground="white")])
    return to_jpg(fig)


def contributions_chart(insight: GroupContributions) -> BytesIO:
    """One horizontal bar per group: orange pushed the index up, blue held it down."""
    values: pd.Series = insight.values.iloc[::-1]  # barh draws from the bottom up
    fig, ax, top = figure_with_header(insight.title, insight.subtitle)
    fig.subplots_adjust(left=0.31, right=0.93, top=top, bottom=0.09)
    ax.barh(values.index, values.values, height=0.5, color=[ORANGE if v > 0 else BLUE for v in values])
    ax.axvline(0, color=MUTED, linewidth=1)
    ax.set_xticks([])
    ax.tick_params(axis="y", labelsize=14, labelcolor=INK, pad=12)
    ax.margins(x=0.2, y=0.02)
    for position, value in enumerate(values):
        ax.annotate(number(value, signed=True), (value, position), xytext=(7 if value >= 0 else -7, 0),
                    textcoords="offset points", fontsize=14, fontweight="bold", color=INK,
                    ha="left" if value >= 0 else "right", va="center")
    return to_jpg(fig)
