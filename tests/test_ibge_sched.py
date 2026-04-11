import pytest
from unittest.mock import patch, MagicMock
import pandas as pd
from datetime import datetime
import logging

from src.ibge.ibge_sched import run_crawler

MOCK_HTML = """
<ul class="agenda--lista">
    <li>
        <div class="agenda--lista__evento">Indicador Teste - Período de referência</div>
        <div class="agenda--lista__data">10/04/2026</div>
        <p class="metadados metadados--agenda">Referência: 03/2026</p>
    </li>
</ul>
"""

@pytest.fixture
def test_logger():
    return logging.getLogger("test_logger")

@patch('src.ibge.ibge_sched.datetime')
@patch('src.ibge.ibge_sched.pd.read_csv')
@patch('src.ibge.ibge_sched.httpx.Client')
def test_ibge_scheduler_with_data(mock_httpx_client, mock_read_csv, mock_datetime, test_logger):
    # Mock date
    mock_datetime.today.return_value = datetime(2026, 4, 10)

    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.text = MOCK_HTML
    # Ensure raise_for_status() does nothing
    mock_response.raise_for_status.return_value = None 
    
    mock_client_instance = MagicMock()
    mock_client_instance.get.return_value = mock_response
    mock_client_instance.__enter__.return_value = mock_client_instance
    mock_httpx_client.return_value = mock_client_instance

    # Mock pd.read_csv mapping so dropna() passes
    mock_read_csv.return_value = pd.DataFrame([{
        'indicator': 'Indicador Teste - ',
        'table': '123',
        'v': 'value',
        'd': 'desc',
        'subtitle': 'Sub'
    }])

    df = run_crawler(logger=test_logger)

    assert df is not None
    assert not df.empty
    assert isinstance(df, pd.DataFrame)
    assert 'Indicador Teste - ' in df['title'].values

@patch('src.ibge.ibge_sched.datetime')
@patch('src.ibge.ibge_sched.httpx.Client')
def test_ibge_scheduler_no_data_for_today(mock_httpx_client, mock_datetime, test_logger):
    # Today is not 10/04/2026
    mock_datetime.today.return_value = datetime(2026, 4, 11)

    mock_response = MagicMock()
    mock_response.text = MOCK_HTML
    mock_client_instance = MagicMock()
    mock_client_instance.get.return_value = mock_response
    mock_client_instance.__enter__.return_value = mock_client_instance
    mock_httpx_client.return_value = mock_client_instance

    df = run_crawler(logger=test_logger)

    assert df is None

@patch('src.ibge.ibge_sched.httpx.Client')
def test_ibge_scheduler_http_error(mock_httpx_client, test_logger):
    mock_client_instance = MagicMock()
    # Simulate a network error
    mock_client_instance.get.side_effect = Exception("Network error")
    mock_client_instance.__enter__.return_value = mock_client_instance
    mock_httpx_client.return_value = mock_client_instance

    with pytest.raises(Exception):
        run_crawler(logger=test_logger)
