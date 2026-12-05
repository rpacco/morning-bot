"""
FGV IBRE indices republished by the Central Bank (SGS time series).

Since Dec 2026 the FGV IBRE data portal requires a Cloudflare captcha and
multi-factor authentication to log in, so it can no longer be read by a bot.
The BCB republishes some FGV price indices as monthly % changes in its public
SGS API; this module rebuilds index levels from them, so the FGV text and
chart code keep working unchanged.

Only series whose SGS codes were checked against FGV's own releases are
listed (IGP-M Nov/2026, IGP-DI Oct/2026). IGP-10 is left out: the SGS copy
lags the FGV release by weeks. The FGV surveys (Sondagens, ICE, IIE-Br,
IAEmp, IVAR, Monitor do PIB) have no public source.
"""
import logging
from datetime import date

import pandas as pd
from bcb.sgs import get as sgs_get
from dateutil.relativedelta import relativedelta

# Calendar title (cat_fgv.json "indice") -> {column name: SGS code}
SGS_SERIES: dict[str, dict[str, int]] = {
    "IGP-M e os componentes: IPA-M e IPC-M": {"IGP-M": 189, "IPA-M": 7450, "IPC-M": 7453},
    "IGP-DI e os componentes: IPA-DI, IPC-DI e INCC-DI": {"IGP-DI": 190, "IPA-DI": 225},
}

CHART_MONTHS = 60  # chart_viz plots the last 60 months
HISTORY_MONTHS = 72  # 60 for the chart + 12 for the 12-month change


def index_from_changes(changes: pd.DataFrame, months: int = HISTORY_MONTHS, base_months: int = CHART_MONTHS) -> pd.DataFrame:
    """
    Turn monthly % changes into index levels.

    The result keeps the last `months` rows, rebased so that the first month
    shown in the chart (`base_months` from the end) equals 100.
    """
    levels = (1 + changes.dropna() / 100).cumprod()
    levels = levels.iloc[-months:]
    base = levels.iloc[-min(base_months, len(levels))]
    return levels / base * 100


def get_fgv_from_sgs(columns: dict[str, int], ref_date: date, logger: logging.Logger | None = None) -> pd.DataFrame | None:
    """
    Index levels for `columns` ({name: SGS code}), or None if the SGS does
    not have the reference month yet.
    """
    logger = logger or logging.getLogger(__name__)
    start = ref_date - relativedelta(months=HISTORY_MONTHS + 12)
    changes = sgs_get(codes=columns, start=start.isoformat())

    if changes is None or changes.empty:
        logger.warning("SGS returned no data for %s", list(columns))
        return None

    last = changes.dropna().index[-1].date()
    if last != ref_date:
        logger.warning("SGS not updated yet for %s: last month %s, expected %s", list(columns), last, ref_date)
        return None

    return index_from_changes(changes)


def describe_base(levels: pd.DataFrame) -> str:
    """Note for the chart subtitle, e.g. 'número-índice, nov/2021 = 100'."""
    months = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
    base = levels.index[-min(CHART_MONTHS, len(levels))]
    return f"número-índice, {months[base.month - 1]}/{base.year} = 100"
