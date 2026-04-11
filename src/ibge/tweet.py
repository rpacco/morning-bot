import logging


def gen_text(df, name):
    tweet_text = f'## {name}, referência {df.index[-1].date().strftime("%m-%Y")}:\n\n'
    dict_var = {'Variação acumulada em 12 meses': 'em 12 meses', 'Variação mensal': 'mensal'}
    for col, value in df.iloc[-1,].items():
        if value > 0:
            tweet_text += f"\U0001F4C8 Alta de {value:.2f}% {dict_var.get(col, col)}.\n"
        else:
            tweet_text += f"\U0001F4C9 Queda de {value:.2f}% {dict_var.get(col, col)}.\n"
            
    tweet_text += "\nFonte: IBGE @ibgecomunica"

    return tweet_text

# Re-export create_tweet from the centralized Twitter client.
from utils.twitter_client import create_tweet  # noqa: F401
