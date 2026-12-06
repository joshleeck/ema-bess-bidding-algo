import numpy as np
import pandas as pd
import pytest
from helpers import periods, prices_table

from src.data_loading import SOLAR_PEAK_MW
from src.projection import (MARKUPS, markup, plant_offers, plants_available, project_market, project_stacks,
                            project_system)


def forecasts_table(times, net_demand_mw, out_mw=0.0):
    """Each period's latest forecast, issued 30 minutes before it, as from load_forecasts(cutoff=0)."""
    times = pd.DatetimeIndex(times)
    return pd.DataFrame({"period_sgt": times, "issue_time_sgt": times - pd.Timedelta(minutes=30),
                         "forecast_load_mw": np.asarray(net_demand_mw, dtype=float) + 100.0,
                         "forecast_solar_mw": 100.0, "known_outage_mw_at_issue": out_mw})


def stacks_table(times, capacity, utilisation, own_price=50.0):
    """Offers from plants with these capacities ({facility_id: MW}), all available, in every band of MARKUPS.

    Each band offers a quarter of the plant's MW, at `own_price` plus the markup at that period's utilisation.
    """
    rows = [(time, plant, product, band, own_price + markup([product], [band], [use])[0], mw / 4, mw)
            for time, use in zip(times, utilisation) for plant, mw in capacity.items()
            for product, band in MARKUPS]
    return pd.DataFrame(rows, columns=["period_sgt", "facility_id", "product", "band", "price", "mw",
                                       "available_mw"])


def test_markup_is_flat_up_to_the_kink_then_rises():
    rise = 0.70 - 0.67
    assert markup(["Energy", "Energy", "Energy", "Regulation"], [1, 5, 5, 1],
                  [0.90, 0.60, 0.70, 0.70]) == pytest.approx([0.0, 250.0, 250.0 + 1666.67 * rise, 68.75 * rise])


def test_project_system_raises_contingency_for_36_hours_every_19_days():
    times = pd.DatetimeIndex(["2026-07-08 23:30", "2026-07-09 00:00", "2026-07-10 11:30", "2026-07-10 12:00",
                              "2026-07-28 00:00", "2026-11-19 00:00", "2026-11-20 12:00"], tz="Asia/Singapore")
    system = project_system(forecasts_table(times, [7000.0] * 7))
    assert system["contingency_requirement_mw"].tolist() == [480, 550, 550, 480, 550, 550, 480]
    assert (system["primary_requirement_mw"] == 110).all() and (system["regulation_requirement_mw"] == 105).all()


def test_project_system_takes_the_load_forecast_less_the_solar_we_expect():
    # EMA's forecasts: load 7,100 MW and solar 100 MW. We expect no solar at 00:00, and the sine's peak at 12:00.
    times = pd.DatetimeIndex(["2026-11-02 00:00", "2026-11-02 12:00"], tz="Asia/Singapore")
    system = project_system(forecasts_table(times, [7000.0, 7000.0]))
    assert system["net_demand_mw"].tolist() == [7100.0, 7100.0 - SOLAR_PEAK_MW]


def test_plant_offers_takes_off_the_markup():
    # Two 100 MW plants, so utilisation is net demand / 200 MW: 0.60, then 0.85 (above the kink)
    times = periods(2)
    stacks = stacks_table(times, {"A": 100.0, "B": 100.0}, [0.60, 0.85])
    stacks.loc[(stacks["facility_id"] == "B") & (stacks["period_sgt"] == times[1]), "available_mw"] = 0.0
    stacks.loc[stacks["available_mw"] == 0.0, ["mw", "price"]] = [0.0, 999.0]  # B is out: left out
    net_demand = pd.Series([120.0, 85.0], index=times)  # B is out in the second period: 85 / 100 MW
    offers = plant_offers(stacks, net_demand)
    assert len(offers) == 2 * len(MARKUPS)
    assert offers["own_price"].tolist() == pytest.approx([50.0] * len(offers))
    assert offers["share"].tolist() == pytest.approx([0.25] * len(offers))


def test_plants_available_takes_out_two_plants_and_brings_them_back():
    capacity = pd.Series({"A": 100.0, "B": 150.0, "C": 200.0, "D": 250.0})
    out_mw = pd.Series([0.0, 350.0, 350.0, 0.0], index=periods(4))
    available = plants_available(out_mw, capacity, capacity, np.random.default_rng(0))
    out = available.iloc[1] == 0.0
    assert out.sum() == 2 and capacity[out].sum() == 350.0  # A and D, or B and C
    assert (available.iloc[2] == available.iloc[1]).all()
    assert (available.iloc[3] == capacity).all()


def test_plants_available_derates_one_plant_when_no_two_fit():
    capacity = pd.Series({"A": 100.0, "B": 150.0})
    out_mw = pd.Series([30.0, 0.0], index=periods(2))
    available = plants_available(out_mw, capacity, capacity, np.random.default_rng(0))
    lost = capacity - available.iloc[0]
    assert lost.sum() == pytest.approx(30.0) and (lost > 0).sum() == 1  # keeps 70 % of A or 80 % of B
    assert (available.iloc[1] == capacity).all()


def test_plants_available_refuses_outages_that_fit_no_plants():
    capacity = pd.Series({"A": 100.0, "B": 150.0})
    with pytest.raises(ValueError, match="no plants fit"):
        plants_available(pd.Series([1000.0], index=periods(1)), capacity, capacity, np.random.default_rng(0))
    with pytest.raises(ValueError, match="coming back"):  # A is out (100 MW), but 70 MW come back
        plants_available(pd.Series([30.0], index=periods(1)), capacity, capacity - [100.0, 0.0],
                         np.random.default_rng(0))


def test_project_stacks_goes_on_from_the_stacks():
    # Three plants (450 MW). The stacks cover 2 periods, and the forecasts 5, so 3 periods are projected.
    capacity = {"A": 100.0, "B": 150.0, "C": 200.0}
    times = periods(5)
    stacks = stacks_table(times[:2], capacity, [0.60, 0.60])
    # A forecast's known outage is the MW out when it was issued. The last forecast is issued at the start of
    # the 4th period, and 250 MW are out: A and B, the only two plants that add up to 250 MW.
    forecasts = forecasts_table(times, [270.0] * 5, out_mw=[0.0, 0.0, 0.0, 0.0, 250.0])
    projected = project_stacks(stacks, forecasts).set_index(["period_sgt", "facility_id", "product", "band"])
    assert projected.index.get_level_values("period_sgt").unique().tolist() == list(times[2:])
    mw = projected["mw"].groupby(["period_sgt", "facility_id"]).sum()  # the plant's 8 bands, 25 % each
    assert mw[times[2]].tolist() == pytest.approx([200.0, 300.0, 400.0])
    assert mw[times[3]].tolist() == pytest.approx([0.0, 0.0, 400.0])
    assert mw[times[4]].tolist() == pytest.approx([0.0, 0.0, 400.0])  # no later forecast: still out
    # Utilisation 270 / 450 MW = 0.6, below the kink: own price ($50) + flat markup + noise. The noise is one
    # draw per plant, product and period, so a plant's energy bands all move together.
    energy = projected.loc[times[2], "price"].xs("Energy", level="product").unstack("band")
    assert (energy.sub(energy[1], axis=0) - [0.0, 12.0, 38.0, 105.0, 250.0]).abs().max().max() < 1e-9
    assert (energy[1] - 50.0).abs().max() < 10.0  # 5 sd of the noise
    # Utilisation 270 / 200 MW once A and B are out, so C adds the rising markup
    assert projected.loc[(times[3], "C", "Energy", 5), "price"] == pytest.approx(
        50.0 + 250.0 + 1666.67 * (270.0 / 200.0 - 0.67), abs=10.0)


def test_project_stacks_needs_forecasts_after_the_stacks():
    times = periods(2)
    stacks = stacks_table(times, {"A": 100.0}, [0.60, 0.60])
    with pytest.raises(ValueError, match="no forecasts after"):
        project_stacks(stacks, forecasts_table(times, [60.0, 60.0]))


def test_project_market_adds_the_projected_periods_with_their_prices_without_us():
    # Two 2,000 MW plants, A at $50 and B at $80 (own prices). EMA's data covers 2 periods, and the forecasts 4.
    times = periods(4)
    stacks = pd.concat([stacks_table(times[:2], {"A": 2000.0}, [0.225, 0.225], own_price=50.0),
                        stacks_table(times[:2], {"B": 2000.0}, [0.225, 0.225], own_price=80.0)],
                       ignore_index=True)
    # Forecast load 900 MW and solar 100 MW. We expect no solar at night, so net demand is 900 MW. EMA's own
    # forecast, 800 MW, sets the offers' markup, which is flat at this utilisation.
    forecasts = forecasts_table(times, [800.0] * 4)
    # Net demand was 0 MW in EMA's periods, so no plant was running when the projection starts
    prices = prices_table(energy=[0.0, 0.0]).assign(net_demand_mw=0.0, primary_requirement_mw=110.0,
                                                    contingency_requirement_mw=550.0,
                                                    regulation_requirement_mw=105.0)
    market, offers = project_market(prices, stacks, forecasts)

    assert market["period_sgt"].tolist() == list(times)
    assert market["period"].tolist() == [1, 2, 3, 4]
    projected_offers = project_stacks(stacks, forecasts)
    pd.testing.assert_frame_equal(offers, pd.concat([stacks, projected_offers], ignore_index=True))
    projected = market.iloc[2:]
    assert projected["net_demand_mw"].tolist() == [900.0, 900.0]  # the load forecast, less no solar at night
    assert projected["contingency_requirement_mw"].tolist() == [550.0, 550.0]  # the event from 31 Oct 00:00
    # Each band offers 500 MW. From 0 MW, each plant can rise to 42 % of its MW (840 MW), so B's band 1 ($80 plus
    # noise) sets the first price. Then A runs 900 MW: all of its band 1 (own price plus noise), and part of its
    # band 2, $12 dearer, which sets the price.
    energy = offers[offers["product"] == "Energy"].set_index(["period_sgt", "facility_id", "band"])["price"]
    assert projected["energy_price"].tolist() == pytest.approx([energy[(times[2], "B", 1)],
                                                                energy[(times[3], "A", 2)]])
