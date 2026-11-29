import pytest

from src import battery

EVEN = 0.85**0.5  # charging and discharging efficiency when the loss is split evenly (92.2 %)


@pytest.mark.parametrize("split", battery.EFFICIENCY_SPLITS)
def test_round_trip_returns_85_percent(split):
    # charge 10 MW for one period, then discharge 8.5 MW (85 % of it): SOC is back where it started
    _, soc = battery.step(50.0, -10.0, split)
    delivered, soc = battery.step(soc, 8.5, split)
    assert delivered == pytest.approx(8.5)
    assert soc == pytest.approx(50.0)


def test_discharge_stops_at_soc_minimum():
    # from 10 MWh only 5 MWh is usable, which delivers 5 x 0.922 / 0.5 h = 9.22 MW for one period
    delivered, soc = battery.step(10.0, 100.0)
    assert delivered == pytest.approx(5.0 * EVEN / 0.5)
    assert soc == pytest.approx(battery.SOC_MIN_MWH)


def test_charge_stops_at_soc_maximum():
    # from 94 MWh only 1 MWh fits, which takes 1 / (0.922 x 0.5 h) = 2.17 MW for one period
    delivered, soc = battery.step(94.0, -100.0)
    assert delivered == pytest.approx(-1.0 / (EVEN * 0.5))
    assert soc == pytest.approx(battery.SOC_MAX_MWH)


def test_full_battery_cannot_charge_and_empty_battery_cannot_discharge():
    assert battery.step(battery.SOC_MAX_MWH, -10.0) == (0.0, battery.SOC_MAX_MWH)
    assert battery.step(battery.SOC_MIN_MWH, 10.0) == (0.0, battery.SOC_MIN_MWH)
