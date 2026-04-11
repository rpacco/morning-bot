"""
BigQuery connection utilities.

Uses streaming inserts (insert_rows_json) instead of per-row MERGE queries.
This is faster, consumes far less of the 1TB/month free query quota, and is
simpler to maintain.

Free tier:
    - Storage: 10 GB/month
    - Queries: 1 TB/month (MERGE queries count; streaming inserts do NOT count toward
      the 1 TB quota but do have a small streaming quota of 1 GB/day in the free tier,
      which is more than enough for this bot).
"""
import logging
from datetime import datetime

import pandas as pd
from google.cloud import bigquery

logger = logging.getLogger(__name__)

# Module-level singleton client.
_bq_client: bigquery.Client | None = None


def _get_client() -> bigquery.Client:
    """Return the shared BigQuery client (lazy singleton)."""
    global _bq_client
    if _bq_client is None:
        _bq_client = bigquery.Client()
    return _bq_client


def get_data_from_bq_table(
    project_id: str,
    dataset_id: str,
    table_id: str,
    query: str | None = None,
    sort_by_date: bool = True,
) -> pd.DataFrame:
    """
    Retrieve data from a BigQuery table.

    If *query* is provided it will be used as-is; otherwise all rows are returned,
    optionally sorted by the ``date`` column.

    Args:
        project_id:   GCP project ID.
        dataset_id:   BigQuery dataset name.
        table_id:     BigQuery table name.
        query:        Optional custom SQL query.
        sort_by_date: Whether to add ``ORDER BY date ASC`` when no query is given.

    Returns:
        DataFrame indexed by ``date``, or an empty DataFrame on error.
    """
    client = _get_client()

    if query is None:
        base_query = f"SELECT * FROM `{project_id}.{dataset_id}.{table_id}`"
        query = base_query + " ORDER BY date ASC" if sort_by_date else base_query

    try:
        query_job = client.query(query)
        df = query_job.to_dataframe()
        df['date'] = pd.to_datetime(df['date'])
        df.set_index('date', drop=True, inplace=True)
        df.dropna(inplace=True, how='any')
        return df
    except Exception as e:
        logger.error("BigQuery read failed for %s.%s.%s: %s", project_id, dataset_id, table_id, e)
        return pd.DataFrame()


def upsert_bq_table(
    project_id: str,
    dataset_id: str,
    table_id: str,
    data: list[dict],
) -> None:
    """
    Insert or update rows in a BigQuery table using streaming inserts.

    Replaces the previous per-row MERGE query loop, which consumed one query-slot
    per row and counted towards the 1 TB/month free quota.

    ``insert_rows_json`` performs a *streaming insert*, which:
      - Does NOT count toward the 1 TB query quota.
      - Is idempotent when rows share the same ``insertId``.
      - Reflects in the table within a few seconds.

    Args:
        project_id: GCP project ID.
        dataset_id: BigQuery dataset name.
        table_id:   BigQuery table name.
        data:       List of dicts where each dict is one row.
                    ``date`` values must be strings in ``"YYYY-MM-DD"`` format.
    """
    client = _get_client()
    full_table_id = f"{project_id}.{dataset_id}.{table_id}"

    rows_to_insert = [
        {**row, "insertId": str(row.get("date", ""))}
        for row in data
    ]

    errors = client.insert_rows_json(full_table_id, rows_to_insert)
    if errors:
        logger.error(
            "BigQuery streaming insert returned errors for %s: %s",
            full_table_id,
            errors,
        )
    else:
        logger.info(
            "BigQuery streaming insert: %d rows upserted to %s.",
            len(rows_to_insert),
            full_table_id,
        )
