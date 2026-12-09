"""The competition battery (BESS): its parameters, how its state of charge (SOC) moves, and how much
reserve it can hold.

Parameters come from the template's Assumptions sheet and EMA's FAQ. SOC is in MWh. Energy MW use the
market's sign convention: positive = discharging (selling), negative = charging (buying). Holding reserve
or regulation does not change SOC (Assumes 0 MWh activation).
"""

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


def reserve_limits():
    """The limits SOC puts on the reserves held in a period.

    Returns one tuple per limit, ((primary, contingency, regulation), start, end, constant), meaning:

        MWh the reserves need   primary x its MW + contingency x its MW + regulation x its MW
        <= MWh there is         start x SOC at the start + end x SOC at the end + constant

    EMA's FAQ 8: the SOC above SOC min must be able to deliver all the reserves, and any discharging, for the
    whole period. Discharging is already in the SOC at the end (limit 2). Charging doesn't count (FAQ 8 counts
    only discharging), so the SOC at the start must be enough as well (limit 1).
    """
    out = PERIOD_HOURS / DISCHARGE_EFFICIENCY  # MWh of SOC used to deliver 1 MW for the whole period
    return [
        ((out, out, out), 1, 0, -SOC_MIN_MWH),
        ((out, out, out), 0, 1, -SOC_MIN_MWH),
    ]


