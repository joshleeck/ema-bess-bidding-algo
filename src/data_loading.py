"""Read the EMA competition files.

EMA's three dataset zips go in data/raw/ as received (not committed) and are unzipped there (README,
Setup). So the paths below are EMA's own folder and file names, spaces and brackets included.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from src import timing

DATA = Path(__file__).resolve().parent.parent / "data"
TEMPLATE = DATA / "BESS_Competition_Template.xlsx"

# EMA's files. The Part 1 zip also holds the Jul-Oct prices and forecasts; only the offer stacks are
# split across the two parts.
RAW = DATA / "raw"
PART_1 = RAW / "(Part 1) Phase_1_Competition_Training_Datasets"
PART_2 = RAW / "(Part 2) Phase_1_Competition_Training_Datasets"
TEST = RAW / "Phase_1_Competition_Test_Dataset"
TRAINING_PRICES = PART_1 / "training_market_clearing_prices.csv"
TRAINING_FORECASTS = PART_1 / "training_pre_dispatch_forecasts.csv"
TRAINING_STACKS_PART_1 = PART_1 / "(Part 1) training_offer_stacks_with_delay.csv"
TRAINING_STACKS_PART_2 = PART_2 / "(Part 2)training_offer_stacks_with_delay.csv"  # no space after "(Part 2)"
TEST_FORECASTS = TEST / "november_pre_dispatch_forecasts.csv"
TEST_STACKS = TEST / "testing_delayed_offer_stacks.csv"
ALL_STACKS = (TRAINING_STACKS_PART_1, TRAINING_STACKS_PART_2, TEST_STACKS)  # all EMA's offers, 3 Jun - 2 Nov


def read_csvs(paths, times, **options):
    """Read the CSV files in `paths` into one table, with the `times` columns in SGT.

    The loaders below all use this. Any other `options` go to pd.read_csv.
    """
    table = pd.concat([pd.read_csv(path, parse_dates=times, **options) for path in paths], ignore_index=True)
    for column in times:
        table[column] = table[column].dt.tz_convert(timing.TZ)
    return table


def load_prices():
    """Training clearing prices and system data, Jul-Oct 2026: one row per trading period, in time order.

    The four price columns are renamed energy_price, primary_price, contingency_price and
    regulation_price. Energy is in $/MWh; the reserve prices are $ per MW of capacity held per hour.
    """
    prices = read_csvs([TRAINING_PRICES], times=["period_sgt"])
    prices = prices.rename(columns={
        "energy_price_sgd_mwh": "energy_price",
        "primary_price_sgd_mwh_equiv": "primary_price",
        "contingency_price_sgd_mwh_equiv": "contingency_price",
        "regulation_price_sgd_mwh_equiv": "regulation_price",
    })
    return prices.sort_values("period_sgt").reset_index(drop=True)


def available_prices(prices, trading_time):
    """Return only the rows of `prices` (load_prices) published by gate closure for the period starting at
    `trading_time` (FAQ 17).

    EMA doesn't say when a period's prices are published. We take it to be when the period ends. So bids for
    1 Nov 00:00, final at 31 Oct 22:55, see prices up to the 31 Oct 22:00 period, which ends at 22:30.
    """
    published = timing.to_sgt(prices["period_sgt"]) + timing.PERIOD_LENGTH
    keep = published <= timing.to_sgt([trading_time])[0] - timing.GATE_CLOSURE
    return prices.loc[keep].reset_index(drop=True)


def load_forecasts(paths=(TRAINING_FORECASTS, TEST_FORECASTS), cutoff=timing.GATE_CLOSURE, lead_hours=None):
    """Load the latest forecast issued by `cutoff`, or blend available forecasts at selected lead times.

    Reads and combines the files in `paths`. The default is all the forecasts, Jul-Nov 2026. November's
    bids need the Jul-Oct ones too, because past shortages set the tight level (tight_level).
    Returns one row per period, in time order: period_sgt, issue_time_sgt, forecast_load_mw,
    forecast_solar_mw and known_outage_mw_at_issue (capacity known to be out when it was issued).
    The training file's actual load and solar are never read, because we don't know them when bidding.

    `cutoff` is how long before its period a forecast must be issued; the default is gate closure, so bids may
    use the result (ours use bid_forecasts).
    With `lead_hours=None`, cutoff=pd.Timedelta(0) gives each period's latest forecast, issued 30 minutes before
    it. That is only for scoring: the market projection (src/projection.py) uses it in place of the actual outcome.

    When `lead_hours` is provided, averages the load and solar forecasts at those lead times, using the latest
    forecast for each lead that is available by `cutoff`. The forecast period must be no later than the period
    being loaded, so shorter-lead forecasts can come from previous periods. With the default cutoff, this makes
    the blend safe for bidding; with `cutoff=pd.Timedelta(0)`, it blends same-period forecasts for offline
    scoring. Periods with no available forecast for a requested lead use the remaining available leads. The issue
    time and known outage are taken from the latest of the forecasts used.
    """
    times = ["period_sgt", "issue_time_sgt"]
    values = ["forecast_load_mw", "forecast_solar_mw", "known_outage_mw_at_issue"]
    if lead_hours is None:
        forecasts = read_csvs(paths, times, usecols=times + values)
        in_time = forecasts["issue_time_sgt"] <= forecasts["period_sgt"] - cutoff
        latest = forecasts[in_time].sort_values(times).drop_duplicates("period_sgt", keep="last")
        return latest[times + values].reset_index(drop=True)

    try:
        lead_hours = tuple(float(lead) for lead in lead_hours)
    except TypeError:
        lead_hours = (float(lead_hours),)
    if not lead_hours or len(set(lead_hours)) != len(lead_hours) or any(lead <= 0 for lead in lead_hours):
        raise ValueError("lead_hours must contain unique positive lead times")

    forecasts = read_csvs(paths, times, usecols=times + ["lead_hours"] + values)
    forecasts["lead_hours"] = pd.to_numeric(forecasts["lead_hours"], errors="raise")
    selected = forecasts[forecasts["lead_hours"].isin(lead_hours)]
    if selected.duplicated(["period_sgt", "lead_hours"]).any():
        raise ValueError("multiple forecasts found for a period and lead_hours")
    missing_leads = set(lead_hours) - set(selected["lead_hours"])
    if missing_leads:
        raise ValueError(f"no forecasts found for requested lead_hours: {sorted(missing_leads)}")

    periods = pd.DataFrame({"period_sgt": forecasts["period_sgt"].drop_duplicates().sort_values()})
    matches = []
    for order, lead in enumerate(lead_hours):
        candidates = selected[selected["lead_hours"] == lead].copy()
        eligible_by_issue = candidates["issue_time_sgt"] + cutoff
        candidates["available_at"] = candidates["period_sgt"].where(
            candidates["period_sgt"] >= eligible_by_issue, eligible_by_issue)
        candidates["lead_order"] = order
        candidates = candidates.rename(columns={"period_sgt": "forecast_period_sgt"})
        candidates = candidates.sort_values(["available_at", "forecast_period_sgt", "issue_time_sgt"])
        matches.append(pd.merge_asof(periods, candidates, left_on="period_sgt", right_on="available_at",
                                     direction="backward"))

    selected_for_periods = pd.concat(matches, ignore_index=True)
    averages = selected_for_periods.groupby("period_sgt")[values[:2]].mean()
    latest = (selected_for_periods.dropna(subset=["issue_time_sgt"])
              .sort_values(["period_sgt", "issue_time_sgt", "lead_order"])
              .drop_duplicates("period_sgt", keep="last")
              .set_index("period_sgt")[times[1:] + values[2:]])
    combined = averages.join(latest).reset_index()
    return combined[times + values].sort_values("period_sgt").reset_index(drop=True)


# The forecasts our bids use (bid_forecasts): for each period, its own forecasts made 2 and 3 hours ahead, both out
# by its gate closure, averaged (notebook 10).
BID_LEADS = (2.0, 3.0)


def bid_forecasts(paths=(TRAINING_FORECASTS, TEST_FORECASTS)):
    """The forecasts our bids use: load_forecasts() averaged over BID_LEADS, all out by gate closure.

    Their errors partly cancel, and the MW out comes from the newer, the 2 h one. The newest forecast out by gate
    closure, the previous period's 1 h one, is left out: where a 550 MW event starts or ends, it is on the other
    side of the load's step, and misses by about 200 MW (notebook 10, section 3).
    """
    return load_forecasts(paths, lead_hours=BID_LEADS)


# EMA's solar is the same half-sine every day: 0 at 06:00, SOLAR_PEAK_MW at 12:00 and 0 again at 18:00, times
# noise of about +-15 % in each period. Its solar forecasts are that sine plus noise of their own, so they add
# nothing to it (notebook 10). Fitted on Jul-Aug.
SOLAR_PEAK_MW = 698.0


def solar_shape_mw(periods):
    """The solar we expect (MW) in each of `periods`: SOLAR_PEAK_MW * sin(pi * (h - 6) / 12), where h is the
    hour the period starts, between 06:00 and 18:00, and 0 at night. Returns a Series indexed by period_sgt."""
    times = timing.to_sgt(periods).rename("period_sgt")
    hours = times.hour + times.minute / 60
    sine = np.sin(np.pi * (hours - 6) / 12)
    return pd.Series(np.where((hours > 6) & (hours < 18), SOLAR_PEAK_MW * sine, 0.0), index=times, name="solar_mw")


def forecast_net_demand(forecasts):
    """EMA's forecast of net demand, load - solar (MW), in each period of `forecasts` (load_forecasts()).

    The plants' offers follow it (project_stacks in src/projection.py). Bids use expected_net_demand.
    Returns a Series indexed by period_sgt.
    """
    forecasts = forecasts.set_index("period_sgt")
    return forecasts["forecast_load_mw"] - forecasts["forecast_solar_mw"]


def expected_net_demand(forecasts):
    """Our forecast of net demand (MW) in each period of `forecasts` (load_forecasts()): EMA's load forecast, less
    the solar we expect (solar_shape_mw) in place of EMA's solar forecast, which only adds noise to it.

    Bids and the projected market use it. Returns a Series indexed by period_sgt.
    """
    load = forecasts.set_index("period_sgt")["forecast_load_mw"]
    return load - solar_shape_mw(load.index)


def load_stacks(paths=(TRAINING_STACKS_PART_1, TRAINING_STACKS_PART_2)):
    """Competitors' offer stacks: one row per plant, product and price band, in each trading period.

    Reads and combines the files in `paths`. The default is the training stacks, 3 Jun - 3 Oct 2026.
    Columns: period_sgt, facility_id, product, band, price ($/MWh), mw, available_mw (the plant's
    capacity that period) and outage_status. Price and MW are named as in our bid table, and the
    products use the template's names, so the stacks and our bids read the same way.

    Part 1 labels 3-30 Jun 8 hours late. EMA's email says the `period` numbers are right (notebook 01,
    section 5), so those rows are moved back 8 hours to match them.
    """
    stacks = read_csvs(paths, times=["period_sgt"], index_col=0)
    shifted = timing.trading_period(stacks["period_sgt"]) != stacks["period"]
    stacks.loc[shifted, "period_sgt"] -= pd.Timedelta(hours=8)
    if (timing.trading_period(stacks["period_sgt"]) != stacks["period"]).any():
        raise ValueError("some offer stack times don't match their period number, even after the 8 h fix")

    stacks = stacks.rename(columns={"offer_price_sgd_per_mwh_equiv": "price", "offered_mw": "mw"})
    stacks["product"] = stacks["product"].replace({"Primary": "Primary Reserve",
                                                   "Contingency": "Contingency Reserve"})
    columns = ["period_sgt", "facility_id", "product", "band", "price", "mw", "available_mw", "outage_status"]
    stacks = stacks[columns].sort_values(["period_sgt", "facility_id", "product", "band"])
    return stacks.reset_index(drop=True)


def available_stacks(stacks, trading_time):
    """Return only the rows of `stacks` available when bidding for the period starting at `trading_time`.

    EMA's email: a stack is published exactly 28 days after its period starts (not at the time in EMA's
    assumed_publication_time_sgt column), and a bid may use it only if it's published by gate closure, 65 minutes
    before the period starts. So bids for 30 Nov 00:00, final at 29 Nov 22:55, see stacks up to 1 Nov 22:30.
    """
    published = timing.to_sgt(stacks["period_sgt"]) + timing.STACK_DELAY
    keep = published <= timing.to_sgt([trading_time])[0] - timing.GATE_CLOSURE
    return stacks.loc[keep].reset_index(drop=True)
