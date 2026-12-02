"""Unconfirmed hackathon rules in one place, so each can be toggled or overridden cleanly.

Confirmed BESS parameters (100 MW / 100 MWh, 5-95 % SOC, 85 % RTE, 0.5 h periods, 50 % initial SOC)
live in src/battery.py. Everything here is unconfirmed by EMA's hackathon documents (see README,
"Rules EMA Hasn't Confirmed").

To test an alternative rule set without changing global defaults, pass a Rules instance:

    custom = rules.DEFAULT.replace(reserve_headroom=False, reserve_decimals=6)

To change the project-wide default in one place, edit the defaults on `Rules` below (or replace
`rules.DEFAULT`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from src import battery

# Singapore Market Rules Appendix 6J (1 Jan 2026), J.1.7 & J.2: VoLL = $5,000, CDC = -$5,000.
# Energy can range from -limit to +limit; reserve products have a $0 floor (Chapter 6, 5.3.4 & 5.4.5).
APPENDIX_6J_PRICE_LIMITS = MappingProxyType({
    "Energy": 4500.00,
    "Primary Reserve": 4250.00,
    "Contingency Reserve": 3250.00,
    "Regulation": 300.00,
})

VALID_STACK_DELAY_MODES = ("trading_date", "publication_time")


@dataclass(frozen=True)
class Rules:
    """Toggleable assumptions for rules EMA hasn't confirmed."""

    # RC386 (Appendix 6D, D.19A.1-4): reserves and regulation require SOC headroom behind them.
    reserve_headroom: bool = True

    # How the 15 % round-trip loss splits between charging and discharging (a key of
    # battery.EFFICIENCY_SPLITS). We plan with battery.SAFE_SPLIT, which stays within SOC limits whichever
    # split EMA uses (notebook 02).
    planning_split: str = battery.SAFE_SPLIT
    evaluation_split: str = "even"

    # Maximum offer price ($/MWh) for each product (Appendix 6J). Use float("inf") for no cap.
    # The default table is read-only, so changing one Rules' limits can't change another's: pass a new table.
    price_limits: Mapping[str, float] = APPENDIX_6J_PRICE_LIMITS

    # Decimal places allowed for reserve MW (Chapter 6, 5.3.5 & 5.4.6). None turns the check off.
    reserve_decimals: int | None = 1

    # RC383 Annex 1, 5.2B.2.4: charge in bands 1-5, discharge in bands 6-10.
    # False switches both validation and generated discharge bids to start from band 1 (template example).
    rc383_energy_bands: bool = True

    # Strict reading of the template's 100 MW cap: charge + discharge + reserves <= 100 MW.
    # False checks max(charge, discharge) + reserves <= 100 MW (since only one direction can clear).
    strict_power_cap: bool = True

    # RC383 5.2B.3.1 & 5.2B.4: offer prices in whole cents, and 0 MW bands priced at $0.00.
    whole_cent_prices: bool = True
    zero_mw_priced_zero: bool = True

    # Chapter 6, 5.3.4 & 5.4.5: reserve and regulation offer prices cannot be negative.
    non_negative_reserve_prices: bool = True

    # Offer stack 28-day delay (data_loading.available_stacks). "publication_time": only stacks published by
    # gate closure, by EMA's CSV column (period start + 28 days 8 h), which also meets the template's rule.
    # "trading_date": every stack up to trading date D - 28, as in EMA's email example (2 Nov for 30 Nov),
    # though some of them come out after gate closure.
    stack_delay_mode: str = "publication_time"

    def __post_init__(self):
        if self.planning_split not in battery.EFFICIENCY_SPLITS:
            raise ValueError(f"unknown planning_split: {self.planning_split!r}")
        if self.evaluation_split not in battery.EFFICIENCY_SPLITS:
            raise ValueError(f"unknown evaluation_split: {self.evaluation_split!r}")
        if self.stack_delay_mode not in VALID_STACK_DELAY_MODES:
            raise ValueError(f"unknown stack_delay_mode: {self.stack_delay_mode!r}")
        if self.reserve_decimals is not None and self.reserve_decimals < 0:
            raise ValueError(f"reserve_decimals must be non-negative or None, got {self.reserve_decimals}")

    def replace(self, **changes):
        """Return a copy of these rules with `changes` applied."""
        return replace(self, **changes)

    def discharge_band(self, charge_bands=0):
        """First Energy band number to use for discharging, given how many charging bands come before it."""
        return 6 if self.rc383_energy_bands else charge_bands + 1

    def skipped_rules(self):
        """Validation rule names turned off by the toggles on this Rules instance."""
        skipped = []
        if not self.rc383_energy_bands:
            skipped.extend(["charging outside bands 1-5", "discharging outside bands 6-10"])
        if not self.strict_power_cap:
            skipped.append("charging + discharging + reserves over 100 MW")
        if not self.whole_cent_prices:
            skipped.append("price not in whole cents")
        if not self.zero_mw_priced_zero:
            skipped.append("0 MW band not priced at $0.00")
        if not self.non_negative_reserve_prices:
            skipped.append("negative price in a reserve product")
        return tuple(skipped)


DEFAULT = Rules()
