import pandas as pd
import pytest
from helpers import periods, prices_table

from src import rules as rule_config
from src.backtest import evaluate
from src.bids import validate_bids
from src.planning import always_charge_price, schedule_bids
from src.rules import Rules


def test_rules_defaults_and_replace():
    default = Rules()
    assert default.reserve_headroom is True
    assert default.planning_split == "all_on_discharge"
    assert default.evaluation_split == "even"
    assert default.stack_delay_mode == "publication_time"
    assert default.rc383_energy_bands is True
    assert default.skipped_rules() == ()
    assert default.discharge_band() == 6

    relaxed = default.replace(rc383_energy_bands=False, strict_power_cap=False,
                              whole_cent_prices=False, zero_mw_priced_zero=False,
                              non_negative_reserve_prices=False)
    assert relaxed.discharge_band() == 1
    assert relaxed.discharge_band(charge_bands=1) == 2
    assert set(relaxed.skipped_rules()) == {
        "charging outside bands 1-5",
        "discharging outside bands 6-10",
        "charging + discharging + reserves over 100 MW",
        "price not in whole cents",
        "0 MW band not priced at $0.00",
        "negative price in a reserve product",
    }


@pytest.mark.parametrize("bad_kwargs", [
    {"planning_split": "bogus"},
    {"evaluation_split": "bogus"},
    {"stack_delay_mode": "bogus"},
    {"reserve_decimals": -1},
])
def test_rules_rejects_invalid_settings(bad_kwargs):
    with pytest.raises(ValueError):
        Rules(**bad_kwargs)


def test_default_price_limits_cannot_be_changed_in_place():
    # Copies made with replace() share the table, so changing it in place would change them all
    with pytest.raises(TypeError):
        rule_config.DEFAULT.replace(reserve_headroom=False).price_limits["Energy"] = 3000.0


@pytest.mark.parametrize("set_as_default", [False, True])
def test_rules_reach_planning_validation_and_backtest(monkeypatch, set_as_default):
    # Regression test: settings must reach every function that uses them, whether they're passed in as
    # `rules` or set as DEFAULT at runtime (module-level constants used to be bound at import time).
    custom = Rules(
        reserve_headroom=False,
        price_limits={**rule_config.DEFAULT.price_limits, "Energy": 3000.0},
        reserve_decimals=2,
        rc383_energy_bands=False,
    )
    rules = custom
    if set_as_default:
        monkeypatch.setattr(rule_config, "DEFAULT", custom)
        rules = None

    assert always_charge_price(rules) == 3000.0
    schedule = pd.DataFrame({"energy_mw": [-10.0, 20.0], "regulation_mw": [90.0, 79.95]})
    bids = schedule_bids(periods(2), schedule, rules=rules)
    assert bids.loc[bids["mw"] < 0, "price"].tolist() == [3000.0]
    assert bids.loc[(bids["product"] == "Energy") & (bids["mw"] > 0), "band"].tolist() == [1]
    assert bids.loc[bids["product"] == "Regulation", "mw"].tolist() == [90.0, 79.95]
    assert validate_bids(bids, rules=rules) == []

    prices = prices_table(energy=[100.0, 300.0], regulation=20.0)
    res = evaluate(bids, prices, split="all_on_discharge", rules=rules)  # checks the bids again
    assert res["regulation_mw"].tolist() == pytest.approx([90.0, 79.95])  # not cut (headroom=False)
