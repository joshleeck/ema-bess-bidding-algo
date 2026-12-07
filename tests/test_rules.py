import pandas as pd
import pytest
from helpers import periods, prices_table

from src import rules as rule_config
from src.backtest import evaluate
from src.bids import bid_table, validate_bids
from src.planning import best_schedule, schedule_bids
from src.rules import Rules


def test_rules_defaults_and_replace():
    default = Rules()
    assert default.regulation_room_to_charge is False
    assert default.reserve_decimals == 1
    assert default.skipped_rules() == ()

    relaxed = default.replace(whole_cent_prices=False, zero_mw_priced_zero=False)
    assert set(relaxed.skipped_rules()) == {"price not in whole cents", "0 MW band not priced at $0.00"}


def test_rules_rejects_negative_reserve_decimals():
    with pytest.raises(ValueError):
        Rules(reserve_decimals=-1)


@pytest.mark.parametrize("set_as_default", [False, True])
def test_rules_reach_planning_validation_and_backtest(monkeypatch, set_as_default):
    # Regression test: settings must reach every function that uses them, whether they're passed in as
    # `rules` or set as DEFAULT at runtime (module-level constants used to be bound at import time). So each
    # setting here differs from its default.
    custom = Rules(regulation_room_to_charge=True, reserve_decimals=2, whole_cent_prices=False)
    rules = custom
    if set_as_default:
        monkeypatch.setattr(rule_config, "DEFAULT", custom)
        rules = None

    # The first period charges 20.03 MW, to sell 100 MW at $1,000 next. Without room to charge, it holds as much
    # regulation as SOC at the start (50 MWh) backs: 45 x 0.922 / 0.5 h = 82.98 MW. With it, only 77.59 MW.
    plan = best_schedule(prices_table(energy=[1.0, 1000.0], regulation=20.0), rules=rules)
    assert plan["regulation_mw"].iloc[0] == pytest.approx(77.59, abs=0.001)

    # The first period fills the battery. A full battery has no room to charge, so it can't hold regulation.
    schedule = pd.DataFrame({"energy_mw": [-100.0, 0.0], "regulation_mw": [0.0, 79.95]})
    bids = schedule_bids(periods(2), schedule, rules=rules)
    assert bids.loc[bids["product"] == "Regulation", "mw"].tolist() == [79.95]  # 2 decimals kept
    assert validate_bids(bids, rules=rules) == []
    assert validate_bids(bid_table(periods(1), "Regulation", 1, 0.001, 10.0), rules=rules) == []  # not whole cents

    prices = prices_table(energy=[100.0, 300.0], regulation=20.0)
    res = evaluate(bids, prices, rules=rules)  # checks the bids again
    assert res["regulation_mw"].tolist() == pytest.approx([0.0, 0.0])
