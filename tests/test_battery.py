import numpy as np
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
    delivered, soc = battery.step(10.0, 100.0, "even")
    assert delivered == pytest.approx(5.0 * EVEN / 0.5)
    assert soc == pytest.approx(battery.SOC_MIN_MWH)


def test_charge_stops_at_soc_maximum():
    # from 94 MWh only 1 MWh fits, which takes 1 / (0.922 x 0.5 h) = 2.17 MW for one period
    delivered, soc = battery.step(94.0, -100.0, "even")
    assert delivered == pytest.approx(-1.0 / (EVEN * 0.5))
    assert soc == pytest.approx(battery.SOC_MAX_MWH)


def test_run_carries_soc_from_one_period_to_the_next():
    # From 50 MWh, charging 90 MW for 0.5 h fills the battery (95 MWh), so the next charge doesn't fit.
    # Then discharging 85 MW for 0.5 h takes 42.5 / 0.85 = 50 MWh.
    delivered, soc = battery.run([-90.0, -10.0, 85.0], "all_on_discharge")
    assert delivered == pytest.approx([-90.0, 0.0, 85.0])
    assert soc == pytest.approx([95.0, 95.0, 45.0])


def test_full_battery_cannot_charge_and_empty_battery_cannot_discharge():
    assert battery.step(battery.SOC_MAX_MWH, -10.0, "even") == (0.0, battery.SOC_MAX_MWH)
    assert battery.step(battery.SOC_MIN_MWH, 10.0, "even") == (0.0, battery.SOC_MIN_MWH)


def spare_mwh(limit, start_soc, energy_mw, primary, contingency, regulation):
    """MWh to spare in one of battery.reserve_limits' limits, for a battery that loses 1 % each way."""
    mwh_per_mw, start, end, constant = battery.reserve_limits("rc386")[limit]
    _, end_soc = battery.step(start_soc, energy_mw, "rc386")
    return start * start_soc + end * end_soc + constant - np.dot(mwh_per_mw, [primary, contingency, regulation])


@pytest.mark.parametrize("limit, start_soc, energy_mw, primary, contingency, regulation", [
    (0, 45.35, 10.0, 30.0, 60.0, 10.0),  # page 10: needs 45.35 % at the start
    (2, 50.40, 10.0, 30.0, 60.0, 10.0),  # page 11: needs 50.4 %
    (3, 80.10, -10.0, 0.0, 0.0, 10.0),  # page 12: at most 80.1 %
    # Pages 10-11: 60 MW of primary while charging 10 MW. RC386 says 8.3 MWh, leaving out the losses.
    # With them, it's 10 / 0.99 for primary less 10 x 0.99 / 6 from charging: 8.45 MWh above the 10 %.
    (1, 10 + 10 / 0.99 - 10 * 0.99 / 6, -10.0, 60.0, 0.0, 0.0),
])
def test_reserve_limits_match_rc386s_worked_examples(monkeypatch, limit, start_soc, energy_mw, primary,
                                                     contingency, regulation):
    # RC386's battery also holds 100 MWh, but its SOC limits are 10-90 %
    monkeypatch.setattr(battery, "SOC_MIN_MWH", 10.0)
    monkeypatch.setattr(battery, "SOC_MAX_MWH", 90.0)
    monkeypatch.setitem(battery.EFFICIENCY_SPLITS, "rc386", (0.99, 0.99))
    spare = spare_mwh(limit, start_soc, energy_mw, primary, contingency, regulation)
    assert spare == pytest.approx(0.0, abs=0.005)  # RC386 rounds its answers to 0.01


def test_backed_share_depends_on_soc():
    # three periods that each hold 100 MW, and end half full, empty and full
    soc_at_end = [50.0, 5.0, 95.0]
    contingency = np.array([[0.0] * 3, [100.0] * 3, [0.0] * 3])  # rows: primary, contingency, regulation
    regulation = np.array([[0.0] * 3, [0.0] * 3, [100.0] * 3])
    # All the loss is on discharge. At 50 MWh, 45 is usable and delivers 45 x 0.85 = 38.25 MWh, which is
    # 76.5 MW for 30 min. An empty battery backs nothing. A full one has no room to charge, so it can't
    # back regulation, but it can back contingency: 90 x 0.85 = 76.5 MWh is more than the 50 it needs.
    split = "all_on_discharge"
    assert battery.backed_share(regulation, soc_at_end, split) == pytest.approx([0.765, 0.0, 0.0])
    assert battery.backed_share(contingency, soc_at_end, split) == pytest.approx([0.765, 0.0, 1.0])


def test_backed_share_handles_empty_input():
    assert battery.backed_share(np.zeros((3, 0)), [], "even").tolist() == []
