"""
Charts of stolen phones in São Paulo (facts from phone_insights.py).

Blue for falls and orange for rises stay apart for the three common types of
color blindness; the lists and labels repeat the direction in text.
"""
from io import BytesIO

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path
from matplotlib.ticker import FuncFormatter, MaxNLocator

from src.ibge.insight_charts import BLUE, GRID, HANDLE, INK, MUTED, figure_with_header, to_jpg, wrap_title
from src.ssp.phone_insights import (
    DISTRICT_AREAS, DISTRICT_NAMES, MONTHS, DistrictMap, Evolution, WeekHours, percent, signed, thousands,
)

SOURCE = "Fonte: SSP-SP, base de celulares subtraídos (estatística não oficial)"
MAP_SOURCE = "Fontes: SSP-SP, celulares subtraídos (não oficial); GeoSampa, áreas das delegacias"

BINS = [  # upper limit of the change, color, legend
    (-.30, "#0f4c94", "queda de mais de 30%"),
    (-.15, "#4a95e6", "queda de 15% a 30%"),
    (-.05, "#b5d4f5", "queda de 5% a 15%"),
    (.05, "#ececec", "entre −5% e +5%"),
    (.15, "#fbc3a3", "alta de 5% a 15%"),
    (np.inf, "#f47230", "alta de mais de 15%"),
]
RISE_PIN, FALL_PIN = "#b8430a", "#0b2f5e"
PIN_GAP = 34  # pixels between the centers of two pins

_AREAS = [(str(a["district"] or ""), [np.array(ring) for ring in a["rings"]]) for a in DISTRICT_AREAS]


def _color(change: float) -> str:
    return next(color for limit, color, _ in BINS if change < limit)


def _center(district: str) -> np.ndarray:
    """The point of the district farthest from its border, where a pin fits best."""
    ring = max((rings[0] for d, rings in _AREAS if d == district), key=len)
    (x0, y0), (x1, y1) = ring.min(0), ring.max(0)
    grid = np.array(np.meshgrid(np.linspace(x0, x1, 40), np.linspace(y0, y1, 40))).reshape(2, -1).T
    grid = grid[Path(ring).contains_points(grid)]
    border = ring[::max(1, len(ring) // 200)]
    return grid[((grid[:, None] - border[None]) ** 2).sum(2).min(1).argmax()]


def spread(points: np.ndarray, gap: float) -> np.ndarray:
    """Push apart the points that are closer than `gap`."""
    placed = points.astype(float).copy()
    for _ in range(400):
        moved = False
        for i in range(len(placed)):
            for j in range(i):
                delta = placed[i] - placed[j]
                distance = np.hypot(*delta)
                if distance < gap - 1e-6:
                    step = (delta / distance if distance > 1e-6 else np.array([1.0, 0.0])) * (gap - distance) / 2
                    placed[i] += step
                    placed[j] -= step
                    moved = True
        if not moved:
            break
    return placed


def district_map(insight: DistrictMap) -> BytesIO:
    """The capital by police district, with the largest rises and falls numbered."""
    fig = plt.figure(figsize=(10.24, 10.24), dpi=125)
    fig.patch.set_facecolor("white")
    lines = wrap_title(insight.title)
    fig.text(.04, .966, "\n".join(lines), fontsize=23, fontweight="bold", color=INK, va="top", linespacing=1.2)
    below = .966 - .0435 * len(lines)
    fig.text(.04, below, insight.subtitle, fontsize=13, color=MUTED, va="top")
    fig.text(.04, .02, MAP_SOURCE, fontsize=12, color=MUTED)
    fig.text(.96, .02, HANDLE, fontsize=13, fontweight="heavy", color=INK, ha="right")
    top = below - .035

    ax = fig.add_axes([.03, .055, .60, top - .055])
    for district, rings in _AREAS:
        known = district in insight.changes.index  # the airport has its own station and no data
        ax.add_patch(PathPatch(
            Path.make_compound_path(*[Path(ring) for ring in rings]), linewidth=.9,
            facecolor=_color(insight.changes["change"][district]) if known else "white",
            edgecolor="white" if known else "#bbbbbb",
        ))
    corners = np.vstack([rings[0] for _, rings in _AREAS])
    (x0, y0), (x1, y1) = corners.min(0), corners.max(0)
    ax.set_xlim(x0 - .012, x1 + .012)
    ax.set_ylim(y0 - .005, y1 + .005)
    ax.set_aspect(1 / np.cos(np.radians(23.6)), anchor="W")
    ax.axis("off")
    fig.canvas.draw()  # settles the axes, so the pins can be placed in pixels

    pins = [(d, n, color) for rows, color in ((insight.rises, RISE_PIN), (insight.falls, FALL_PIN))
            for n, d in enumerate(rows.index, 1)]
    if pins:
        wanted = ax.transData.transform([_center(d) for d, _, _ in pins])
        placed = spread(wanted, PIN_GAP)
        to_data = ax.transData.inverted().transform
        for (_, number, color), a, b in zip(pins, wanted, placed):
            if np.hypot(*(a - b)) > 9:
                ax.plot(*zip(to_data(a), to_data(b)), color=INK, linewidth=1, zorder=3)
                ax.plot(*to_data(a), "o", color=INK, markersize=3, zorder=3)
            _pin(ax.text, *to_data(b), number, color, 12, edgecolor="white", linewidth=1.3, zorder=4)

    y = top - .03
    for heading, rows, color in (
        ("Maiores altas (casos)", insight.rises, RISE_PIN), ("Maiores quedas (casos)", insight.falls, FALL_PIN)
    ):
        if rows.empty:
            continue
        fig.text(.66, y, heading, fontsize=14, fontweight="bold", color=INK, va="center")
        y -= .036
        for number, (district, diff) in enumerate(rows["diff"].items(), 1):
            _pin(fig.text, .672, y, number, color, 11, edgecolor="none")
            fig.text(.70, y, DISTRICT_NAMES[district], fontsize=13, color=INK, va="center")
            fig.text(.96, y, signed(diff), fontsize=13, fontweight="bold", color=INK, va="center", ha="right")
            y -= .034
        y -= .022
    for _, color, label in reversed(BINS):
        fig.patches.append(Rectangle((.662, y - .014), .02, .018, transform=fig.transFigure, facecolor=color))
        fig.text(.70, y - .005, label, fontsize=12, color=INK, va="center")
        y -= .028
    return to_jpg(fig)


def _pin(draw, x, y, number, color, size, edgecolor, linewidth=1.0, **kwargs):
    draw(x, y, str(number), fontsize=size, fontweight="bold", color="white", ha="center", va="center",
         bbox={"boxstyle": "circle,pad=.22", "facecolor": color, "edgecolor": edgecolor, "linewidth": linewidth}, **kwargs)


def evolution_chart(insight: Evolution, year: int) -> BytesIO:
    """Robberies and thefts side by side, each with one line per year, on the same scale."""
    fig, main, top = figure_with_header(insight.title, insight.subtitle, SOURCE)
    main.remove()
    limit = max(max(before + after) for before, after, _ in insight.series.values()) * 1.15
    for i, (crime, (before, after, change)) in enumerate(insight.series.items()):
        ax = fig.add_axes([.085 + i * .475, .12, .40, top - .23])
        ax.spines[:].set_visible(False)
        ax.plot(range(1, 13), before, color="#9a9a9a", linewidth=2.2)
        ax.plot(range(1, len(after) + 1), after, color=BLUE, linewidth=2.8)
        ax.plot(len(after), after[-1], "o", color=BLUE, markersize=9, markeredgecolor="white", markeredgewidth=2)
        higher = after[0] >= before[0]
        for label, value, color, above in ((year - 1, before[0], MUTED, not higher), (year, after[0], BLUE, higher)):
            ax.annotate(str(label), (1, value), xytext=(12, 14 if above else -24), textcoords="offset points",
                        fontsize=13, fontweight="bold", color=color, ha="center")
        ax.set_xlim(.7, 12.6)
        ax.set_ylim(0, limit)
        ax.set_xticks([1, 4, 7, 10], [MONTHS[m - 1] for m in (1, 4, 7, 10)])
        ax.yaxis.set_major_locator(MaxNLocator(nbins=4, integer=True))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1000:g} mil".replace(".", ",") if v else "0"))
        ax.grid(axis="y", color=GRID)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, labelsize=13, labelcolor=MUTED, labelleft=i == 0)
        sign = "−" if round(change, 3) < 0 else "+" if round(change, 3) > 0 else ""
        ax.text(0, 1.13, f"{crime}s: {sign}{percent(change)}", transform=ax.transAxes, fontsize=17, fontweight="bold", color=INK)
        ax.text(0, 1.05, f"{thousands(after[-1])} em {MONTHS[len(after) - 1]}/{year % 100:02d}",
                transform=ax.transAxes, fontsize=13, color=MUTED)
    return to_jpg(fig)


def hours_chart(insight: WeekHours) -> BytesIO:
    """Weekday by hour, darker where there are more robberies."""
    fig, ax, top = figure_with_header(insight.title, insight.subtitle, SOURCE)
    fig.subplots_adjust(left=.10, right=.96, top=top - .03, bottom=.20)
    colors = LinearSegmentedColormap.from_list("blues", ["#eef5fd", "#8bbcf0", BLUE, "#0b3f7d"])
    mesh = ax.pcolormesh(range(25), range(8), insight.share.values, cmap=colors, edgecolors="white", linewidth=2)
    ax.invert_yaxis()
    ax.set_yticks([d + .5 for d in range(7)], ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"])
    ax.set_xticks([h + .5 for h in range(0, 24, 3)], [f"{h}h" for h in range(0, 24, 3)])
    ax.tick_params(length=0, labelsize=14, labelcolor=INK)
    scale = fig.add_axes([.62, .105, .28, .018])
    bar = fig.colorbar(mesh, cax=scale, orientation="horizontal")
    bar.outline.set_visible(False)
    bar.set_ticks([insight.share.values.min(), insight.share.values.max()], labels=["menos roubos", "mais roubos"])
    scale.tick_params(length=0, labelsize=12, labelcolor=MUTED)
    return to_jpg(fig)
