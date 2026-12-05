import pandas as pd
from helpers import periods

from src.data_loading import available_prices, available_stacks, load_forecasts


def write_forecasts(path, date, load_mw):
    """Write a forecast file for the 12:00 period on `date`. `load_mw` is {issue time: forecast load}."""
    pd.DataFrame({
        "period_sgt": f"{date}T12:00:00+08:00",
        "issue_time_sgt": [f"{date}T{time}:00+08:00" for time in load_mw],
        "forecast_load_mw": load_mw.values(),
        "forecast_solar_mw": 0.0,
        "known_outage_mw_at_issue": 0.0,
        "synthetic_actual_load_mw": 7400.0,  # the actual outcome: a strategy must never see it
    }).to_csv(path, index=False)
    return path


def test_load_forecasts_keeps_the_latest_one_issued_by_gate_closure(tmp_path):
    # Gate closure for the 12:00 period is 10:55. The 10:55 forecast just makes it; 10:56 is too late.
    load_mw = {"09:00": 7000.0, "10:55": 7100.0, "10:56": 7200.0, "11:30": 7300.0}
    forecasts = load_forecasts([write_forecasts(tmp_path / "forecasts.csv", "2026-11-01", load_mw)])
    assert forecasts["forecast_load_mw"].tolist() == [7100.0]
    assert "synthetic_actual_load_mw" not in forecasts


def test_load_forecasts_without_a_cutoff_keeps_the_latest_one(tmp_path):
    # For scoring only (src/projection.py): the 11:30 forecast, issued after gate closure
    load_mw = {"09:00": 7000.0, "10:55": 7100.0, "11:30": 7300.0}
    path = write_forecasts(tmp_path / "forecasts.csv", "2026-11-01", load_mw)
    assert load_forecasts([path], cutoff=pd.Timedelta(0))["forecast_load_mw"].tolist() == [7300.0]


def test_load_forecasts_combines_files_in_time_order(tmp_path):
    november = write_forecasts(tmp_path / "november.csv", "2026-11-01", {"10:00": 7100.0})
    october = write_forecasts(tmp_path / "october.csv", "2026-10-31", {"10:00": 7000.0})
    assert load_forecasts([november, october])["forecast_load_mw"].tolist() == [7000.0, 7100.0]


def test_available_stacks_are_those_published_by_gate_closure():
    # EMA's email: a stack is published exactly 28 days after its period starts. Bids for 30 Nov 12:00 are
    # final at 10:55 (gate closure), so they can use the stacks for periods up to 2 Nov 10:30.
    stacks = pd.DataFrame({
        "period_sgt": pd.DatetimeIndex(["2026-10-31 12:00+08:00", "2026-11-02 10:30+08:00",
                                        "2026-11-02 11:00+08:00", "2026-11-03 00:00+08:00"]),
        "mw": [10.0, 20.0, 30.0, 40.0],
    })
    assert available_stacks(stacks, "2026-11-30 12:00")["mw"].tolist() == [10.0, 20.0]


def test_available_prices_are_those_published_by_gate_closure():
    # A period's prices are out when it ends. Bids for 02:00 are final at 00:55 (gate closure), so they can use
    # the 00:00 price (out at 00:30), but not 00:30's (out at 01:00).
    prices = pd.DataFrame({"period_sgt": periods(4), "energy_price": [10.0, 20.0, 30.0, 40.0]})
    assert available_prices(prices, "2026-11-01 02:00")["energy_price"].tolist() == [10.0]
