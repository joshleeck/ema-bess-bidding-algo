import pandas as pd

from src.data_loading import load_forecasts


def test_load_forecasts_keeps_the_latest_one_issued_by_gate_closure(tmp_path):
    # Gate closure for the 12:00 period is 10:55. The 10:55 forecast just makes it; 10:56 is too late.
    issue_times = ["09:00", "10:55", "10:56", "11:30"]
    pd.DataFrame({
        "period_sgt": "2026-11-01T12:00:00+08:00",
        "issue_time_sgt": [f"2026-11-01T{time}:00+08:00" for time in issue_times],
        "forecast_load_mw": [7000.0, 7100.0, 7200.0, 7300.0],
        "forecast_solar_mw": 0.0,
        "known_outage_mw_at_issue": 0.0,
        "synthetic_actual_load_mw": 7400.0,  # the actual outcome: a strategy must never see it
    }).to_csv(tmp_path / "forecasts.csv", index=False)

    forecasts = load_forecasts(tmp_path / "forecasts.csv")
    assert forecasts["forecast_load_mw"].tolist() == [7100.0]
    assert "synthetic_actual_load_mw" not in forecasts
