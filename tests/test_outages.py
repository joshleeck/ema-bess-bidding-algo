import pandas as pd
import pytest
from helpers import OUTAGE_RULES, PLANTS, outage_stacks, periods

from src import timing
from src.outages import (PeriodicOutageRule, fit_outage_schedule, fit_periodic_rule, known_outage_mw,
                         outage_events, outage_spells, plant_capacities, plant_periods, project_outage_mw,
                         published_schedule, scheduled_available_mw, scheduled_events, scheduled_outage_mw)


def synthetic_stacks(times, capacities, status_by_period=None, available_by_period=None):
    """Two-band synthetic offer stacks so `plant_periods` must deduplicate across bands."""
    status_by_period = status_by_period or {}
    available_by_period = available_by_period or {}
    rows = []
    for time in times:
        for plant, cap in capacities.items():
            avail = available_by_period.get((time, plant), cap)
            status = status_by_period.get((time, plant), "none")
            for product, band in [("Energy", 1), ("Regulation", 1)]:
                rows.append({
                    "period_sgt": time,
                    "facility_id": plant,
                    "product": product,
                    "band": band,
                    "price": 80.0,
                    "mw": 0.25 * avail,
                    "available_mw": avail,
                    "outage_status": status,
                })
    return pd.DataFrame(rows)


def test_plant_periods_and_capacities_collapse_repeated_bands():
    times = periods(3)
    capacities = {"SYN_CCGT_001": 100.0, "SYN_CCGT_002": 150.0}
    stacks = synthetic_stacks(
        times,
        capacities,
        status_by_period={(times[1], "SYN_CCGT_002"): "forced"},
        available_by_period={(times[1], "SYN_CCGT_002"): 0.0},
    )
    reduced = plant_periods(stacks)
    assert len(reduced) == 6
    assert list(reduced.columns) == ["period_sgt", "facility_id", "available_mw", "outage_status"]
    pd.testing.assert_series_equal(plant_capacities(stacks),
                                   pd.Series(capacities, name="available_mw").rename_axis("facility_id"))


def test_outage_spells_and_events_group_simultaneous_plants_and_deratings():
    times = periods(6)
    capacities = {"SYN_CCGT_001": 100.0, "SYN_CCGT_002": 150.0, "SYN_OTHER_001": 80.0}
    status, avail = {}, {}
    # Two-plant forced outage over periods 1 and 2 (1.0 hour)
    for t in times[1:3]:
        for p in ("SYN_CCGT_001", "SYN_CCGT_002"):
            status[(t, p)] = "forced"
            avail[(t, p)] = 0.0
    # Single-plant derating over periods 3, 4, 5 (1.5 hours, keeps 75 %)
    for t in times[3:6]:
        status[(t, "SYN_OTHER_001")] = "derated"
        avail[(t, "SYN_OTHER_001")] = 60.0

    stacks = synthetic_stacks(times, capacities, status, avail)
    spells = outage_spells(stacks)
    assert len(spells) == 3
    events = outage_events(spells)
    assert len(events) == 2

    forced, derated = events.iloc[0], events.iloc[1]
    assert forced["kind"] == "forced"
    assert forced["start"] == times[1] and forced["end"] == times[3]
    assert forced["hours"] == 1.0 and forced["n_plants"] == 2
    assert forced["facilities"] == ("SYN_CCGT_001", "SYN_CCGT_002")
    assert forced["lost_mw"] == pytest.approx(250.0)

    assert derated["kind"] == "derated"
    assert derated["start"] == times[3] and derated["end"] == times[5] + timing.PERIOD_LENGTH
    assert derated["hours"] == 1.5 and derated["n_plants"] == 1
    assert derated["facilities"] == ("SYN_OTHER_001",)
    assert derated["lost_mw"] == pytest.approx(20.0)


def test_fit_periodic_rule_recovers_modular_step_across_wraparound():
    # 5 CCGT plants (indices 0..4). Start at offsets (2, 4) with step +2 mod 5:
    # index 0 -> (2, 4) -> sorted (C3, C5)
    # index 1 -> (4, 1) -> sorted (C2, C5)  [alphabetical order flips on wraparound]
    # index 2 -> (1, 3) -> sorted (C2, C4)
    plants = tuple(f"SYN_CCGT_{i:03d}" for i in range(1, 6))
    capacities = {p: 100.0 + 10.0 * i for i, p in enumerate(plants)}
    times = pd.date_range("2026-07-01", periods=30, freq=timing.PERIOD_LENGTH, tz=timing.TZ)
    true_rule = PeriodicOutageRule(
        kind="forced",
        first_start=times[2],
        every=pd.Timedelta(hours=4),
        duration=pd.Timedelta(hours=1),
        plants=plants,
        start_offsets=(2, 4),
        step=2,
    )

    avail = scheduled_available_mw(times, pd.Series(capacities), [true_rule])
    status, avail_map = {}, {}
    for t in times:
        for p in plants:
            if avail.loc[t, p] == 0.0:
                status[(t, p)] = "forced"
                avail_map[(t, p)] = 0.0
    train_stacks = synthetic_stacks(times[:20], capacities, status, avail_map)

    (fitted,) = fit_outage_schedule(train_stacks, kinds=("forced",))
    assert fitted.first_start == true_rule.first_start
    assert fitted.every == true_rule.every
    assert fitted.duration == true_rule.duration
    assert fitted.step == 2
    assert set(fitted.facilities_at(3)) == set(true_rule.facilities_at(3))

    # Predict on held-out periods times[20:] and verify exact match
    holdout_pred = scheduled_available_mw(times[20:], pd.Series(capacities), [fitted])
    pd.testing.assert_frame_equal(holdout_pred, avail.loc[times[20:]])


def test_fit_leaves_out_an_outage_still_under_way_at_the_end():
    # Forced outages at 01:00, 05:00, 09:00 and 13:00, each for 1 hour. The stacks end at 13:00, so the last one
    # looks 30 minutes long, but it may go on: it is left out, and the rest give the rule.
    rule = PeriodicOutageRule("forced", periods(3)[2], pd.Timedelta(hours=4), pd.Timedelta(hours=1), tuple(PLANTS),
                              (0,), 1)
    stacks = outage_stacks(periods(27), PLANTS, [rule])
    assert fit_outage_schedule(stacks, kinds=("forced",)) == (rule,)


def test_published_schedule_fits_the_stacks_published_by_gate_closure_from_1_jul():
    # Bids for 30 Jul 01:00 are final at 29 Jul 23:55, and see the stacks up to 1 Jul 23:30 (28 days later)
    july = outage_stacks(pd.date_range("2026-07-01", periods=48, freq="30min", tz=timing.TZ), PLANTS, OUTAGE_RULES)
    # Either of these would break the fit: a 30 Jun period with all three plants out (June is a copy of July in
    # EMA's data), and a forced outage on 2 Jul at 00:00, off the 6-hour clock (published on 30 Jul at 00:00).
    june = outage_stacks([pd.Timestamp("2026-06-30 23:30", tz=timing.TZ)], PLANTS, []).assign(
        mw=0.0, available_mw=0.0, outage_status="planned")
    later = outage_stacks(pd.date_range("2026-07-02", periods=2, freq="30min", tz=timing.TZ), PLANTS, [])
    later.loc[(later["facility_id"] == "SYN_CCGT_001") & (later.index == 0), ["available_mw", "outage_status"]] = [
        0.0, "forced"]
    capacities, rules = published_schedule(pd.concat([june, july, later], ignore_index=True), "2026-07-30 01:00")
    assert rules == OUTAGE_RULES
    assert capacities.to_dict() == PLANTS


def test_fit_periodic_rule_rejects_irregular_intervals():
    events = pd.DataFrame([
        {"kind": "forced", "start": pd.Timestamp("2026-07-01 00:00", tz=timing.TZ),
         "end": pd.Timestamp("2026-07-01 01:00", tz=timing.TZ), "hours": 1.0, "n_plants": 1,
         "facilities": ("SYN_CCGT_001",), "lost_mw": 100.0},
        {"kind": "forced", "start": pd.Timestamp("2026-07-02 00:00", tz=timing.TZ),
         "end": pd.Timestamp("2026-07-02 01:00", tz=timing.TZ), "hours": 1.0, "n_plants": 1,
         "facilities": ("SYN_CCGT_002",), "lost_mw": 100.0},
        {"kind": "forced", "start": pd.Timestamp("2026-07-05 00:00", tz=timing.TZ),
         "end": pd.Timestamp("2026-07-05 01:00", tz=timing.TZ), "hours": 1.0, "n_plants": 1,
         "facilities": ("SYN_CCGT_003",), "lost_mw": 100.0},
    ])
    with pytest.raises(ValueError, match="constant interval"):
        fit_periodic_rule(events, "forced", ("SYN_CCGT_001", "SYN_CCGT_002", "SYN_CCGT_003"))


def test_project_outage_mw_combines_schedule_with_cutoff_derating_without_lookahead():
    # Hourly periods are 30 min each, starting at 12:00. Gate closure is 65 min before each period.
    # A scheduled forced outage (200 MW) starts at 14:00 (times[4]).
    # An unscheduled derating (40 MW) is already active at 10:30..12:30, then ends at 13:00.
    base = pd.Timestamp("2026-11-01 12:00", tz=timing.TZ)
    times = pd.date_range(base, periods=6, freq=timing.PERIOD_LENGTH)  # 12:00 .. 14:30
    capacities = pd.Series({"SYN_CCGT_001": 200.0, "SYN_OTHER_001": 100.0})
    rule = PeriodicOutageRule(
        kind="forced",
        first_start=times[4],  # 14:00
        every=pd.Timedelta(days=11),
        duration=pd.Timedelta(hours=1),
        plants=("SYN_CCGT_001",),
        start_offsets=(0,),
        step=0,
    )

    issue_times = pd.date_range(base - pd.Timedelta(hours=2), periods=10, freq=timing.PERIOD_LENGTH)  # 10:00..14:30
    # Known outages at issue: 40 MW derating from 10:30 to 12:30; 0 MW at 13:00..13:30; 200 MW forced at 14:00+
    known = [0.0, 40.0, 40.0, 40.0, 40.0, 40.0, 0.0, 0.0, 200.0, 200.0]
    forecasts = pd.DataFrame({"issue_time_sgt": issue_times, "known_outage_mw_at_issue": known})

    # Schedule-only knows the 14:00 forced outage, and 0 before
    sched = scheduled_outage_mw(times, capacities, [rule])
    assert sched.tolist() == [0.0, 0.0, 0.0, 0.0, 200.0, 200.0]

    # With cutoff=65 min:
    # - 12:00 (cutoff 10:55 -> latest issue 10:30, known=40, sched=0) -> 40 MW
    # - 14:00 (cutoff 12:55 -> latest issue 12:30, known=40, sched=0) -> 200 + 40 = 240 MW
    # - 14:30 (cutoff 13:25 -> latest issue 13:00, known=0,  sched=0) -> 200 + 0  = 200 MW
    projected = project_outage_mw(times, capacities, [rule], forecasts=forecasts)
    assert projected.tolist() == pytest.approx([40.0, 40.0, 40.0, 40.0, 240.0, 200.0])

    # No-lookahead check: corrupting forecasts issued after 12:00's gate closure (10:55) must not change 12:00
    tampered = forecasts.copy()
    tampered.loc[tampered["issue_time_sgt"] > base - timing.GATE_CLOSURE, "known_outage_mw_at_issue"] = 999.0
    assert project_outage_mw(times[:1], capacities, [rule], forecasts=tampered).iloc[0] == pytest.approx(40.0)


def test_known_outage_mw_is_that_of_the_latest_forecast_issued_by_each_time():
    # Each period's forecast is issued 30 minutes before it, with the MW out at that time
    times = periods(3)
    forecasts = pd.DataFrame({"issue_time_sgt": times - pd.Timedelta(minutes=30),
                              "known_outage_mw_at_issue": [0.0, 50.0, 80.0]})
    assert known_outage_mw(forecasts, times).tolist() == [50.0, 80.0, 80.0]  # the last: issued 30 min before
    with pytest.raises(ValueError, match="no forecast issued"):
        known_outage_mw(forecasts, [times[0] - pd.Timedelta(hours=1)])


def test_known_outage_mw_deduplicates_multiple_forecasts_with_same_issue_time():
    times = periods(2)
    issue = times[0] - pd.Timedelta(hours=2)
    forecasts = pd.DataFrame({
        "issue_time_sgt": [issue, issue],
        "known_outage_mw_at_issue": [120.0, 120.0],
    })
    assert known_outage_mw(forecasts, times).tolist() == [120.0, 120.0]
