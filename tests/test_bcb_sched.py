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


# The BCB renames events in its agenda: in 2026 the IBC-Br list returns
# "Índice de Atividade Econômica do Banco Central (IBC-Br)".
IBC_BR_LIST = 'Índice de atividade econômica (IBC-Br)'
IBC_BR_NAME = 'Índice de Atividade Econômica do Banco Central (IBC-Br)'


def agenda_answer(events_by_list):
    """requests.get stand-in that answers each agenda list with its own events."""
    def get(url, *args, **kwargs):
        response = MagicMock(ok=True)
        list_name = url.split('lista=', 1)[1].split('&', 1)[0]
        response.json.return_value = {'conteudo': events_by_list.get(list_name, [])}
        return response
    return get


def event(name, day, reference):
    return {'evento': name, 'dataEvento': f'{day}T09:30:00', 'fimEvento': None,
            'descricao': f'<p>Referência​ {reference}​</p>'}


@patch('src.bcb.bcb_sched.datetime')
@patch('src.bcb.bcb_sched.requests.get')
def test_bcb_calendar_keeps_the_list_of_each_event(mock_get, mock_datetime, test_logger, caplog):
    mock_datetime.today.return_value = datetime(2026, 12, 11)
    mock_get.side_effect = agenda_answer({IBC_BR_LIST: [event(IBC_BR_NAME, '2026-12-11', 'outubro de 2026')]})

    with caplog.at_level(logging.INFO, logger=test_logger.name):
        df = bcb_calendar('mes', logger=test_logger)

    assert len(df) == 1
    row = df.iloc[0]
    assert row['evento'] == IBC_BR_NAME
    assert row['agenda'] == IBC_BR_LIST
    assert row['descricao'] == pd.Timestamp(2026, 10, 1)
    # One event due today is counted as one, not as the number of columns
    assert "1 indicators release predicted for today" in caplog.text


@patch('src.bcb.bcb_sched.datetime')
@patch('src.bcb.bcb_sched.requests.get')
def test_fluxo_cambial_follows_the_external_sector_list(mock_get, mock_datetime, test_logger):
    # 3 business days after the external sector release, whatever its display name
    mock_datetime.today.return_value = datetime(2026, 12, 23)
    mock_get.side_effect = agenda_answer({
        'Estatísticas do setor externo': [event('Setor externo (novo nome)', '2026-12-18', 'novembro de 2026')],
    })

    df = bcb_calendar('mes', logger=test_logger)

    assert df['evento'].tolist() == ['Fluxo Cambial']
    assert df['agenda'].tolist() == ['Fluxo Cambial']
