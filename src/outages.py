"""Extract, fit and project generator outages from historical offer stacks and pre-dispatch forecasts.

EMA's synthetic outage generator has two parts (notebook 09):
1. Scheduled full outages (`forced` and `planned`), which follow exact periodic rules from 1 Jul 2026 onwards:
   fixed intervals, fixed durations, and deterministic modular steps over the 26 CCGT plants.
2. Short partial `derated` spells (~3 % of outage MWh), which start at irregular times and leave a plant with
   part of its capacity for a few hours.

Low-level helpers (`plant_periods`, `plant_capacities`, `outage_spells`, `outage_events`) turn offer stacks into
auditable tables. `fit_periodic_rule` and `fit_outage_schedule` recover the periodic rules from a training
window with no hardcoded dates or plant IDs. High-level projections (`scheduled_events`,
`scheduled_available_mw`, `scheduled_outage_mw`, `project_outage_mw`) project outages arbitrarily far ahead from
the fitted schedule, and optionally add ongoing deratings observed by gate closure.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src import timing
from src.data_loading import available_stacks

TOLERANCE = 0.01  # MW. EMA's MW have 3 decimals.
# EMA's simulation starts on 1 Jul: the 3-30 Jun offer stacks are a copy of 1-28 Jul (notebook 09, section 1).
SIMULATION_START = pd.Timestamp("2026-07-01", tz=timing.TZ)


@dataclass(frozen=True)
class PeriodicOutageRule:
    """A deterministic outage rule that takes out a rotating group of plants at a fixed interval."""

    kind: str
    first_start: pd.Timestamp
    every: pd.Timedelta
    duration: pd.Timedelta
    plants: tuple[str, ...]
    start_offsets: tuple[int, ...]
    step: int

    def facilities_at(self, index: int) -> tuple[str, ...]:
        """The facilities taken out by occurrence `index` (0 at `first_start`), in `plants` order."""
        n = len(self.plants)
        return tuple(self.plants[(offset + index * self.step) % n] for offset in self.start_offsets)


def plant_periods(stacks):
    """Reduce `stacks` (load_stacks) to one row per period and plant, in time and plant order."""
    columns = ["period_sgt", "facility_id", "available_mw"]
    if "outage_status" in stacks.columns:
        columns.append("outage_status")
    return (stacks[columns]
            .drop_duplicates(["period_sgt", "facility_id"])
            .sort_values(["period_sgt", "facility_id"])
            .reset_index(drop=True))


def plant_capacities(stacks):
    """Each plant's capacity (MW): the most it was ever available in `stacks` (load_stacks, or plant_periods of
    it), as a Series indexed by facility_id."""
    return stacks.groupby("facility_id")["available_mw"].max()


def outage_spells(stacks, capacities=None):
    """Contiguous outage spells per plant in `stacks` (load_stacks): one row per plant and spell.

    Uses `outage_status != "none"` when `stacks` has `outage_status`, or `available_mw < capacity` otherwise.
    `end` is exclusive (one period after the spell's last period), so `hours` is `(end - start)` in hours.
    """
    plants = plant_periods(stacks).sort_values(["facility_id", "period_sgt"]).reset_index(drop=True)
    timing.check_consecutive(plants["period_sgt"].drop_duplicates().sort_values())
    capacities = plant_capacities(plants) if capacities is None else capacities
    full_mw = plants["facility_id"].map(capacities)
    if "outage_status" not in plants.columns:
        plants["outage_status"] = np.where(full_mw - plants["available_mw"] > TOLERANCE, "out", "none")

    changed = (plants.groupby("facility_id")[["outage_status", "available_mw"]].shift()
               .ne(plants[["outage_status", "available_mw"]]).any(axis=1))
    plants = plants.assign(spell=changed.cumsum(), capacity_mw=full_mw)
    out = plants[plants["outage_status"] != "none"]
    if out.empty:
        return pd.DataFrame(columns=["kind", "facility_id", "start", "end", "hours", "capacity_mw",
                                     "available_mw", "lost_mw", "kept_share"])

    spells = out.groupby("spell", as_index=False).agg(
        kind=("outage_status", "first"),
        facility_id=("facility_id", "first"),
        start=("period_sgt", "min"),
        last_period=("period_sgt", "max"),
        periods=("period_sgt", "size"),
        capacity_mw=("capacity_mw", "first"),
        available_mw=("available_mw", "first"),
    )
    spells["end"] = spells["last_period"] + timing.PERIOD_LENGTH
    spells["hours"] = spells["periods"] * (timing.PERIOD_LENGTH / pd.Timedelta(hours=1))
    spells["lost_mw"] = spells["capacity_mw"] - spells["available_mw"]
    spells["kept_share"] = spells["available_mw"] / spells["capacity_mw"]
    columns = ["kind", "facility_id", "start", "end", "hours", "capacity_mw", "available_mw",
               "lost_mw", "kept_share"]
    return spells[columns].sort_values(["start", "kind", "facility_id"]).reset_index(drop=True)


def outage_events(spells):
    """Group simultaneous plant spells from `outage_spells` into system-level outage events."""
    if spells.empty:
        return pd.DataFrame(columns=["kind", "start", "end", "hours", "n_plants", "facilities", "lost_mw"])
    events = (spells.sort_values(["start", "kind", "facility_id"])
              .groupby(["kind", "start", "end"], as_index=False)
              .agg(hours=("hours", "first"),
                   n_plants=("facility_id", "size"),
                   facilities=("facility_id", tuple),
                   lost_mw=("lost_mw", "sum")))
    columns = ["kind", "start", "end", "hours", "n_plants", "facilities", "lost_mw"]
    return events[columns].sort_values(["start", "kind"]).reset_index(drop=True)


def fit_periodic_rule(events, kind, plants):
    """Fit an exact `PeriodicOutageRule` for `kind` from `events` (`outage_events`), over `plants`."""
    plants = tuple(plants)
    index_of = {plant: i for i, plant in enumerate(plants)}
    rows = events[events["kind"] == kind].sort_values("start").reset_index(drop=True)
    if len(rows) < 2:
        raise ValueError(f"need at least 2 {kind!r} events to fit a periodic rule, got {len(rows)}")

    intervals = rows["start"].diff().iloc[1:]
    if intervals.nunique() != 1:
        raise ValueError(f"{kind!r} events do not occur at a constant interval: {intervals.tolist()}")
    durations = rows["end"] - rows["start"]
    if durations.nunique() != 1:
        raise ValueError(f"{kind!r} events do not have a constant duration: {durations.tolist()}")
    if rows["n_plants"].nunique() != 1:
        raise ValueError(f"{kind!r} events do not take out a constant number of plants")
    if not all(plant in index_of for group in rows["facilities"] for plant in group):
        raise ValueError(f"some {kind!r} facilities are not in `plants`")

    first_offsets = tuple(index_of[plant] for plant in rows.loc[0, "facilities"])
    matches = [step for step in range(len(plants))
               if all(set(PeriodicOutageRule(kind, rows.loc[0, "start"], intervals.iloc[0], durations.iloc[0],
                                             plants, first_offsets, step).facilities_at(i)) == set(facilities)
                      for i, facilities in enumerate(rows["facilities"]))]
    if len(matches) != 1:
        raise ValueError(f"expected a unique modular step for {kind!r} over {len(plants)} plants, got {matches}")
    return PeriodicOutageRule(kind=kind, first_start=rows.loc[0, "start"], every=intervals.iloc[0],
                              duration=durations.iloc[0], plants=plants, start_offsets=first_offsets,
                              step=matches[0])


def fit_outage_schedule(stacks, kinds=("forced", "planned"), plant_prefix="SYN_CCGT_"):
    """Fit periodic outage rules for `kinds` from a contiguous training `stacks` window.

    An outage still under way in the window's last period may go on after it, so it is left out.
    """
    capacities = plant_capacities(stacks)
    pool = [plant for plant in capacities.index if plant.startswith(plant_prefix)]
    events = outage_events(outage_spells(stacks, capacities))
    events = events[events["end"] <= stacks["period_sgt"].max()]
    return tuple(fit_periodic_rule(events, kind, pool) for kind in kinds)


def published_schedule(stacks, trading_time):
    """The plants' capacities and outage schedule, as known when bidding for the period starting at `trading_time`:
    fitted on the `stacks` published by its gate closure (available_stacks, FAQ 17), from SIMULATION_START.

    Returns (capacities, rules): plant_capacities and fit_outage_schedule of those stacks.
    """
    published = available_stacks(stacks, trading_time)
    published = published[published["period_sgt"] >= SIMULATION_START]
    return plant_capacities(published), fit_outage_schedule(published)


def scheduled_events(rules, start, end, capacities=None):
    """All occurrences of `rules` overlapping `[start, end)`, in `outage_events`' columns."""
    start, end = timing.to_sgt([start, end])
    rows = []
    for rule in rules:
        if end <= rule.first_start:
            continue
        first_index = max(0, int((start - rule.first_start - rule.duration) // rule.every))
        index = first_index
        while True:
            event_start = rule.first_start + index * rule.every
            if event_start >= end:
                break
            event_end = event_start + rule.duration
            if event_end > start:
                facilities = tuple(sorted(rule.facilities_at(index)))
                row = {
                    "kind": rule.kind,
                    "start": event_start,
                    "end": event_end,
                    "hours": rule.duration / pd.Timedelta(hours=1),
                    "n_plants": len(facilities),
                    "facilities": facilities,
                }
                if capacities is not None:
                    row["lost_mw"] = float(capacities.loc[list(facilities)].sum())
                rows.append(row)
            index += 1
    columns = ["kind", "start", "end", "hours", "n_plants", "facilities"]
    if capacities is not None:
        columns.append("lost_mw")
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows)[columns].sort_values(["start", "kind"]).reset_index(drop=True)


def scheduled_available_mw(periods, capacities, rules):
    """Each plant's available MW across `periods` under `rules` (one row per period, one column per plant)."""
    times = timing.to_sgt(periods)
    if times.empty:
        return pd.DataFrame(index=times.rename("period_sgt"), columns=capacities.index, dtype=float)
    available = pd.DataFrame(
        np.broadcast_to(capacities.to_numpy(dtype=float), (len(times), len(capacities))).copy(),
        index=times.rename("period_sgt"),
        columns=capacities.index.rename("facility_id"),
    )
    events = scheduled_events(rules, times.min(), times.max() + timing.PERIOD_LENGTH)
    for _, event in events.iterrows():
        active = (times >= event["start"]) & (times < event["end"])
        available.loc[active, list(event["facilities"])] = 0.0
    return available


def scheduled_outage_mw(periods, capacities, rules):
    """Total MW out in each of `periods` from `rules`, as a Series indexed by period_sgt."""
    available = scheduled_available_mw(periods, capacities, rules)
    return (capacities.sum() - available.sum(axis=1)).rename("outage_mw")


def issued_outage_mw(forecasts):
    """Total MW known to be out at each forecast `issue_time_sgt`, as a sorted Series."""
    issued = (forecasts[["issue_time_sgt", "known_outage_mw_at_issue"]]
              .sort_values("issue_time_sgt")
              .drop_duplicates("issue_time_sgt", keep="last"))
    return pd.Series(issued["known_outage_mw_at_issue"].to_numpy(dtype=float),
                     index=timing.to_sgt(issued["issue_time_sgt"]).rename("issue_time_sgt"),
                     name="outage_mw")


def known_outage_mw(forecasts, times):
    """The total MW out at each of `times`: the `known_outage_mw_at_issue` of the latest forecast in `forecasts`
    issued at or before it. A forecast's known outage is the MW out when it was issued, whichever period it is
    for. With each period's start as `times`, this is the MW out in each period (scoring only: the projection
    uses it with load_forecasts(cutoff=pd.Timedelta(0))). Returns a Series indexed by time."""
    out_mw = issued_outage_mw(forecasts).reindex(timing.to_sgt(times), method="ffill").rename_axis("period_sgt")
    if out_mw.isna().any():
        raise ValueError("no forecast issued by the start of the first period, so its MW out is unknown")
    return out_mw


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
