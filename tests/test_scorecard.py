from functools import partial

import pytest
from helpers import market_inputs, offers_table, prices_table

from src.reference_strategies import all_in
from src.scorecard import scorecard


def test_scorecard_scores_each_strategy_in_each_test():
    # Six periods: two to learn from, then four scored at fixed prices, or the first two of them re-cleared.
    # A later window (as November comes after Sep-Oct) re-clears the last three.
    # The contingency price was $30. Cleared again, plant A sets it at $10: we offer 100 of the 200 MW needed.
    offers = offers_table(("A", "Energy", 50.0, 1000.0, 5000.0),
                          ("A", "Contingency Reserve", 10.0, 1000.0, 5000.0),
                          ("A", "Regulation", 20.0, 1000.0, 5000.0))
    stacks, system = market_inputs(offers, net_demand_mw=[500.0] * 6)
    system[["contingency_requirement_mw", "regulation_requirement_mw"]] = 200.0
    prices = prices_table(energy=[50.0] * 6, contingency=30.0, regulation=20.0).merge(system, on="period_sgt")

    tests = {"fixed prices": ("2026-11-01 01:00", "2026-11-01 03:00", "fixed prices"),
             "re-cleared": ("2026-11-01 01:00", "2026-11-01 02:00", "re-cleared"),
             "later, re-cleared": ("2026-11-01 01:30", "2026-11-01 03:00", "re-cleared")}
    card = scorecard({"all contingency": partial(all_in, product="Contingency Reserve")}, prices, stacks, tests)

    assert card.index.tolist() == ["all regulation", "all contingency", "perfect foresight"]
    # 100 MW x 0.5 h a period. With RC386 and all the loss on discharge, the 45 MWh above SOC min (50 - 5)
    # back only 45 x 0.85 / 0.5 h = 76.5 MW of contingency, so every period counts as a breach.
    ours = card.loc["all contingency"]
    assert ours[("fixed prices", "without RC386")] == pytest.approx(30 * 100 * 0.5 * 4)
    assert ours[("fixed prices", "with RC386")] == pytest.approx(30 * 76.5 * 0.5 * 4)
    assert ours[("re-cleared", "without RC386")] == pytest.approx(10 * 100 * 0.5 * 2)
    assert ours[("re-cleared", "with RC386")] == pytest.approx(10 * 76.5 * 0.5 * 2)
    assert ours[("later, re-cleared", "without RC386")] == pytest.approx(10 * 100 * 0.5 * 3)
    assert ours[("later, re-cleared", "with RC386")] == pytest.approx(10 * 76.5 * 0.5 * 3)
    assert ours[("SOC breach periods", "most in one test")] == 4
    # At fixed prices, perfect foresight sells the 45 MWh above SOC min (38.25 MWh after the loss) at $50 in one
    # period, as 76.5 MW, and holds contingency at $30 with the rest of its 100 MW
    assert card.loc["perfect foresight", ("fixed prices", "without RC386")] == pytest.approx(
        76.5 * 50 * 0.5 + (4 * 100 - 76.5) * 30 * 0.5)
    # perfect foresight plans for RC386 in the tests that have it, so none of its reserves are cut
    assert card.loc["perfect foresight", ("SOC breach periods", "most in one test")] == 0
