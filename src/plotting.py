"""Chart style shared by the notebooks (exploration only; the bidding algorithm doesn't use it)."""

import matplotlib.pyplot as plt

# one colour per strategy, the same in every chart
OURS, PERFECT, GREY = "#257de0", "#f47230", "#666666"


def use_chart_style():
    plt.rcParams.update({
        "timezone": "Asia/Singapore",  # show time axes in SGT, like the data
        "axes.grid": True, "grid.color": "#e7e7e7", "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False, "axes.titlelocation": "left",
        "legend.frameon": False, "figure.constrained_layout.use": True,
    })


def legend_above(ax):
    """Put the legend above the chart, so it doesn't cover any data."""
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=3, borderaxespad=0.2)
