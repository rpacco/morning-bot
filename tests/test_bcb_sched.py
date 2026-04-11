import pytest
from unittest.mock import patch, mock_open, MagicMock
import pandas as pd
from datetime import datetime
import logging

from src.bcb.bcb_sched import bcb_calendar

@pytest.fixture
def test_logger():
    return logging.getLogger("test_logger")

@patch('src.bcb.bcb_sched.datetime')
@patch('src.bcb.bcb_sched.requests.get')
def test_bcb_calendar_with_data(mock_get, mock_datetime, test_logger):
    # Fix the date to ensure deterministic 'today'
    target_date = datetime(2026, 4, 10)
    mock_datetime.today.return_value = target_date

    # Mock the requests.get response
    mock_response = MagicMock()
    mock_response.ok = True
    mock_response.json.return_value = {
        'conteudo': [
            {
                'evento': 'Estatísticas do setor externo',
                'dataEvento': '2026-04-10T10:00:00Z',
                'fimEvento': None,
                'descricao': '<p>Março de 2026</p>'
            }
        ]
    }
    mock_get.return_value = mock_response

    # Optional: Mock the json.load for month_map if you want to avoid file dependency
    # but since it's a local test, relying on the actual month_map.json is usually fine.
    
    df = bcb_calendar('mes', logger=test_logger)

    # Validate
    assert df is not None
    assert not df.empty
    assert isinstance(df, pd.DataFrame)
    
    # We expect 'Estatísticas do setor externo'
    events = df['evento'].tolist()
    assert 'Estatísticas do setor externo' in events

@patch('src.bcb.bcb_sched.datetime')
@patch('src.bcb.bcb_sched.requests.get')
def test_bcb_calendar_no_data_for_today(mock_get, mock_datetime, test_logger):
    mock_datetime.today.return_value = datetime(2026, 4, 10)
    
    mock_response = MagicMock()
    mock_response.ok = True
    mock_response.json.return_value = {
        'conteudo': [
            {
                'evento': 'Estatísticas do setor externo',
                'dataEvento': '2026-04-11T10:00:00Z', # Different day
                'fimEvento': None,
                'descricao': '<p>Março de 2026</p>'
            }
        ]
    }
    mock_get.return_value = mock_response

    df = bcb_calendar('mes', logger=test_logger)
    
    # Should return None because no data matches 'today' (2026-04-10) 
    # except 'Fluxo Cambial' which adds 3 BDays to 2026-04-11 (so it'll be 2026-04-16)
    assert df is None

@patch('src.bcb.bcb_sched.datetime')
@patch('src.bcb.bcb_sched.requests.get')
def test_bcb_calendar_api_failure(mock_get, mock_datetime, test_logger):
    mock_datetime.today.return_value = datetime(2026, 4, 10)
    
    mock_response = MagicMock()
    mock_response.ok = False
    mock_get.return_value = mock_response

    df = bcb_calendar('mes', logger=test_logger)
    
    # If API fails, dataframe is built empty, so no matches for the date
    assert df is None
