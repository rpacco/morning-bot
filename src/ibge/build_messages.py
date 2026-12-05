import logging

from src.ibge.ibge import is_quarterly, quarter_label


def gen_text(df, name):
    last = df.index[-1]
    reference = quarter_label(last) if is_quarterly(df) else last.date().strftime("%m-%Y")
    tweet_text = f'## {name}, referência {reference}:\n\n'
    dict_var = {
        'Variação acumulada em 12 meses': 'em 12 meses',
        'Variação mensal': 'mensal',
        'Variação acumulada em 4 trimestres': 'acumulada em 4 trimestres',
        'Variação trimestral': 'frente ao trimestre anterior',
    }
    for col, value in df.iloc[-1,].items():
        if value > 0:
            tweet_text += f"\U0001F4C8 Alta de {value:.2f}% {dict_var.get(col, col)}.\n"
        else:
            tweet_text += f"\U0001F4C9 Queda de {value:.2f}% {dict_var.get(col, col)}.\n"

    tweet_text += "\nFonte: IBGE @ibgecomunica"

    return tweet_text
