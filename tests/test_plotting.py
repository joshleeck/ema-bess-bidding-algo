import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import src.plotting as plotting


def test_plot_available_mw_uses_loaded_stacks_and_deduplicates_facilities(monkeypatch):
    times = pd.DatetimeIndex(["2026-06-03 00:00", "2026-06-03 00:30"], tz="Asia/Singapore")
    stacks = pd.DataFrame({
        "period_sgt": [times[1], times[0], times[0], times[1], times[0]],
        "facility_id": ["B", "A", "A", "A", "B"],
        "available_mw": [0.0, 100.0, 100.0, 80.0, 200.0],
    })
    loaded = []

    def load_test_stacks():
        loaded.append(True)
        return stacks

    monkeypatch.setattr(plotting, "load_stacks", load_test_stacks)
    with plt.rc_context():
        plotting.use_chart_style()
        ax = plotting.plot_available_mw()

    assert loaded == [True]
    assert len(ax.lines) == 2
    lines = {line.get_label(): line for line in ax.lines}
    assert list(lines["A"].get_ydata()) == [100.0, 80.0]
    assert list(lines["B"].get_ydata()) == [200.0, 0.0]
    assert ax.get_ylabel() == "Available capacity (MW)"
    total_ax = ax.figure.axes[1]
    assert len(total_ax.lines) == 1
    assert list(total_ax.lines[0].get_ydata()) == [300.0, 80.0]
    assert total_ax.get_ylabel() == "Total available capacity (MW)"
    assert {text.get_text() for text in ax.get_legend().get_texts()} == {"A", "B", "Total"}
    ax.figure.canvas.draw()
    renderer = ax.figure.canvas.get_renderer()
    legend = ax.get_legend()
    assert abs(legend.get_window_extent(renderer).width - ax.get_window_extent(renderer).width) < 1
    labels = [legend.get_window_extent(renderer), ax._left_title.get_window_extent(renderer),
              ax.xaxis.label.get_window_extent(renderer), ax.yaxis.label.get_window_extent(renderer),
              total_ax.yaxis.label.get_window_extent(renderer)]
    assert all(not first.overlaps(second) for index, first in enumerate(labels)
               for second in labels[index + 1:])
    plt.close(ax.figure)