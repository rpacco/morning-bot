import logging
from datetime import datetime
from bcb.sgs import get as sgs_get
import pandas as pd
import requests
from requests.adapters import HTTPAdapter


def get_bc_serie(series: list, name: str, colunas: list, reference: datetime.date, raw: bool = False, multiplicador: int = 1):
    # Use a proper Session with a custom User-Agent instead of monkey-patching
    # the global requests.get, which is not thread-safe.
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
    })
    adapter = HTTPAdapter(max_retries=3)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    dict_codes = dict(zip(colunas, series))
    try:
        df_merged = sgs_get(codes=dict_codes)
        df_merged.rename_axis('data', axis='index', inplace=True)
    except Exception as e:
        logging.error(f"Error fetching BCB series {name}: {e}")
        return None
        
    df_merged = df_merged * multiplicador
    df_merged.name = name
    
    if raw:
        df_merged['MoM'] = df_merged['MoM'].pct_change(1) * 100
        # df_merged['YoY'] = df_merged['YoY'].pct_change(12) * 100
        df_merged['YoY'] = ((df_merged['YoY'].rolling(12).sum() / df_merged['YoY'].shift(12).rolling(12).sum()) - 1)*100

    if df_merged.index[-1].date() == reference.date():
        return df_merged
    else:
        logging.info('Dados não atualizados na fonte')
        return None
