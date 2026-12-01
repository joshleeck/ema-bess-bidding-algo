"""The competition battery (BESS): its parameters, how its state of charge (SOC) moves, and how much
reserve its SOC can back.

Parameters come from the template's Assumptions sheet. SOC is in MWh. Energy MW use the market's
sign convention: positive = discharging (selling), negative = charging (buying). Holding reserve or
regulation does not change SOC (EMA assumes 0 MWh activation).

Unconfirmed rule toggles (RTE split defaults, RC386 reserve headroom) live in src/rules.py.
"""

import numpy as np

from src import rules as rule_config

POWER_MW = 100.0  # energy + all reserves offered in a period must fit within this
CAPACITY_MWH = 100.0
SOC_MIN_MWH = 0.05 * CAPACITY_MWH
SOC_MAX_MWH = 0.95 * CAPACITY_MWH
SOC_START_MWH = 0.50 * CAPACITY_MWH  # at day 1, period 1
ROUND_TRIP_EFFICIENCY = 0.85
PERIOD_HOURS = 0.5

# EMA doesn't say how the round-trip loss splits between charging and discharging.
# Each option is (charging efficiency, discharging efficiency); the two always multiply to 0.85.
EFFICIENCY_SPLITS = {
    "even": (ROUND_TRIP_EFFICIENCY**0.5, ROUND_TRIP_EFFICIENCY**0.5),
    "all_on_charge": (ROUND_TRIP_EFFICIENCY, 1.0),
    "all_on_discharge": (1.0, ROUND_TRIP_EFFICIENCY),
}
# Backwards-compatible aliases to src/rules.py defaults.
SAFE_SPLIT = rule_config.DEFAULT.planning_split
RESERVE_HEADROOM = rule_config.DEFAULT.reserve_headroom


def _split(split):
    return rule_config.DEFAULT.evaluation_split if split is None else split


def max_charge_mw(soc, split=None):
    """Most MW the battery can charge for a whole period, starting at `soc`, without passing SOC max."""
    charge_eff, _ = EFFICIENCY_SPLITS[_split(split)]
    return min(POWER_MW, max(0.0, (SOC_MAX_MWH - soc) / (charge_eff * PERIOD_HOURS)))


def max_discharge_mw(soc, split=None):
    """Most MW the battery can discharge for a whole period, starting at `soc`, without passing SOC min."""
    _, discharge_eff = EFFICIENCY_SPLITS[_split(split)]
    return min(POWER_MW, max(0.0, (soc - SOC_MIN_MWH) * discharge_eff / PERIOD_HOURS))


def step(soc, mw, split=None):
    """Run the battery at `mw` for one period, starting at `soc`.

    Returns (MW actually delivered, SOC at the end of the period). If `mw` would take SOC past a
    limit, only the part that fits is delivered.
    """
    split = _split(split)
    charge_eff, discharge_eff = EFFICIENCY_SPLITS[split]
    if mw >= 0:
        mw = min(mw, max_discharge_mw(soc, split))
        return mw, soc - mw * PERIOD_HOURS / discharge_eff
    mw = max(mw, -max_charge_mw(soc, split))
    return mw, soc - mw * PERIOD_HOURS * charge_eff


def run(energy_mw, split=None):
    """Run the battery through consecutive periods at `energy_mw`, from the starting SOC (see `step`).

    Returns two lists, with one value per period: the MW delivered, and the SOC at the end (MWh).
    """
    split = _split(split)
    soc, delivered, soc_at_end = SOC_START_MWH, [], []
    for mw in energy_mw:
        mw, soc = step(soc, mw, split)
        delivered.append(mw)
        soc_at_end.append(soc)
    return delivered, soc_at_end


def reserve_limits(split=None):
    """RC386's four limits on the reserves held in a period (Appendix 6D, D.19A.1-4).

    Returns one tuple per limit, ((primary, contingency, regulation), start, end, constant), meaning:

        MWh the reserves need   primary x its MW + contingency x its MW + regulation x its MW
        <= MWh there is         start x SOC at the start + end x SOC at the end + constant

    RC386 also counts the period's energy. Here, that is already in the SOC at the end.
    """
    charge_eff, discharge_eff = EFFICIENCY_SPLITS[_split(split)]
    out = 1 / discharge_eff  # MWh of SOC used per MWh delivered
    return [
        # 1. 30 min of regulation, with 10 min of primary and then 20 min of contingency
        ((out * 10 / 60, out * 20 / 60, out * 30 / 60), 0, 1, -SOC_MIN_MWH),
        # 2. the first 10 min of regulation and primary, when a third of the period's energy has moved
        ((out * 10 / 60, 0, out * 10 / 60), 2 / 3, 1 / 3, -SOC_MIN_MWH),
        # 3. 30 min of regulation and contingency
        ((0, out * 30 / 60, out * 30 / 60), 0, 1, -SOC_MIN_MWH),
        # 4. room to charge for 30 min of regulation (primary and contingency only discharge)
        ((0, 0, charge_eff * 30 / 60), 0, -1, SOC_MAX_MWH),
    ]


def backed_share(reserve_mw, soc_at_end, split=None):
    """The share (0 to 1) of each period's reserves that SOC can back (see `reserve_limits`).

    `reserve_mw` has a row each for primary, contingency and regulation, and a column for each period.
    `soc_at_end` is from `run`. If they don't all fit, all three are cut by the same share.
    """
    soc_at_end = np.asarray(soc_at_end, dtype=float)
    if len(soc_at_end) == 0:
        return np.array([], dtype=float)
    soc_at_start = np.append(SOC_START_MWH, soc_at_end[:-1])
    share = np.ones(len(soc_at_end))
    for mwh_per_mw, start, end, constant in reserve_limits(split):
        need = np.dot(mwh_per_mw, reserve_mw)
        room = np.maximum(start * soc_at_start + end * soc_at_end + constant, 0)
        short = need > room
        share[short] = np.minimum(share[short], room[short] / need[short])
    return share
