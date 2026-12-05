from functools import partial

import pytest
from helpers import market_inputs, offers_table, prices_table

from src.reference_strategies import all_in
from src.scorecard import scorecard


def test_scorecard_scores_each_strategy_in_each_test():
    # Six periods: two before the window (for the plants' ramp limits), then two re-cleared. A later window (as November comes after Sep-Oct)
    # re-clears the last three.
    # The contingency price was $30. Cleared again, plant A sets it at $10: we offer 100 of the 200 MW needed.
    offers = offers_table(("A", "Energy", 50.0, 1000.0, 5000.0),
                          ("A", "Contingency Reserve", 10.0, 1000.0, 5000.0),
                          ("A", "Regulation", 20.0, 1000.0, 5000.0))
    stacks, system = market_inputs(offers, net_demand_mw=[500.0] * 6)
    system[["contingency_requirement_mw", "regulation_requirement_mw"]] = 200.0
    prices = prices_table(energy=[50.0] * 6, contingency=30.0, regulation=20.0).merge(system, on="period_sgt")

    tests = {"first": ("2026-11-01 01:00", "2026-11-01 02:00"),
             "later": ("2026-11-01 01:30", "2026-11-01 03:00")}
    card = scorecard({"all contingency": partial(all_in, product="Contingency Reserve")}, prices, stacks, tests)

    assert card.index.tolist() == ["all regulation", "all contingency", "perfect foresight"]
    # 100 MW offered, but SOC at 50 MWh backs only 45 x 0.922 / 0.5 h = 82.98 MW (FAQ 8), so every period
    # counts as a breach. The cut comes after clearing, so the price stays at $10.
    held_mw = 45 * 0.85**0.5 / 0.5
    ours = card.loc["all contingency"]
    assert ours["first"] == pytest.approx(10 * held_mw * 0.5 * 2)
    assert ours["later"] == pytest.approx(10 * held_mw * 0.5 * 3)
    assert ours["most SOC breach periods in a test"] == 3
    # perfect foresight plans within the SOC limits, so none of its reserves are cut
    assert card.loc["perfect foresight", "most SOC breach periods in a test"] == 0
