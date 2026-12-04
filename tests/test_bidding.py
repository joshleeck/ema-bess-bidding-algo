from functools import partial

import pandas as pd
import pytest
from helpers import periods, prices_table

from src.bidding import average_day_plan, average_day_prices, tightness_mw
from src.bids import PRODUCTS, validate_bids
from src.reference_strategies import all_in, threshold_arbitrage

# One past day with two periods: $100 at 00:00, then $500 at 00:30, which was short of capacity
HISTORY = prices_table(energy=[100.0, 500.0]).assign(raw_capacity_margin_mw=[500.0, -50.0])
PAID_RESERVES = HISTORY.assign(contingency_price=12.0, regulation_price=16.0)  # the same, with reserve prices
WINDOW = periods(50)[48:]  # the same two times the next day


def forecasts_table(times, tightness):
    """Forecasts for `times` with the given tightness (MW): all load, no solar or outages."""
    return pd.DataFrame({"period_sgt": times, "forecast_load_mw": tightness, "forecast_solar_mw": 0.0,
                         "known_outage_mw_at_issue": 0.0})


def plan(history, window_tightness=None, window=WINDOW):
    """Our bids for `window`. The past periods' forecast tightness is 7,000, then 8,000 MW, so with the
    00:30 shortage in HISTORY, a period is tight from 8,000 MW."""
    forecasts = None
    if window_tightness is not None:
        forecasts = forecasts_table(history["period_sgt"].tolist() + list(window),
                                    [7000.0, 8000.0] + window_tightness)
    return average_day_plan(history, window, forecasts)


def planned_mw(bids, window=WINDOW):
    """The MW bid for each product (columns) in each period of `window` (rows)."""
    return (bids.pivot_table(index="period_sgt", columns="product", values="mw", aggfunc="sum")
            .reindex(index=window, columns=list(PRODUCTS)).fillna(0.0).round(2))


def test_average_day_prices_take_the_median_at_each_time_of_day():
    # three days; the $5,000 jump at 00:00 would make that time's mean $1,800
    days = [[100.0, 10.0], [5000.0, 30.0], [300.0, 20.0]]
    history = pd.concat([prices_table(energy=day) for day in days])
    assert average_day_prices(history, WINDOW)["energy_price"].tolist() == [300.0, 20.0]


def test_tightness_is_net_demand_plus_known_outages():
    forecasts = forecasts_table(periods(1), 7000.0).assign(forecast_solar_mw=300.0,
                                                           known_outage_mw_at_issue=500.0)
    assert tightness_mw(forecasts).tolist() == [7200.0]


@pytest.mark.parametrize("window_tightness, expected", [
    # Selling 100 MW for 0.5 h takes 50 / 0.922 = 54.23 MWh. The battery has 45 usable, so it first buys
    # 9.23 MWh, which takes 9.23 / (0.922 x 0.5 h) = 20.03 MW.
    (None, [-20.03, 100.0]),  # no forecasts, so no tight rule
    ([7999.0, 8000.0], [-20.03, 100.0]),  # only 00:30 is tight, and the rule doesn't stop selling
    ([8000.0, 7000.0], [0.0, 82.98]),  # 00:00 is tight, so it can't buy; it sells 45 x 0.922 / 0.5 = 82.98 MW
])
def test_tight_rule_cancels_charging_and_sells_only_what_is_left(window_tightness, expected):
    assert planned_mw(plan(HISTORY, window_tightness))["Energy"].tolist() == expected


def test_a_later_forecast_never_changes_an_earlier_bid():
    # two days to bid for; the only difference is the second day's 00:00 forecast (calm, then tight)
    two_days = WINDOW.append(periods(98)[96:])
    calm = planned_mw(plan(PAID_RESERVES, [7000.0, 7000.0, 7000.0, 7000.0], two_days), two_days)
    tight = planned_mw(plan(PAID_RESERVES, [7000.0, 7000.0, 9000.0, 7000.0], two_days), two_days)
    assert tight[:2].equals(calm[:2])  # every product, not just energy
    assert not tight[2:].equals(calm[2:])


def test_reserves_are_planned_again_after_the_tight_rule_cancels_charging():
    # At $1,000, contingency is worth more than energy, so it's worth charging at 00:00, so that SOC can back
    # more of it at 00:30. If 00:00 is tight, the battery can't charge and stays at 50 MWh. That backs only
    # 45 x 0.922 / 0.5 h = 82.98 MW (offered as 82.9), so it must offer less contingency than it planned.
    history = HISTORY.assign(energy_price=100.0, contingency_price=1000.0)
    calm = planned_mw(plan(history, [7000.0, 7000.0]))
    tight = planned_mw(plan(history, [8000.0, 7000.0]))
    assert calm["Energy"].iloc[0] < 0
    assert calm["Contingency Reserve"].iloc[1] > 82.98
    assert tight["Energy"].tolist() == [0.0, 0.0]
    assert tight["Contingency Reserve"].tolist() == [82.9, 82.9]


def test_forecasts_must_cover_past_shortages():
    # With November's forecasts alone, there is nothing to set the tight level from. That must stop the
    # run, not turn the tight rule off without us noticing.
    with pytest.raises(KeyError):
        average_day_plan(HISTORY, WINDOW, forecasts_table(WINDOW, 9999.0))


def test_no_period_is_tight_without_a_past_shortage():
    no_shortage = HISTORY.assign(raw_capacity_margin_mw=500.0)
    assert planned_mw(plan(no_shortage, [9999.0, 9999.0]))["Energy"].tolist() == [-20.03, 100.0]


def test_average_day_plan_rejects_out_of_order_periods():
    with pytest.raises(ValueError, match="strictly increasing"):
        average_day_plan(HISTORY, WINDOW[::-1])


@pytest.mark.parametrize("strategy, bands", [
    (partial(all_in, product="Energy"), [1]),
    (threshold_arbitrage, [1, 2]),  # charging in band 1, discharging in band 2
    (average_day_plan, [1]),  # charging or discharging, never both, so always band 1
])
def test_strategies_fill_energy_bands_from_band_1(strategy, bands):
    # FAQ 16: bands are filled from band 1, with prices rising and charging priced below discharging
    bids = strategy(HISTORY, WINDOW)
    assert sorted(bids.loc[bids["product"] == "Energy", "band"].unique()) == bands
    assert validate_bids(bids) == []
