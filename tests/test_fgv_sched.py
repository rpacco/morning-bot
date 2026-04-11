import pytest
from unittest.mock import patch, MagicMock
import pandas as pd
from datetime import datetime
import logging

from src.fgv_ibre.fgv_sched import run_crawler

MOCK_HTML = """
<ul class="calendario">
    <li>
        <div class="views-field views-field-title">Falso FGV Indicador - Janeiro/2026</div>
        <div class="views-field views-field-field-divulgacao-data">10/04/2026</div>
        <div class="views-field views-field-field-divulgacao-horario">10:00</div>
    </li>
</ul>
"""

@pytest.fixture
def test_logger():
    return logging.getLogger("test_logger")

@patch('src.fgv_ibre.fgv_sched.datetime')
@patch('src.fgv_ibre.fgv_sched.pd.read_json')
@patch('src.fgv_ibre.fgv_sched._get_client')
def test_fgv_scheduler_with_data(mock_get_client, mock_read_json, mock_datetime, test_logger):
    # Mock date
    mock_datetime.today.return_value = datetime(2026, 4, 10)
    
    # Mock HTTP client
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = MOCK_HTML
    mock_response.raise_for_status.return_value = None
    mock_client.get.return_value = mock_response
    mock_get_client.return_value = mock_client

    # Mock pd.read_json so validation passes (matches "Falso FGV Indicador")
    mock_read_json.return_value = pd.DataFrame([{
        'indice': 'Falso FGV Indicador',
        'meta': '[]',
        'codes': '[]',
        'name': 'Falso Ind',
        'subtitle': 'Sub',
        'emojis': '📈'
    }])

    # Execution
    df = run_crawler(logger=test_logger)

    assert df is not None
    assert not df.empty
    assert isinstance(df, pd.DataFrame)
    assert 'Falso FGV Indicador' in df['title'].values

@patch('src.fgv_ibre.fgv_sched.datetime')
@patch('src.fgv_ibre.fgv_sched._get_client')
def test_fgv_scheduler_no_data_for_today(mock_get_client, mock_datetime, test_logger):
    # Missing date mock => today is NOT 2026-04-10
    mock_datetime.today.return_value = datetime(2026, 4, 11)
    
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = MOCK_HTML
    mock_client.get.return_value = mock_response
    mock_get_client.return_value = mock_client

    df = run_crawler(logger=test_logger)

    assert df is None

@patch('src.fgv_ibre.fgv_sched._get_client')
def test_fgv_scheduler_client_failure(mock_get_client, test_logger):
    # If client fails to instantiate, it returns None in the script
    mock_get_client.return_value = None

    df = run_crawler(logger=test_logger)

    # Should gracefully return None as per the try/except blocks
    assert df is None
