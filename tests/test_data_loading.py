import pandas as pd
from helpers import periods
import pytest

from src.data_loading import (SOLAR_PEAK_MW, available_prices, available_stacks, bid_forecasts,
                              expected_net_demand, forecast_net_demand, load_forecasts, solar_shape_mw)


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


def write_lead_forecasts(path, leads):
    period = pd.Timestamp("2026-11-01 12:00", tz="Asia/Singapore")
    load = {3.0: 800.0, 2.0: 820.0, 1.0: 840.0, 0.5: 860.0}
    solar = {3.0: 100.0, 2.0: 110.0, 1.0: 120.0, 0.5: 130.0}
    outage = {3.0: 10.0, 2.0: 20.0, 1.0: 30.0, 0.5: 40.0}
    pd.DataFrame({
        "period_sgt": [period] * len(leads),
        "issue_time_sgt": [period - pd.Timedelta(hours=lead) for lead in leads],
        "lead_hours": leads,
        "forecast_load_mw": [load[lead] for lead in leads],
        "forecast_solar_mw": [solar[lead] for lead in leads],
        "known_outage_mw_at_issue": [outage[lead] for lead in leads],
        "synthetic_actual_load_mw": 7400.0,
    }).to_csv(path, index=False)
    return path


def write_shifted_lead_forecasts(path):
    periods = pd.date_range("2026-11-01 11:00", periods=3, freq="30min", tz="Asia/Singapore")
    rows = []
    for period_number, period in enumerate(periods):
        for lead in [3.0, 2.0, 1.0, 0.5]:
            rows.append({
                "period_sgt": period,
                "issue_time_sgt": period - pd.Timedelta(hours=lead),
                "lead_hours": lead,
                "forecast_load_mw": {3.0: 800.0, 2.0: 820.0, 1.0: 840.0, 0.5: 860.0}[lead]
                                   + period_number * 100,
                "forecast_solar_mw": {3.0: 100.0, 2.0: 110.0, 1.0: 120.0, 0.5: 130.0}[lead]
                                    + period_number * 10,
                "known_outage_mw_at_issue": {3.0: 10.0, 2.0: 20.0, 1.0: 30.0, 0.5: 40.0}[lead]
                                            + period_number * 100,
            })
    pd.DataFrame(rows).to_csv(path, index=False)
    return path, periods


def test_load_forecasts_averages_requested_leads_for_each_period(tmp_path):
    path = write_lead_forecasts(tmp_path / "forecasts.csv", [3.0, 2.0, 1.0, 0.5])

    blended = load_forecasts([path], cutoff=pd.Timedelta(0), lead_hours=[3, 2, 1, 0.5])
    assert blended["forecast_load_mw"].tolist() == [830.0]
    assert blended["forecast_solar_mw"].tolist() == [115.0]
    assert blended["issue_time_sgt"].tolist() == [pd.Timestamp("2026-11-01 11:30", tz="Asia/Singapore")]
    assert blended["known_outage_mw_at_issue"].tolist() == [40.0]
    assert "synthetic_actual_load_mw" not in blended
    assert load_forecasts([path])["forecast_load_mw"].tolist() == [820.0]


def test_load_forecasts_blend_uses_latest_leads_available_by_gate_closure(tmp_path):
    path, periods = write_shifted_lead_forecasts(tmp_path / "forecasts.csv")

    blended = load_forecasts([path], lead_hours=[3, 2, 1, 0.5])
    target = blended.loc[blended["period_sgt"] == periods[2]].iloc[0]

    assert target["forecast_load_mw"] == 955.0
    assert target["forecast_solar_mw"] == 127.5
    assert target["issue_time_sgt"] == pd.Timestamp("2026-11-01 10:30", tz="Asia/Singapore")
    assert target["known_outage_mw_at_issue"] == 40.0
    assert target["issue_time_sgt"] <= target["period_sgt"] - pd.Timedelta(minutes=65)


def test_load_forecasts_requires_each_requested_lead_to_exist(tmp_path):
    path = write_lead_forecasts(tmp_path / "forecasts.csv", [3.0, 2.0, 1.0])
    with pytest.raises(ValueError, match="no forecasts found for requested lead_hours"):
        load_forecasts([path], lead_hours=[3, 2, 1, 0.5])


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


def test_bid_forecasts_average_the_1_2_and_3_hour_forecasts_out_by_gate_closure(tmp_path):
    # For 12:00 (gate closure 10:55): its own 3 h and 2 h forecasts (1,000 and 1,020 MW), and 11:30's 1 h one
    # (940 MW, issued at 10:30). 12:00's own 1 h forecast, issued at 11:00, is too late.
    path, times = write_shifted_lead_forecasts(tmp_path / "forecasts.csv")
    target = bid_forecasts([path]).set_index("period_sgt").loc[times[2]]
    assert target["forecast_load_mw"] == pytest.approx((1000.0 + 1020.0 + 940.0) / 3)
    assert target["issue_time_sgt"] == pd.Timestamp("2026-11-01 10:30", tz="Asia/Singapore")
    assert target["known_outage_mw_at_issue"] == 130.0  # that of the newest forecast, 11:30's 1 h one


def test_solar_shape_is_a_half_sine_from_06_00_to_18_00():
    times = pd.DatetimeIndex(["2026-11-01 05:30", "2026-11-01 06:00", "2026-11-01 09:00", "2026-11-01 12:00",
                              "2026-11-01 18:00", "2026-11-01 23:30"], tz="Asia/Singapore")
    shape = solar_shape_mw(times)
    # at 09:00, a quarter of the way through the 12 hours of sun: sin(45 degrees) of the peak
    assert shape.tolist() == pytest.approx([0.0, 0.0, SOLAR_PEAK_MW * 2 ** -0.5, SOLAR_PEAK_MW, 0.0, 0.0])
    assert shape.index.equals(times)


def test_expected_net_demand_uses_the_solar_shape_not_the_solar_forecast():
    times = pd.DatetimeIndex(["2026-11-01 00:00", "2026-11-01 12:00"], tz="Asia/Singapore")
    forecasts = pd.DataFrame({"period_sgt": times, "forecast_load_mw": 7000.0, "forecast_solar_mw": [40.0, 500.0]})
    assert expected_net_demand(forecasts).tolist() == [7000.0, 7000.0 - SOLAR_PEAK_MW]
    assert forecast_net_demand(forecasts).tolist() == [6960.0, 6500.0]  # EMA's own forecast, for the offers
