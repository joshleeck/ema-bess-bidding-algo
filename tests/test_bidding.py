import pandas as pd
import pytest
from helpers import periods, prices_table

from src.bidding import average_day_plan, average_day_prices, tightness_mw

# One past day with two periods: $100 at 00:00, then $500 at 00:30, which was short of capacity
HISTORY = prices_table(energy=[100.0, 500.0]).assign(raw_capacity_margin_mw=[500.0, -50.0])
WINDOW = periods(50)[48:]  # the same two times the next day


def forecasts_table(times, tightness):
    """Forecasts for `times` with the given tightness (MW): all load, no solar or outages."""
    return pd.DataFrame({"period_sgt": times, "forecast_load_mw": tightness, "forecast_solar_mw": 0.0,
                         "known_outage_mw_at_issue": 0.0})


def planned_mw(history, window_tightness=None, window=WINDOW):
    """Energy MW bid in each period of `window`. The past periods' forecast tightness is 7,000, then 8,000 MW,
    so with the 00:30 shortage in HISTORY, a period is tight from 8,000 MW."""
    forecasts = None
    if window_tightness is not None:
        forecasts = forecasts_table(history["period_sgt"].tolist() + list(window),
                                    [7000.0, 8000.0] + window_tightness)
    bids = average_day_plan(history, window, forecasts)
    energy = bids[bids["product"] == "Energy"].set_index("period_sgt")["mw"]
    return energy.reindex(window, fill_value=0.0).round(2).tolist()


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
    # Selling 100 MW for 0.5 h takes 50 / 0.85 = 58.82 MWh. The battery has 45 usable, so it first buys
    # 13.82 MWh, which is 27.65 MW for 0.5 h.
    (None, [-27.65, 100.0]),  # no forecasts, so no tight rule
    ([7999.0, 8000.0], [-27.65, 100.0]),  # only 00:30 is tight, and the rule doesn't stop selling
    ([8000.0, 7000.0], [0.0, 76.5]),  # 00:00 is tight, so it can't buy; it sells 45 x 0.85 / 0.5 = 76.5 MW
])
def test_tight_rule_cancels_charging_and_sells_only_what_is_left(window_tightness, expected):
    assert planned_mw(HISTORY, window_tightness) == expected


def test_a_later_forecast_never_changes_an_earlier_bid():
    # two days to bid for; the only difference is the second day's 00:00 forecast (calm, then tight)
    two_days = WINDOW.append(periods(98)[96:])
    calm = planned_mw(HISTORY, [7000.0, 7000.0, 7000.0, 7000.0], two_days)
    tight = planned_mw(HISTORY, [7000.0, 7000.0, 9000.0, 7000.0], two_days)
    assert tight[:2] == calm[:2]
    assert tight[2:] != calm[2:]


def test_forecasts_must_cover_past_shortages():
    # With November's forecasts alone, there is nothing to set the tight level from. That must stop the
    # run, not turn the tight rule off without us noticing.
    with pytest.raises(KeyError):
        average_day_plan(HISTORY, WINDOW, forecasts_table(WINDOW, 9999.0))


def test_no_period_is_tight_without_a_past_shortage():
    no_shortage = HISTORY.assign(raw_capacity_margin_mw=500.0)
    assert planned_mw(no_shortage, [9999.0, 9999.0]) == [-27.65, 100.0]
