"""The competition battery (BESS): its parameters and how its state of charge (SOC) moves.

Parameters come from the template's Assumptions sheet. SOC is in MWh. Energy MW use the market's
sign convention: positive = discharging (selling), negative = charging (buying). Holding reserve or
regulation does not change SOC (EMA assumes 0 MWh activation).
"""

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
# Plans made for this split stay within the SOC limits whichever split EMA uses (notebook 02, section 3).
SAFE_SPLIT = "all_on_discharge"


def max_charge_mw(soc, split="even"):
    """Most MW the battery can charge for a whole period, starting at `soc`, without passing SOC max."""
    charge_eff, _ = EFFICIENCY_SPLITS[split]
    return min(POWER_MW, max(0.0, (SOC_MAX_MWH - soc) / (charge_eff * PERIOD_HOURS)))


def max_discharge_mw(soc, split="even"):
    """Most MW the battery can discharge for a whole period, starting at `soc`, without passing SOC min."""
    _, discharge_eff = EFFICIENCY_SPLITS[split]
    return min(POWER_MW, max(0.0, (soc - SOC_MIN_MWH) * discharge_eff / PERIOD_HOURS))


def step(soc, mw, split="even"):
    """Run the battery at `mw` for one period, starting at `soc`.

    Returns (MW actually delivered, SOC at the end of the period). If `mw` would take SOC past a
    limit, only the part that fits is delivered.
    """
    charge_eff, discharge_eff = EFFICIENCY_SPLITS[split]
    if mw >= 0:
        mw = min(mw, max_discharge_mw(soc, split))
        return mw, soc - mw * PERIOD_HOURS / discharge_eff
    mw = max(mw, -max_charge_mw(soc, split))
    return mw, soc - mw * PERIOD_HOURS * charge_eff


def run(energy_mw, split="even"):
    """Run the battery through consecutive periods at `energy_mw`, from the starting SOC (see `step`).

    Returns two lists, with one value per period: the MW delivered, and the SOC at the end (MWh).
    """
    soc, delivered, soc_at_end = SOC_START_MWH, [], []
    for mw in energy_mw:
        mw, soc = step(soc, mw, split)
        delivered.append(mw)
        soc_at_end.append(soc)
    return delivered, soc_at_end
