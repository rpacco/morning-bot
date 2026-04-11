import logging
import pandas as pd

def gen_text(df, title, emojis):
    # Última data da série
    ref_date = df.index[-1].strftime("%m-%Y")
    tweet = f"{emojis} {title} ({ref_date})\n\n"

    # Variações
    var_mom = df.pct_change(1).iloc[-1]
    var_yoy = (df.rolling(12).sum() / df.shift(12).rolling(12).sum() - 1).iloc[-1]

    # Função para emoji de tendência
    def trend_emoji(val):
        return "📈" if val > 0 else "📉" if val < 0 else "➡️"

    # Monta o texto linha por linha
    for col in df.columns:
        mom = var_mom[col]
        yoy = var_yoy[col]
        tweet += (
            f"{col}:\n"
            f"• MoM: {mom:+.1%} {trend_emoji(mom)}\n"
            f"• YoY: {yoy:+.1%} {trend_emoji(yoy)}\n"
        )

    tweet += "\nFonte: @FGVIBRE"
    return tweet

# Re-export create_tweet from the centralized Twitter client.
from utils.twitter_client import create_tweet  # noqa: F401
