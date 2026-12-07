from functools import partial

import pandas as pd
import pytest
from helpers import market_inputs, offers_table, prices_table

from src import battery
from src import rules as rule_config
from src.bids import bid_table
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


def test_scorecard_scores_with_the_rules_given():
    # Fill the battery in the window's first period, then offer 100 MW of regulation at $0.00. A full battery has
    # no room to charge, so EMA cuts that regulation only if it checks room to charge (regulation_room_to_charge).
    offers = offers_table(("A", "Energy", 50.0, 1000.0, 5000.0), ("A", "Regulation", 20.0, 1000.0, 5000.0))
    stacks, system = market_inputs(offers, net_demand_mw=[500.0] * 4)
    system["regulation_requirement_mw"] = 200.0
    prices = prices_table(energy=[50.0] * 4, regulation=20.0).merge(system, on="period_sgt")

    def fill_then_regulation(history, periods):
        fill = bid_table(periods.iloc[:1], "Energy", 1, 4500.0, -battery.max_charge_mw(battery.SOC_START_MWH))
        return pd.concat([fill, bid_table(periods.iloc[1:], "Regulation", 1, 0.0, 100.0)], ignore_index=True)

    tests = {"window": ("2026-11-01 01:00", "2026-11-01 02:00")}
    no_room = rule_config.DEFAULT.replace(regulation_room_to_charge=False)
    checked = scorecard({"fill": fill_then_regulation}, prices, stacks, tests).loc["fill"]
    unchecked = scorecard({"fill": fill_then_regulation}, prices, stacks, tests, rules=no_room).loc["fill"]
    assert unchecked["window"] - checked["window"] == pytest.approx(100 * 20.0 * 0.5)  # the regulation held
    assert checked["most SOC breach periods in a test"] == 1
    assert unchecked["most SOC breach periods in a test"] == 0
