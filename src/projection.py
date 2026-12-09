"""Forecast net demand, outages, and reserve requirements used to project capacity margins for Average Day Plan + Pricing for Shortages."""

import numpy as np
import pandas as pd

from src import timing
from src.bids import PRODUCTS
from src.outages import TOLERANCE, issued_outage_mw, scheduled_outage_mw

REQUIREMENTS = {"Primary Reserve": 110.0, "Contingency Reserve": 480.0, "Regulation": 105.0}
EVENT_CONTINGENCY = 550.0
FIRST_EVENT = pd.Timestamp("2026-07-09", tz=timing.TZ)
EVENT_EVERY = pd.Timedelta(days=19)
EVENT_LENGTH = pd.Timedelta(hours=36)
SOLAR_PEAK_MW = 698.0


def solar_shape_mw(periods):
    """The expected solar generation (MW) in each period, using the fitted daily half-sine profile."""
    times = timing.to_sgt(periods).rename("period_sgt")
    hours = times.hour + times.minute / 60
    sine = np.sin(np.pi * (hours - 6) / 12)
    return pd.Series(np.where((hours > 6) & (hours < 18), SOLAR_PEAK_MW * sine, 0.0), index=times, name="solar_mw")


def expected_net_demand(forecasts):
    """Forecast net demand (MW), subtracting the fitted solar profile from the forecast load.

    Returns a Series indexed by period_sgt.
    """
    load = forecasts.set_index("period_sgt")["forecast_load_mw"]
    return load - solar_shape_mw(load.index)


def project_outage_mw(periods, capacities, rules, forecasts=None, cutoff=timing.GATE_CLOSURE):
    """Project total MW out in `periods`: the deterministic `rules`, plus any unscheduled derating at cutoff.

    With `forecasts=None`, returns `scheduled_outage_mw(periods, capacities, rules)`, which needs no live
    forecasts and works arbitrarily far ahead.
    With `forecasts` (such as `load_forecasts()`), each forecast's `known_outage_mw_at_issue` is compared with
    the scheduled outage at its `issue_time_sgt` to isolate any active unscheduled derating. The latest
    derating observed at or before `period - cutoff` is added to `scheduled_outage_mw`.
    """
    times = timing.to_sgt(periods)
    scheduled = scheduled_outage_mw(times, capacities, rules)
    if forecasts is None:
        return scheduled

    issued = issued_outage_mw(forecasts)
    scheduled_at_issue = scheduled_outage_mw(issued.index, capacities, rules).to_numpy()
    unscheduled_at_issue = (issued - scheduled_at_issue).clip(lower=0.0)
    unscheduled_at_issue = unscheduled_at_issue.where(unscheduled_at_issue > TOLERANCE, 0.0)
    unscheduled = unscheduled_at_issue.reindex(times - cutoff, method="ffill")
    if unscheduled.isna().any():
        raise ValueError("no forecast issued by the cutoff of the first period")
    return (scheduled + unscheduled.to_numpy()).rename("outage_mw")


def projected_margin_mw(forecasts, periods, capacities, outage_rules):
    """The capacity margin (MW) each of `periods` is projected to have, from what is published by its gate closure:
    the plants' capacity, less forecast net demand, the MW projected to be out and the reserve requirements.
    Below 0, the market runs short.

    `forecasts` is bid_forecasts(): those out by each period's gate closure give its forecasted net demand
    (expected_net_demand), and the MW out at issue time adds any derating to the outage schedule
    (project_outage_mw). `capacities` and `outage_rules` are the plants' capacities and the outage schedule
    (published_schedule in src/outages.py). The requirements follow their clock (reserve_requirements in
    src/projection.py).
    """
    times = timing.to_sgt(periods)
    net_demand = expected_net_demand(forecasts).loc[times].to_numpy()
    out_mw = project_outage_mw(times, capacities, outage_rules, forecasts=forecasts).to_numpy()
    requirements = reserve_requirements(times).sum(axis=1).to_numpy()
    return pd.Series(capacities.sum() - net_demand - out_mw - requirements, index=times, name="margin_mw")


def reserve_requirements(periods):
    """Return the reserve requirements for each period, including the 19-day contingency event cycle."""
    times = timing.to_sgt(periods).rename("period_sgt")
    requirements = pd.DataFrame({f"{PRODUCTS[product]}_requirement_mw": mw
                                 for product, mw in REQUIREMENTS.items()}, index=times)
    event = (times - FIRST_EVENT) % EVENT_EVERY < EVENT_LENGTH
    requirements.loc[event, "contingency_requirement_mw"] = EVENT_CONTINGENCY
    return requirements