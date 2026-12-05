import logging
import pandas as pd

# Index names of the series returned by get_ibge_index. The quarterly name is
# what tells wrangle/gen_text/gen_chart to label periods as quarters.
MONTH_INDEX = "ano_mes"
QUARTER_INDEX = "trimestre"

# SIDRA's name for the period dimension (D3N in the header row) of quarterly
# tables such as 5932 (PIB). "Trimestre Móvel" (PNAD) is coded YYYYMM by its
# last month, so it is parsed like a monthly table.
SIDRA_QUARTER = "Trimestre"


def parse_sidra_period(code, quarterly: bool) -> pd.Timestamp:
    """
    First day of the last month covered by a SIDRA period code.

    Monthly codes are YYYYMM. Quarterly codes are YYYYQQ ("202603" is the 3rd
    quarter of 2026), so a quarter maps to its last month (2026-09-01), the same
    month the IBGE calendar gives as the release reference.
    """
    code = str(code)
    year, period = int(code[:4]), int(code[4:])
    if quarterly:
        if not 1 <= period <= 4:
            raise ValueError(f"Invalid SIDRA quarter code: {code}")
        period *= 3
    return pd.Timestamp(year=year, month=period, day=1)


def is_quarterly(df: pd.DataFrame) -> bool:
    """Whether a series built by get_ibge_index is indexed by quarters."""
    return df.index.name == QUARTER_INDEX


def quarter_label(ts: pd.Timestamp, sep: str = "/") -> str:
    """'3º tri/2026' for any month of the 3rd quarter of 2026."""
    return f"{(ts.month - 1) // 3 + 1}º tri{sep}{ts.year}"


def parse_sidra(raw: pd.DataFrame) -> pd.DataFrame:
    """
    Pivot a SIDRA /values answer into one column per variable (D2N).

    The first row of the answer is the header (column descriptions). The index
    holds the last month of each period and is named QUARTER_INDEX for
    quarterly tables, MONTH_INDEX otherwise.
    """
    quarterly = raw.iloc[0]["D3N"] == SIDRA_QUARTER
    df = raw.iloc[1:][["V", "D3C", "D2N"]].rename(columns={"V": "valor"})
    df["periodo"] = [parse_sidra_period(code, quarterly) for code in df["D3C"]]
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce", downcast="float")
    df = df.dropna()
    df = df.pivot_table(index="periodo", columns="D2N", values="valor", aggfunc="first").dropna()
    df.index.name = QUARTER_INDEX if quarterly else MONTH_INDEX
    return df


def get_ibge_index(indicador, referencia, table, v, d, name):
    """
    Retrieves and processes IBGE (Brazilian Institute of Geography and Statistics) index data from the API.

    Parameters:
        indicador (str): Calendar title of the release.
        referencia (pd.Timestamp): Last month covered by the release, from the calendar.
        table, v, d (str): SIDRA table, variables and formatting parameters (cat_ibge.csv).
        name (str): Display name of the indicator.

    Returns:
        pandas.DataFrame: One column per variable, indexed by the last month of each
                          period (see parse_sidra), or None if SIDRA does not have
                          the `referencia` period yet.
    """
    # setting url endpoint
    url = (
    "https://apisidra.ibge.gov.br/values/"
    f"t/{table}/"
    "n1/all/"
    f"v/{v}/"
    f"p/all/{d}"
    )
    df = parse_sidra(pd.read_json(url))

    if not df.empty and df.index[-1].date() == referencia.date():
        return df
    else:
        last = df.index[-1].date() if not df.empty else None
        logging.info(f'Dados não atualizados na fonte ({name}: último período {last}, esperado {referencia.date()})')
        return None
