import pandas as pd

from src.data_loading import available_stacks, load_forecasts
from src.rules import Rules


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


def test_available_stacks_enforces_28_day_delay_under_both_modes():
    stacks = pd.DataFrame({
        "period_sgt": pd.DatetimeIndex([
            "2026-11-02 02:30+08:00",  # +28d 8h = 30 Nov 10:30 (before 10:55 gate closure)
            "2026-11-02 03:00+08:00",  # +28d 8h = 30 Nov 11:00 (after 10:55 gate closure)
            "2026-11-02 23:30+08:00",  # same trading date 2 Nov (allowed under trading_date mode)
            "2026-11-03 00:00+08:00",  # 3 Nov: too new for 30 Nov under both modes
        ]),
        "mw": [10.0, 20.0, 30.0, 40.0],
    })
    by_date = available_stacks(stacks, "2026-11-30 12:00", Rules(stack_delay_mode="trading_date"))
    assert by_date["mw"].tolist() == [10.0, 20.0, 30.0]

    by_pub = available_stacks(stacks, "2026-11-30 12:00", Rules(stack_delay_mode="publication_time"))
    assert by_pub["mw"].tolist() == [10.0]
