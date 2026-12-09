"""Rules in one place, so each can be changed or turned off cleanly.

EMA's FAQ and its timestamp email (Dec 2026) settled most of the rules we used to keep here. Those are now
fixed in the code. The ones left come from the wider market rules.

To test other settings without changing the defaults, pass a Rules instance:

    custom = rules.DEFAULT.replace(reserve_decimals=6)

To change the project-wide default, edit the defaults on `Rules` below.
"""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Rules:
    """Settings for the rules."""

    # Decimal places allowed for reserve MW (Chapter 6, 5.3.5 & 5.4.6). None turns the check off.
    reserve_decimals: int | None = 1

    # RC383 5.2B.3.1 & 5.2B.4: offer prices in whole cents, and 0 MW bands priced at $0.00.
    whole_cent_prices: bool = True
    zero_mw_priced_zero: bool = True

    def __post_init__(self):
        if self.reserve_decimals is not None and self.reserve_decimals < 0:
            raise ValueError(f"reserve_decimals must be non-negative or None, got {self.reserve_decimals}")

    def replace(self, **changes):
        """Return a copy of these rules with `changes` applied."""
        return replace(self, **changes)

    def skipped_rules(self):
        """Validation rule names turned off by the toggles on this Rules instance."""
        skipped = []
        if not self.whole_cent_prices:
            skipped.append("price not in whole cents")
        if not self.zero_mw_priced_zero:
            skipped.append("0 MW band not priced at $0.00")
        return tuple(skipped)


DEFAULT = Rules()
