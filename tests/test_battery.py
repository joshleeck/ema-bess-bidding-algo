import numpy as np
import pytest

from src import battery

EVEN = 0.85**0.5  # charging and discharging efficiency: the loss is split evenly, 92.2 % each way (FAQ 7)
FILL_MW = -45 / (0.5 * EVEN)  # charging from 50 MWh, this fills the battery (95 MWh) in one period: 97.62 MW


def test_round_trip_returns_85_percent():
    # charge 10 MW for one period, then discharge 8.5 MW (85 % of it): SOC is back where it started
    _, soc = battery.step(50.0, -10.0)
    delivered, soc = battery.step(soc, 8.5)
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


def test_run_carries_soc_from_one_period_to_the_next():
    # From 50 MWh, only 97.62 MW of the 100 fits, and then the battery is full, so the next charge doesn't fit.
    # Then discharging 85 MW for 0.5 h takes 42.5 / 0.922 = 46.1 MWh.
    delivered, soc = battery.run([-100.0, -10.0, 85.0])
    assert delivered == pytest.approx([FILL_MW, 0.0, 85.0])
    assert soc == pytest.approx([95.0, 95.0, 95.0 - 42.5 / EVEN])


def test_full_battery_cannot_charge_and_empty_battery_cannot_discharge():
    assert battery.step(battery.SOC_MAX_MWH, -10.0) == (0.0, battery.SOC_MAX_MWH)
    assert battery.step(battery.SOC_MIN_MWH, 10.0) == (0.0, battery.SOC_MIN_MWH)


def held_mw(energy_mw, reserve_mw, room_to_charge=True):
    """The MW of reserves the battery can hold in each period, running at `energy_mw` from 50 MWh.
    `reserve_mw` lists (primary, contingency, regulation) for each period."""
    delivered, soc = battery.run(energy_mw)
    reserve_mw = np.array(reserve_mw).T  # a row for each product, as backed_share takes them
    return reserve_mw.sum(axis=0) * battery.backed_share(reserve_mw, delivered, soc, room_to_charge)


@pytest.mark.parametrize("energy_mw, expected", [
    (0.0, 5 * EVEN / 0.5),  # FAQ 8's example: 5 MWh usable, so 10 MW before the loss, 9.22 MW after
    (4.0, 5 * EVEN / 0.5 - 4),  # discharging uses some of it
    (-4.0, 5 * EVEN / 0.5),  # charging doesn't add to it (our reading of FAQ 8)
])
def test_soc_backs_discharging_and_reserves_together_as_in_faq_8(energy_mw, expected):
    # The first period discharges from 50 to 10 MWh (10 % SOC): 40 x 0.922 / 0.5 h = 73.76 MW. The second
    # offers 10 MW of contingency.
    held = held_mw([40 * EVEN / 0.5, energy_mw], [(0, 0, 0), (0, 10.0, 0)])
    assert held == pytest.approx([0.0, expected])


def test_reserves_fit_within_100_mw_with_the_energy_as_in_faq_12():
    # FAQ 12: discharging 60 MW, the battery can hold up to 40 MW of reserves. SOC isn't the limit here: the
    # first period fills the battery, and 90 MWh would back far more.
    held = held_mw([FILL_MW, 60.0], [(0, 0, 0), (80.0, 80.0, 0)])
    assert held == pytest.approx([0.0, 40.0])


def test_a_full_battery_cannot_hold_regulation_unless_that_is_turned_off():
    # RC386 (Appendix 6D, D.19A.4): regulation can be called downwards, so it needs room below SOC max to charge.
    # A full battery has none, but it can still hold contingency, which only discharges.
    energy_mw = [FILL_MW, 0.0]
    assert held_mw(energy_mw, [(0, 0, 0), (0, 0, 50.0)]) == pytest.approx([0.0, 0.0])
    assert held_mw(energy_mw, [(0, 0, 0), (0, 50.0, 0)]) == pytest.approx([0.0, 50.0])
    assert held_mw(energy_mw, [(0, 0, 0), (0, 0, 50.0)], room_to_charge=False) == pytest.approx([0.0, 50.0])


def test_room_to_charge_matches_rc386s_worked_example(monkeypatch):
    # RC386, page 12: its battery also holds 100 MWh, but loses 1 % each way, with SOC max 90 %. Charging 10 MW
    # and holding 10 MW of regulation, it can start the period at up to 80.1 % (RC386 rounds to 0.01).
    monkeypatch.setattr(battery, "SOC_MAX_MWH", 90.0)
    monkeypatch.setattr(battery, "CHARGE_EFFICIENCY", 0.99)
    mwh_per_mw, start, end, constant = battery.reserve_limits(room_to_charge=True)[-1]
    _, end_soc = battery.step(80.10, -10.0)
    spare_mwh = start * 80.10 + end * end_soc + constant - np.dot(mwh_per_mw, [0.0, 0.0, 10.0])
    assert spare_mwh == pytest.approx(0.0, abs=0.005)


def test_backed_share_handles_empty_input():
    assert battery.backed_share(np.zeros((3, 0)), [], [], room_to_charge=True).tolist() == []
