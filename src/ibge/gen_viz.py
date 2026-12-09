import matplotlib.pyplot as plt
import numpy as np
import matplotlib.lines as mlines
from io import BytesIO

from src.ibge.ibge import is_quarterly, quarter_label

# Canonical columns (set by canonical_columns) and legend labels of the two series drawn
# per chart: (short-term column, long-term column, short legend, long legend)
MONTHLY_SERIES = ('Variação mensal', 'Variação acumulada em 12 meses', '% MoM', '% YoY')
QUARTERLY_SERIES = ('Variação trimestral', 'Variação acumulada em 4 trimestres', '% QoQ', '% acum. 4 tri')


def series_spec(df):
    return QUARTERLY_SERIES if is_quarterly(df) else MONTHLY_SERIES


def period_labels(df):
    if is_quarterly(df):
        # two lines ("3º tri" over "2026"): one line does not fit 13 bars
        return [quarter_label(x, sep="\n") for x in df.index]
    return [x.strftime("%b/%y") for x in df.index]


def canonical_columns(df):
    """Copy of a SIDRA series with the column names the texts and charts use."""
    quarterly = is_quarterly(df)

    # Define the patterns and their corresponding names
    def map_column(col):
        col_lower = col.lower()
        if quarterly:
            # SIDRA 5932 (PIB): "Taxa acumulada em quatro trimestres (em relação ao
            # mesmo período do ano anterior)" and "Taxa trimestre contra trimestre
            # imediatamente anterior"
            if 'quatro trimestres' in col_lower or '4 trimestres' in col_lower:
                return 'Variação acumulada em 4 trimestres'
            elif 'trimestre imediatamente anterior' in col_lower:
                return 'Variação trimestral'
            return col
        if any(item in col_lower for item in ['12 meses', 'ano anterior']):
            return 'Variação acumulada em 12 meses'
        elif 'mês' in col_lower or 'mensal' in col_lower:
            return 'Variação mensal'
        else:
            return col  # Return the original column name if no pattern matches

    return df.set_axis([map_column(col) for col in df.columns], axis=1)


def wrangle(df):
    """The last 13 periods, with canonical column names."""
    return canonical_columns(df).iloc[-13:]

def gen_chart(df, name, subtitle):
    dpi = 100
    figsize_inches = (1024 / dpi, 762 / dpi)
    fig = plt.figure(figsize=figsize_inches, dpi=dpi)

    short_col, long_col, short_legend, long_legend = series_spec(df)

    bar_width = 0.4
    x_positions = np.arange(len(df))
    plt.xlim(-0.7, len(df) -0.3)

    plt.bar(x_positions - bar_width/2, df[short_col], width=bar_width, label='Valor MM', color='royalblue')
    plt.bar(x_positions + bar_width/2, df[long_col], width=bar_width, label='Valor 12MM', color='orange')

    plt.xticks(ticks=x_positions, labels=period_labels(df), size=14, color='darkslategray')
    plt.ylabel('')
    plt.yticks([])
    plt.tick_params(axis='x', length=0, width=0)

    for index, (value_mm, value_12mm) in enumerate(zip(df[short_col], df[long_col])):
        plt.text(index - bar_width/2, value_mm, f'{value_mm:.2f}', ha='center', va='bottom' if value_mm >= 0 else 'top', fontsize=12, color='darkslategray')
        plt.text(index + bar_width/2, value_12mm, f'{value_12mm:.2f}', ha='center', va='bottom' if value_12mm >= 0 else 'top', fontsize=12, color='darkslategray')

    ax = plt.gca()
    for label in ax.get_xticklabels():
        label.set_horizontalalignment('center')

    # Add title and subtitle
    plt.text(
        x=0, 
        y=1.18,  
        s=f"{name}", 
        fontsize=36, 
        fontweight="bold",
        ha="left",
        transform=plt.gca().transAxes  
    )
    plt.text(
        x=0, 
        y=1.13,  
        s=f"{subtitle}. Fonte: IBGE", 
        fontsize=16, 
        ha="left",
        transform=plt.gca().transAxes  
    )
    plt.text(
        x=0, 
        y=1.08,  
        s="@EconDataViz", 
        fontsize=13, 
        fontweight='heavy',
        ha="left",
        transform=plt.gca().transAxes  
    )

    # Remove borders
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_visible(False)
    ax.spines['bottom'].set_visible(False)

    legend_handles = [
        mlines.Line2D([], [], marker='s', markersize=15, linestyle='None', color='w', markerfacecolor='royalblue', label=short_legend),
        mlines.Line2D([], [], marker='s', markersize=15, linestyle='None', color='w', markerfacecolor='orange', label=long_legend)
    ]

    plt.legend(handles=legend_handles, loc='upper center', bbox_to_anchor=(0.5, 1.1), ncol=2, frameon=False, prop={'size': 16})

    plt.tight_layout()
    plt.subplots_adjust(top=0.9, bottom=0.15)

    # Save the plot to a BytesIO object
    img_buffer = BytesIO()
    plt.savefig(img_buffer, format='jpg', bbox_inches='tight')
    img_buffer.seek(0)  # Move the cursor to the beginning of the BytesIO object

    # Return the BytesIO object
    return img_buffer

