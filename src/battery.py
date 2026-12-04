"""The competition battery (BESS): its parameters, how its state of charge (SOC) moves, and how much
reserve it can hold.

Parameters come from the template's Assumptions sheet and EMA's FAQ. SOC is in MWh. Energy MW use the
market's sign convention: positive = discharging (selling), negative = charging (buying). Holding reserve
or regulation does not change SOC (EMA assumes 0 MWh activation).
"""

import numpy as np

POWER_MW = 100.0  # energy (charging counts as negative, FAQ 11-12) + all reserves in a period fit within this
CAPACITY_MWH = 100.0
SOC_MIN_MWH = 0.05 * CAPACITY_MWH
SOC_MAX_MWH = 0.95 * CAPACITY_MWH
SOC_START_MWH = 0.50 * CAPACITY_MWH  # at day 1, period 1; then carried over, never reset (FAQ 5)
ROUND_TRIP_EFFICIENCY = 0.85
# The loss is split evenly between charging and discharging: about 92.20 % each (FAQ 7)
CHARGE_EFFICIENCY = DISCHARGE_EFFICIENCY = ROUND_TRIP_EFFICIENCY**0.5
PERIOD_HOURS = 0.5


def max_charge_mw(soc):
    """Most MW the battery can charge for a whole period, starting at `soc`, without passing SOC max."""
    return min(POWER_MW, max(0.0, (SOC_MAX_MWH - soc) / (CHARGE_EFFICIENCY * PERIOD_HOURS)))


def max_discharge_mw(soc):
    """Most MW the battery can discharge for a whole period, starting at `soc`, without passing SOC min."""
    return min(POWER_MW, max(0.0, (soc - SOC_MIN_MWH) * DISCHARGE_EFFICIENCY / PERIOD_HOURS))


def step(soc, mw):
    """Run the battery at `mw` for one period, starting at `soc`.

    Returns (MW actually delivered, SOC at the end of the period). If `mw` would take SOC past a
    limit, only the part that fits is delivered.
    """
    if mw >= 0:
        mw = min(mw, max_discharge_mw(soc))
        return mw, soc - mw * PERIOD_HOURS / DISCHARGE_EFFICIENCY
    mw = max(mw, -max_charge_mw(soc))
    return mw, soc - mw * PERIOD_HOURS * CHARGE_EFFICIENCY


def run(energy_mw):
    """Run the battery through consecutive periods at `energy_mw`, from the starting SOC (see `step`).

    Returns two lists, with one value per period: the MW delivered, and the SOC at the end (MWh).
    """
    soc, delivered, soc_at_end = SOC_START_MWH, [], []
    for mw in energy_mw:
        mw, soc = step(soc, mw)
        delivered.append(mw)
        soc_at_end.append(soc)
    return delivered, soc_at_end


def reserve_limits(room_to_charge):
    """The limits SOC puts on the reserves held in a period.

    Returns one tuple per limit, ((primary, contingency, regulation), start, end, constant), meaning:

        MWh the reserves need   primary x its MW + contingency x its MW + regulation x its MW
        <= MWh there is         start x SOC at the start + end x SOC at the end + constant

    EMA's FAQ 8: the SOC above SOC min must be able to deliver all the reserves, and any discharging, for the
    whole period. Discharging is already in the SOC at the end (limit 2). Charging doesn't count (FAQ 8 counts
    only discharging), so the SOC at the start must be enough as well (limit 1).
    With `room_to_charge` (RC386, Appendix 6D, D.19A.4), there must also be room below SOC max to charge for
    the whole period, in case regulation is called downwards (limit 3).
    """
    out = PERIOD_HOURS / DISCHARGE_EFFICIENCY  # MWh of SOC used to deliver 1 MW for the whole period
    limits = [
        ((out, out, out), 1, 0, -SOC_MIN_MWH),
        ((out, out, out), 0, 1, -SOC_MIN_MWH),
    ]
    if room_to_charge:
        limits.append(((0, 0, PERIOD_HOURS * CHARGE_EFFICIENCY), 0, -1, SOC_MAX_MWH))
    return limits


def backed_share(reserve_mw, energy_mw, soc_at_end, room_to_charge):
    """The share (0 to 1) of each period's reserves that the battery can hold: within 100 MW together with its
    energy, charging counting as negative (FAQ 11-12), and with SOC behind them (`reserve_limits`).

    `reserve_mw` has a row each for primary, contingency and regulation, and a column for each period.
    `energy_mw` and `soc_at_end` are from `run`. If the reserves don't all fit, all three are cut by the same share.
    """
    soc_at_end = np.asarray(soc_at_end, dtype=float)
    if len(soc_at_end) == 0:
        return np.array([], dtype=float)
    soc_at_start = np.append(SOC_START_MWH, soc_at_end[:-1])
    # (what the reserves need, what there is): first MW, then MWh for each of the reserve_limits
    limits = [(np.sum(reserve_mw, axis=0), POWER_MW - np.asarray(energy_mw, dtype=float))]
    for mwh_per_mw, start, end, constant in reserve_limits(room_to_charge):
        limits.append((np.dot(mwh_per_mw, reserve_mw), start * soc_at_start + end * soc_at_end + constant))
    share = np.ones(len(soc_at_end))
    for need, room in limits:
        room = np.maximum(room, 0)
        short = need > room
        share[short] = np.minimum(share[short], room[short] / need[short])
    return share
