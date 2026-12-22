"""What the monthly totals of stolen phones say (from phones.count_reports)."""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd

_MAP = json.loads((Path(__file__).parent / "distritos_policiais.json").read_text(encoding="utf-8"))
DISTRICT_NAMES: dict[str, str] = _MAP["names"]
DISTRICT_AREAS: list[dict] = _MAP["areas"]

MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
MIN_CHANGE = 0.05  # smaller changes are drawn as stable and never highlighted
HIGHLIGHTS = 5
WINDOW_HOURS = 5


def thousands(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def percent(value: float) -> str:
    """'18,1%', without sign."""
    return f"{abs(value) * 100:.1f}%".replace(".", ",")


def signed(value: float) -> str:
    return f"{'−' if value < 0 else '+' if value > 0 else ''}{thousands(abs(value))}"


def trend(change: float) -> str:
    """'caem 18,1%', 'sobem 2,0%' or 'ficam estáveis'."""
    if round(change, 3) == 0:
        return "ficam estáveis"
    return f"{'sobem' if change > 0 else 'caem'} {percent(change)}"


def last_month(totals: dict) -> Optional[int]:
    """
    The last month of a year's totals, or None without months. Raises if a month
    is missing or the last one looks incomplete, rather than chart a false drop.
    """
    months = sorted(int(m) for m in totals)
    if not months:
        return None
    if months != list(range(1, months[-1] + 1)):
        raise ValueError(f"SSP phone totals with missing months: {months}")
    if len(months) > 1:
        last, previous = (sum(totals[str(m)]["state"].values()) for m in (months[-1], months[-2]))
        if last < previous / 2:
            raise ValueError(f"SSP phone totals look incomplete: {last} reports in month {months[-1]}, {previous} before")
    return months[-1]


@dataclass(frozen=True)
class PhoneTotals:
    """Totals of the last year and of the year before, up to the last month available."""

    year: int
    month: int
    current: dict
    previous: dict

    def __post_init__(self):
        if last_month(self.previous) != 12:
            raise ValueError(f"SSP phone totals of {self.year - 1} are not complete")

    def period(self, year: int) -> str:
        """'jan–out de 2026'"""
        return f"jan–{MONTHS[self.month - 1]} de {year}" if self.month > 1 else f"jan de {year}"

    @property
    def comparison(self) -> str:
        return f"{self.period(self.year)} contra {self.period(self.year - 1)}"

    def year_to_date(self, area: str, crime: str) -> tuple[int, int]:
        """Reports from January to the last month, in the previous and in the last year."""
        previous, current = (
            sum(t[str(m)][area][crime] for m in range(1, self.month + 1)) for t in (self.previous, self.current)
        )
        return previous, current

    def change(self, area: str, crime: str) -> float:
        previous, current = self.year_to_date(area, crime)
        return current / previous - 1


@dataclass(frozen=True)
class DistrictMap:
    title: str
    subtitle: str
    changes: pd.DataFrame  # by district number: difference in reports, relative change
    rises: pd.DataFrame
    falls: pd.DataFrame


def describe_districts(data: PhoneTotals) -> DistrictMap:
    """Robberies by police district of the capital, against the same months of last year."""
    counts = pd.DataFrame({
        name: {d: sum(t[str(m)]["districts"].get(d, 0) for m in range(1, data.month + 1)) for d in DISTRICT_NAMES}
        for name, t in (("before", data.previous), ("after", data.current))
    })
    if (counts["before"] == 0).any():
        raise ValueError("SSP phone totals without robberies in some district last year")
    changes = pd.DataFrame({"diff": counts["after"] - counts["before"], "change": counts["after"] / counts["before"] - 1})
    rises = changes[changes["change"] >= MIN_CHANGE].nlargest(HIGHLIGHTS, "diff")
    falls = changes[changes["change"] <= -MIN_CHANGE].nsmallest(HIGHLIGHTS, "diff")

    down, up, total = int((changes["diff"] < 0).sum()), int((changes["diff"] > 0).sum()), len(changes)
    verb, count = ("cai", down) if down >= up else ("sobe", up)
    where = f"todos os {total}" if count == total else f"{count} dos {total}"
    title = f"Roubo de celular {verb} em {where} distritos policiais da capital"
    names = [DISTRICT_NAMES[d] for d in rises.index[:2]]
    if len(names) == 2:
        title += f"; {names[0]} e {names[1]} têm as maiores altas"
    elif names:
        title += f"; {names[0]} tem a maior alta"
    subtitle = f"Variação do número de casos por área de delegacia, {data.comparison}"
    return DistrictMap(title, subtitle, changes, rises, falls)


def post_text(data: PhoneTotals, districts: DistrictMap) -> str:
    """Text of the draft that goes with the map."""
    _, current = data.year_to_date("capital", "Roubo")
    change = data.change("capital", "Roubo")
    icon = "🔺" if change > 0 else "🔻"
    moved = f"{'alta' if change > 0 else 'queda'} de {percent(change)}"
    down, total = int((districts.changes["diff"] < 0).sum()), len(districts.changes)
    lines = [
        f"📱🚨 Roubos de celular na capital paulista, {data.period(data.year)}:",
        "",
        f"{icon} {thousands(current)} casos, {moved} ante {data.year - 1}",
        f"📍 Queda em {down} dos {total} distritos",
    ]
    for label, rows in (("Maior alta", districts.rises), ("Maior queda", districts.falls)):
        if len(rows):
            lines.append(f"{label}: {DISTRICT_NAMES[rows.index[0]]} ({signed(rows['diff'].iloc[0])})")
    return "\n".join([*lines, "", "Fonte: @SegurancaSP (base não oficial)"])


@dataclass(frozen=True)
class Evolution:
    title: str
    detail: str
    subtitle: str
    # by crime: (monthly reports last year, this year, change year to date)
    series: dict[str, tuple[list[int], list[int], float]]


def describe_evolution(data: PhoneTotals) -> Evolution:
    """Robberies and thefts in the state, month by month in the two years."""
    series = {
        crime: (
            [data.previous[str(m)]["state"][crime] for m in range(1, 13)],
            [data.current[str(m)]["state"][crime] for m in range(1, data.month + 1)],
            data.change("state", crime),
        )
        for crime in ("Roubo", "Furto")
    }
    robbery, theft = (trend(series[c][2]) for c in ("Roubo", "Furto"))
    title = f"Roubos de celular {robbery} em SP no ano; furtos {theft}"
    detail = f"Boletins de ocorrência no estado, {data.comparison}."
    return Evolution(title, detail, f"Boletins de ocorrência por mês no estado de São Paulo, {data.comparison}", series)


@dataclass(frozen=True)
class WeekHours:
    title: str
    detail: str
    subtitle: str
    share: pd.DataFrame  # % of the reports with an hour, weekday by hour


def describe_hours(data: PhoneTotals) -> WeekHours:
    """When robberies happen in the capital, in the last 12 months."""
    window = [(year, m) for year, months in (
        (data.previous, range(data.month + 1, 13)), (data.current, range(1, data.month + 1))
    ) for m in months]
    slots = pd.DataFrame([year[str(m)]["hours"] for year, m in window]).sum()
    reports = sum(year[str(m)]["capital"]["Roubo"] for year, m in window)
    share = pd.DataFrame(slots.to_numpy().reshape(7, 24)) / slots.sum() * 100
    by_hour = share.sum()
    start = max(range(24), key=lambda h: sum(by_hour[(h + i) % 24] for i in range(WINDOW_HOURS)))
    in_window = sum(by_hour[(start + i) % 24] for i in range(WINDOW_HOURS))

    first = (f"{MONTHS[data.month]}/{(data.year - 1) % 100:02d}" if data.month < 12 else f"jan/{data.year % 100:02d}")
    period = f"{first} a {MONTHS[data.month - 1]}/{data.year % 100:02d}"
    known = f"A hora consta em {slots.sum() / reports * 100:.0f}% dos boletins de roubo."
    title = f"Roubos de celular na capital se concentram entre {_hour(start)} e {_hour((start + WINDOW_HOURS) % 24)}"
    fact = f"{in_window:.0f}% dos casos com hora informada ocorrem nessa faixa"
    return WeekHours(title, f"{fact} ({period}).", f"{fact}. Cidade de São Paulo, {period}.\n{known}", share)


def _hour(hour: int) -> str:
    return "meia-noite" if hour == 0 else f"{hour}h"
