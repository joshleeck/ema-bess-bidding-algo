from functools import partial

import pytest
from helpers import market_inputs, offers_table, prices_table

from src.reference_strategies import all_in
from src.scorecard import scorecard


def test_scorecard_scores_each_strategy_in_the_four_tests():
    # Six periods: two to learn from, then four scored at fixed prices, or the first two of them re-cleared.
    # The contingency price was $30. Cleared again, plant A sets it at $10: we offer 100 of the 200 MW needed.
    offers = offers_table(("A", "Energy", 50.0, 1000.0, 5000.0),
                          ("A", "Contingency Reserve", 10.0, 1000.0, 5000.0),
                          ("A", "Regulation", 20.0, 1000.0, 5000.0))
    stacks, system = market_inputs(offers, net_demand_mw=[500.0] * 6)
    system[["contingency_requirement_mw", "regulation_requirement_mw"]] = 200.0
    prices = prices_table(energy=[50.0] * 6, contingency=30.0, regulation=20.0).merge(system, on="period_sgt")

    card = scorecard({"all contingency": partial(all_in, product="Contingency Reserve")}, prices, stacks,
                     start="2026-11-01 01:00", fixed_end="2026-11-01 03:00", recleared_end="2026-11-01 02:00")

    assert card.index.tolist() == ["all regulation", "all contingency", "perfect foresight"]
    # 100 MW x 0.5 h a period. With RC386 and all the loss on discharge, the 45 MWh above SOC min (50 - 5)
    # back only 45 x 0.85 / 0.5 h = 76.5 MW of contingency, so every period counts as a breach.
    ours = card.loc["all contingency"]
    assert ours[("fixed prices", "without RC386")] == pytest.approx(30 * 100 * 0.5 * 4)
    assert ours[("fixed prices", "with RC386")] == pytest.approx(30 * 76.5 * 0.5 * 4)
    assert ours[("re-cleared", "without RC386")] == pytest.approx(10 * 100 * 0.5 * 2)
    assert ours[("re-cleared", "with RC386")] == pytest.approx(10 * 76.5 * 0.5 * 2)
    assert ours[("SOC breach periods", "most in one test")] == 4
    # perfect foresight plans for RC386 in the tests that have it, so none of its reserves are cut
    assert card.loc["perfect foresight", ("SOC breach periods", "most in one test")] == 0
