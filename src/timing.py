"""Trading periods: 48 half-hour periods a day in Singapore time (SGT). Period 1 starts at 00:00."""

import pandas as pd

TZ = "Asia/Singapore"
PERIOD_LENGTH = pd.Timedelta(minutes=30)
GATE_CLOSURE = pd.Timedelta(minutes=65)  # bids are final this long before the period starts
STACK_DELAY = pd.Timedelta(days=28)  # offer stacks become available this many calendar days later
PUBLICATION_OFFSET = pd.Timedelta(hours=8)  # extra +8 h shift in EMA's assumed_publication_time_sgt column


def to_sgt(times):
    """Convert `times` to a DatetimeIndex in SGT (localising naive timestamps as SGT)."""
    index = pd.DatetimeIndex(times)
    return index.tz_localize(TZ) if index.tz is None else index.tz_convert(TZ)


def trading_period(times):
    """Trading period number (1-48) of each period start time in SGT."""
    times = to_sgt(times)
    return times.hour * 2 + times.minute // 30 + 1


def check_consecutive(times):
    """Raise an error unless `times` holds one or more valid consecutive periods, in time order."""
    times = pd.Series(times)
    if times.empty or times.isna().any() or (times.diff().iloc[1:] != PERIOD_LENGTH).any():
        raise ValueError("needs one or more consecutive periods, in time order")


def check_increasing(times):
    """Raise an error unless `times` holds one or more valid periods, in strictly increasing order."""
    times = pd.Series(times)
    if times.empty or times.isna().any() or (times.diff().iloc[1:] <= pd.Timedelta(0)).any():
        raise ValueError("needs one or more valid periods, in strictly increasing order")


def period_start(dates, periods):
    """Start time (SGT) of each trading period, given its trading date and period number."""
    return to_sgt(dates).normalize() + (pd.Index(periods) - 1) * PERIOD_LENGTH
