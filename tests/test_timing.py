import pandas as pd
import pytest

from src import timing


def test_trading_period_converts_utc_to_sgt():
    # 2026-10-31 16:00 UTC is 2026-11-01 00:00 SGT (period 1)
    times = pd.DatetimeIndex(["2026-10-31T16:00:00Z", "2026-11-01T15:30:00Z"])
    assert timing.trading_period(times).tolist() == [1, 48]


def test_check_consecutive_rejects_nat_empty_and_gaps():
    for bad in [
        pd.Series([], dtype="datetime64[ns, Asia/Singapore]"),
        pd.Series([pd.NaT]),
        pd.Series([pd.Timestamp("2026-11-01 00:00", tz=timing.TZ), pd.NaT]),
        pd.Series(pd.date_range("2026-11-01", periods=3, freq="60min", tz=timing.TZ)),
    ]:
        with pytest.raises(ValueError):
            timing.check_consecutive(bad)


def test_check_increasing_allows_gaps_but_rejects_duplicates_or_reverse():
    ok = pd.DatetimeIndex(["2026-11-01 00:00", "2026-11-02 00:00"], tz=timing.TZ)
    timing.check_increasing(ok)
    for bad in [
        pd.Series([pd.NaT]),
        pd.DatetimeIndex(["2026-11-01 00:00", "2026-11-01 00:00"], tz=timing.TZ),
        pd.DatetimeIndex(["2026-11-01 00:30", "2026-11-01 00:00"], tz=timing.TZ),
    ]:
        with pytest.raises(ValueError):
            timing.check_increasing(bad)
