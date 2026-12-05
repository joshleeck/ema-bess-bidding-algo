"""Chart style shared by the notebooks (exploration only; the bidding algorithm doesn't use it)."""

import matplotlib.pyplot as plt

from src.data_loading import load_stacks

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


def plot_available_mw(stacks=None, ax=None):
    """Plot each facility's available capacity over time, loading training stacks by default.

    Offer rows repeat each facility's available capacity across products and price bands, so the plotted data
    is reduced to one value per facility and period. Returns the axes for further customization.
    """
    stacks = load_stacks() if stacks is None else stacks
    if ax is None:
        _, ax = plt.subplots(figsize=(12, 5))

    capacity = stacks.groupby(["facility_id", "period_sgt"], as_index=False, sort=True)["available_mw"].first()
    for facility_id, rows in capacity.groupby("facility_id", sort=True):
        ax.plot(rows["period_sgt"], rows["available_mw"], label=str(facility_id))

    total_ax = ax.twinx()
    total_ax.grid(False)
    total_ax.spines["right"].set_visible(True)
    total = capacity.groupby("period_sgt", as_index=False, sort=True)["available_mw"].sum()
    total_ax.plot(total["period_sgt"], total["available_mw"], color=GREY, linewidth=2.5, linestyle="--",
                  label="Total")

    ax.set(title="Available capacity by facility and total", xlabel="Trading period (SGT)",
           ylabel="Available capacity (MW)")
    total_ax.set_ylabel("Total available capacity (MW)")
    handles, labels = ax.get_legend_handles_labels()
    total_handles, total_labels = total_ax.get_legend_handles_labels()
    ax.legend(handles + total_handles, labels + total_labels, loc="lower left", bbox_to_anchor=(0, 1.24, 1, 0),
              mode="expand", ncols=6, borderaxespad=0)
    return ax
