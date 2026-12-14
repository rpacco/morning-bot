import pandas as pd
import pytest

from src.bcb.bcb_sched import AGENDAS
from src.run_bcb import match_catalog

CATALOG = pd.read_json('src/bcb/cat_bcb.json')


def calendar(*rows):
    """bcb_calendar's answer: (display name, agenda list) of the events due today."""
    return pd.DataFrame(
        [{'evento': name, 'agenda': agenda, 'descricao': pd.Timestamp(2026, 10, 1)} for name, agenda in rows],
        index=['2026-12-11'] * len(rows),
    )


def test_every_catalog_entry_names_an_agenda_list():
    lists = {name.casefold() for name in AGENDAS}
    assert {name for name in CATALOG['evento'] if name.casefold() not in lists} == set()


def test_ibc_br_is_found_under_its_new_name():
    due = calendar(('Índice de Atividade Econômica do Banco Central (IBC-Br)', 'Índice de atividade econômica (IBC-Br)'))

    df = match_catalog(due, CATALOG)

    assert df['category'].tolist() == ['Prévia do PIB (IBC-BR)']
    assert df['descricao'].tolist() == [pd.Timestamp(2026, 10, 1)]


@pytest.mark.parametrize("agenda, categories", [
    # The list is queried as "Estatísticas Fiscais" and cataloged as "Estatísticas fiscais"
    ('Estatísticas Fiscais', ['Estatísticas fiscais: Primário + Juros']),
    ('Estatísticas do setor externo', ['Balanço de Pagamentos', 'Investimentos diretos no país']),
])
def test_catalog_entries_of_a_list(agenda, categories):
    df = match_catalog(calendar(('Qualquer nome', agenda)), CATALOG)

    assert df['category'].tolist() == categories


def test_events_without_catalog_entries_are_left_out():
    due = calendar(('Reunião do Copom', 'Reuniões do Copom'), ('Fluxo Cambial', 'Fluxo Cambial'))

    assert match_catalog(due, CATALOG).empty
