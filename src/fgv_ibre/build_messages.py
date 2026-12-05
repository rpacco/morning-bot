import logging
import pandas as pd

def gen_text(df, title, emojis):
    # Última data da série
    ref_date = df.index[-1].strftime("%m-%Y")
    tweet = f"{emojis} {title} ({ref_date})\n\n"

    # Variações. As séries são números-índice: a variação em 12 meses é ponta a
    # ponta (mesmo número que o FGV divulga como "acumulado em 12 meses").
    var_mom = df.pct_change(1).iloc[-1]
    var_yoy = df.pct_change(12).iloc[-1]

    # Função para emoji de tendência
    def trend_emoji(val):
        return "📈" if val > 0 else "📉" if val < 0 else "➡️"

    # Monta o texto linha por linha
    for col in df.columns:
        mom = var_mom[col]
        yoy = var_yoy[col]
        tweet += (
            f"{col}:\n"
            f"• MoM: {mom:+.2%} {trend_emoji(mom)}\n"
            f"• YoY: {yoy:+.2%} {trend_emoji(yoy)}\n"
        )

    tweet += "\nFonte: @FGVIBRE"
    return tweet

