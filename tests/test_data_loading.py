import pandas as pd

from src.data_loading import load_forecasts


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


def test_load_forecasts_combines_files_in_time_order(tmp_path):
    november = write_forecasts(tmp_path / "november.csv", "2026-11-01", {"10:00": 7100.0})
    october = write_forecasts(tmp_path / "october.csv", "2026-10-31", {"10:00": 7000.0})
    assert load_forecasts([november, october])["forecast_load_mw"].tolist() == [7000.0, 7100.0]
