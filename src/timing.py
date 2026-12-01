"""Trading periods: 48 half-hour periods a day in Singapore time (SGT). Period 1 starts at 00:00."""

import pandas as pd

TZ = "Asia/Singapore"
PERIOD_LENGTH = pd.Timedelta(minutes=30)
GATE_CLOSURE = pd.Timedelta(minutes=65)  # bids are final this long before the period starts


def trading_period(times):
    """Trading period number (1-48) of each period start time."""
    times = pd.DatetimeIndex(times)
    return times.hour * 2 + times.minute // 30 + 1


def check_consecutive(times):
    """Raise an error unless `times` (a Series) holds one or more consecutive periods, in time order."""
    if times.empty or (times.diff().iloc[1:] != PERIOD_LENGTH).any():
        raise ValueError("needs one or more consecutive periods, in time order")


def period_start(dates, periods):
    """Start time (SGT) of each trading period, given its trading date and period number."""
    return pd.DatetimeIndex(dates).tz_localize(TZ) + (pd.Index(periods) - 1) * PERIOD_LENGTH
