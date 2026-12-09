"""
Facts behind the extra chart options of the consumer price indices.

The main chart shows the last 13 months of a release. The options look for what
the number means: whether the 12-month rate is the highest or lowest in a while,
and which groups pushed the month up or held it down. Everything is computed
from IBGE data; titles only state what the numbers show.
"""
import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional

import httpx
import pandas as pd

logger = logging.getLogger(__name__)

SIDRA_VALUES_URL = "https://apisidra.ibge.gov.br/values"

MONTHS = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]

# First 12-month rate that covers only months of the Real (July 1994 on).
# Comparing with the hyperinflation before it would say nothing.
FIRST_COMPARABLE = pd.Timestamp(1995, 6, 1)

# "Highest since" is only news after a while without such a value.
MIN_RECORD_MONTHS = 6


@dataclass(frozen=True)
class GroupsTable:
    """SIDRA table with the monthly change and the weight of each group."""

    label: str
    table: str
    change: str
    weight: str


# Catalog name (cat_ibge.csv) of the indicators that get chart options.
PRICE_INDICES = {
    "Inflação: IPCA": GroupsTable("IPCA", "7060", "63", "66"),
    "Inflação: IPCA-15": GroupsTable("IPCA-15", "7062", "355", "357"),
}

# The nine groups of the index (SIDRA classification 315) and how they read
# after "veio de" in a title.
GROUPS = {
    "7170": ("Alimentação e bebidas", "alimentação"),
    "7445": ("Habitação", "habitação"),
    "7486": ("Artigos de residência", "artigos de residência"),
    "7558": ("Vestuário", "vestuário"),
    "7625": ("Transportes", "transportes"),
    "7660": ("Saúde e cuidados pessoais", "saúde e cuidados pessoais"),
    "7712": ("Despesas pessoais", "despesas pessoais"),
    "7766": ("Educação", "educação"),
    "7786": ("Comunicação", "comunicação"),
}

# The contributions come from changes rounded to 2 decimals, so their sum can
# miss the published index by a hundredth or so. More than this is wrong data.
SUM_TOLERANCE = 0.02


def number(value: float, signed: bool = False) -> str:
    """'4,63', '−0,12' or, signed, '+0,22'."""
    rounded = round(float(value), 2) + 0.0  # + 0.0 turns -0.0 into 0.0
    sign = "−" if rounded < 0 else "+" if signed and rounded > 0 else ""
    return f"{sign}{abs(rounded):.2f}".replace(".", ",")


def month_year(ts: pd.Timestamp) -> str:
    return f"{MONTHS[ts.month - 1]} de {ts.year}"


def month_short(ts: pd.Timestamp) -> str:
    return f"{MONTHS[ts.month - 1][:3]}/{ts:%y}"


# ------------------------------------------------------- 12-month rate


@dataclass(frozen=True)
class Record:
    kind: str  # "maior" or "menor"
    since: Optional[pd.Timestamp]  # last earlier month at or beyond the value; None if there is none
    months: int


@dataclass(frozen=True)
class YearlyRate:
    title: str
    detail: str
    series: pd.Series
    record: Optional[Record]


def find_record(series: pd.Series, min_months: int = MIN_RECORD_MONTHS) -> Optional[Record]:
    """The last value as the highest or lowest in at least `min_months` months."""
    last, earlier = series.iloc[-1], series.iloc[:-1]
    best = None
    for kind, beyond in (("maior", earlier >= last), ("menor", earlier <= last)):
        since = earlier.index[beyond][-1] if beyond.any() else None
        months = len(series) - 1 - (series.index.get_loc(since) if since is not None else 0)
        if months >= min_months and (best is None or months > best.months):
            best = Record(kind, since, months)
    return best


def describe_yearly_rate(label: str, rates: pd.Series) -> Optional[YearlyRate]:
    """What the latest 12-month rate says; None with less than 13 months of data."""
    series = rates.dropna().astype(float).round(2)
    series = series[series.index >= FIRST_COMPARABLE]
    if len(series) < 13:
        return None

    last, previous = series.iloc[-1], series.iloc[-2]
    subject = f"{label} em 12 meses"
    record = find_record(series)
    if record:
        verb = "sobe" if record.kind == "maior" else "cai"
        start = month_year(record.since) if record.since is not None else f"pelo menos {month_year(series.index[0])}"
        title = f"{subject} {verb} a {number(last)}%, {record.kind} nível desde {start}"
        detail = f"Em {month_year(record.since)}, estava em {number(series[record.since])}%." if record.since is not None else ""
        return YearlyRate(title, detail, series, record)

    if last == previous:
        title = f"{subject} fica em {number(last)}%"
    else:
        title = f"{subject} {'sobe' if last > previous else 'cai'} de {number(previous)}% para {number(last)}%"
    year_ago = series.index[-1] - pd.DateOffset(years=1)
    detail = f"Em {month_year(year_ago)}, estava em {number(series[year_ago])}%." if year_ago in series.index else ""
    return YearlyRate(title, detail, series, None)


# ------------------------------------------------- contribution by group


@dataclass(frozen=True)
class GroupContributions:
    title: str
    detail: str
    subtitle: str
    values: pd.Series  # percentage points by group name, largest first


def parse_contributions(rows: list[dict], table: GroupsTable) -> Optional[pd.Series]:
    """
    Percentage points each group added to the month: change × weight / 100.

    `rows` is a SIDRA /values answer for one month. Returns None unless all nine
    groups have both numbers (before the release SIDRA answers only the header).
    """
    found: dict[tuple[str, str], float] = {}
    for row in rows[1:]:
        try:
            found[row["D4C"], row["D2C"]] = float(row["V"])
        except ValueError:  # "..." and "-" stand for missing values
            continue
    try:
        values = {
            name: found[code, table.change] * found[code, table.weight] / 100
            for code, (name, _) in GROUPS.items()
        }
    except KeyError:
        return None
    return pd.Series(values).sort_values(ascending=False, kind="stable")


def fetch_contributions(
    table: GroupsTable,
    reference: pd.Timestamp,
    http: Optional[httpx.Client] = None,
    attempts: int = 4,
    wait_s: float = 15.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Optional[pd.Series]:
    """
    Contributions for the month of `reference`, or None if SIDRA does not have
    them. The groups are in another table than the index, which can be updated
    moments later on the release day, so a missing month is asked for again.
    """
    url = (
        f"{SIDRA_VALUES_URL}/t/{table.table}/n1/all/v/{table.change},{table.weight}"
        f"/p/{reference:%Y%m}/c315/{','.join(GROUPS)}/d/v{table.change}%202,v{table.weight}%204"
    )
    client = http or httpx.Client(timeout=30.0, follow_redirects=True)
    try:
        for attempt in range(attempts):
            if attempt:
                sleep(wait_s)
            try:
                response = client.get(url)
                response.raise_for_status()
                values = parse_contributions(response.json(), table)
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("SIDRA table %s failed: %s", table.table, type(exc).__name__)
                continue
            if values is not None:
                return values
            logger.info("SIDRA table %s does not have %s yet", table.table, f"{reference:%Y-%m}")
        return None
    finally:
        if http is None:
            client.close()


def _leaders(values: pd.Series, target: float) -> str:
    """Groups at `target` once rounded as shown: 'alimentação', 'habitação e vestuário'."""
    in_text = dict(GROUPS.values())
    names = [in_text[name] for name, value in values.items() if round(value, 2) == round(target, 2)]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} e {names[-1]}"


def describe_contributions(
    label: str, values: pd.Series, month_rate: float, reference: pd.Timestamp
) -> Optional[GroupContributions]:
    """Which groups moved the month; None if they do not add up to the published rate."""
    month_rate = round(float(month_rate), 2)
    if abs(values.sum() - month_rate) > SUM_TOLERANCE:
        logger.warning("%s: groups add up to %.3f, but the index is %.2f", label, values.sum(), month_rate)
        return None

    up, down = values.max(), values.min()
    has_up, has_down = round(up, 2) > 0, round(down, 2) < 0
    month = MONTHS[reference.month - 1]
    if month_rate < 0 and has_down:
        title = f"Maior alívio no {label} de {month} veio de {_leaders(values, down)}"
    elif has_up:
        title = f"Maior pressão no {label} de {month} veio de {_leaders(values, up)}"
    else:
        return None

    extremes = [v for v, shown in ((up, has_up), (down, has_down)) if shown]
    detail = "; ".join(f"{_leaders(values, v)}: {number(v, signed=True)} p.p." for v in extremes)
    moved = "alta" if month_rate > 0 else "queda" if month_rate < 0 else "variação"
    subtitle = f"Contribuição de cada grupo para a {moved} de {number(abs(month_rate))}% no mês, em pontos percentuais"
    return GroupContributions(title, detail[0].upper() + detail[1:], subtitle, values)
