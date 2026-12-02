import pandas as pd
import pytest

from src import timing
from src.bids import from_template, to_template, validate_bids
from src.data_loading import TEMPLATE
from src.rules import APPENDIX_6J_PRICE_LIMITS, Rules

T = pd.Timestamp("2026-11-01 00:00", tz=timing.TZ)
BLANK, INFINITE = float("nan"), float("inf")


def valid_bids():
    """Charge 40 MW below $100, discharge 30 MW above $300, 30 MW of regulation at $0.00: 100 MW in all."""
    return pd.DataFrame({
        "period_sgt": [T, T, T],
        "product": ["Energy", "Energy", "Regulation"],
        "band": [1, 6, 1],
        "price": [100.0, 300.0, 0.0],
        "mw": [-40.0, 30.0, 30.0],
    })


def changed(row, **values):
    """valid_bids() with some values in one row changed."""
    bids = valid_bids().astype({"band": float})  # float, so a band can be changed to 1.5 or blank
    for column, value in values.items():
        bids.loc[row, column] = value
    return bids


def breached_rules(bids, **settings):
    """The names of the rules that `bids` break, with the given validate_bids settings."""
    return [breach.split(":")[0] for breach in validate_bids(bids, **settings)]


def test_valid_bids_pass():
    assert validate_bids(valid_bids()) == []


@pytest.mark.parametrize("bids, rule", [
    (changed(2, period_sgt=pd.NaT), "blank value"),
    (changed(2, product=None), "blank value"),
    (changed(2, band=BLANK), "blank value"),
    (changed(2, price=BLANK), "blank value"),
    (changed(2, mw=BLANK), "blank value"),
    (changed(2, price=INFINITE), "infinite price or MW"),
    (changed(2, mw=INFINITE), "infinite price or MW"),
    (changed(2, product="Reserve"), "unknown product"),
    (changed(2, band=6), "band number out of range"),
    (changed(2, band=1.5), "band number not whole"),
    (changed(1, band=1), "band listed twice"),
    (changed(1, price=300.001), "price not in whole cents"),
    (changed(2, mw=0.0, price=5.0), "0 MW band not priced at $0.00"),
    (changed(2, price=-0.01), "negative price in a reserve product"),
    (changed(2, mw=-30.0), "negative MW in a reserve product"),
    (changed(2, mw=29.95), "too many decimals in a reserve MW"),
    (changed(0, band=7), "charging outside bands 1-5"),
    (changed(1, band=5), "discharging outside bands 6-10"),
    (changed(1, price=50.0), "prices not rising with band number"),
    (changed(1, price=100.0), "discharging not priced above charging"),
    (changed(0, mw=-71.0), "energy + reserves over 100 MW"),  # 71 MW of charging + 30 MW of regulation
    (changed(2, mw=31.0), "charging + discharging + reserves over 100 MW"),
])
def test_each_rule_is_caught(bids, rule):
    assert rule in breached_rules(bids, reserve_decimals=1, skip=())


def test_skipping_a_rule_keeps_the_templates_own_rules():
    # Discharging in band 2 breaks only RC383's band numbers. If it's also priced below charging, it breaks
    # the template's rule too.
    band_rule = "discharging outside bands 6-10"
    assert breached_rules(changed(1, band=2), skip=()) == [band_rule]
    assert breached_rules(changed(1, band=2), skip=(band_rule,)) == []
    below_charging = valid_bids().assign(band=[2, 1, 1], price=[100.0, 50.0, 0.0])
    assert breached_rules(below_charging, skip=(band_rule,)) == ["discharging not priced above charging"]

    # 60 MW of charging, 60 MW of discharging and 40 MW of regulation is 160 MW, but at most 100 MW can clear.
    strict_rule = "charging + discharging + reserves over 100 MW"
    both_ways = valid_bids().assign(mw=[-60.0, 60.0, 40.0])
    assert breached_rules(both_ways, skip=()) == [strict_rule]
    assert breached_rules(both_ways, skip=(strict_rule,)) == []
    over = both_ways.assign(mw=[-60.0, 60.0, 41.0])
    assert breached_rules(over, skip=(strict_rule,)) == ["energy + reserves over 100 MW"]


def test_reserve_decimals_can_be_changed():
    assert breached_rules(changed(2, mw=29.95), reserve_decimals=2) == []


def test_price_limits_can_be_changed_or_turned_off():
    bids = valid_bids().assign(price=[-300.0, 300.0, 50.0])  # charge, discharge, regulation
    limits = {**APPENDIX_6J_PRICE_LIMITS, "Energy": 300.0, "Regulation": 50.0}
    assert validate_bids(bids, limits) == []
    assert validate_bids(bids, {**limits, "Energy": 299.99})[0].startswith("price beyond the limit: 2 rows")
    assert validate_bids(bids, {**limits, "Regulation": 49.99})[0].startswith("price beyond the limit: 1 rows")

    no_limits = dict.fromkeys(APPENDIX_6J_PRICE_LIMITS, INFINITE)
    assert validate_bids(changed(1, price=99999.0), no_limits) == []
    assert validate_bids(changed(1, price=INFINITE), no_limits)[0].startswith("infinite price or MW")

    # a product left out of the table would never be checked
    with pytest.raises(ValueError, match="no price limit for"):
        validate_bids(bids, {"Energy": 300.0, "Regulation": 50.0})


def test_template_layout_round_trip():
    next_period = valid_bids().assign(period_sgt=T + timing.PERIOD_LENGTH)
    bids = pd.concat([valid_bids(), next_period], ignore_index=True)
    back = from_template(to_template(bids))
    key = ["period_sgt", "product", "band"]
    pd.testing.assert_frame_equal(back.sort_values(key).reset_index(drop=True),
                                  bids.sort_values(key).reset_index(drop=True), check_dtype=False)


def test_half_filled_template_bands_are_kept_and_caught():
    sheet = to_template(valid_bids())
    sheet.loc[0, "Price 7 ($/MWh)"] = 400.0  # a price without a quantity
    sheet.loc[0, "Quantity 8 (MW)"] = 10.0  # a quantity without a price
    bids = from_template(sheet)
    assert len(bids) == 5  # the 3 valid bands and the 2 half-filled ones
    assert validate_bids(bids)[0].startswith("blank value: 2 rows")


def test_template_example_reads_but_breaks_rc383_band_numbering():
    bids = from_template(pd.read_excel(TEMPLATE, sheet_name="Bid Submission"))
    assert len(bids) == 9  # 1 Nov period 1: 3 energy bands and 2 bands for each reserve
    assert (bids["period_sgt"] == T).all()
    # the example discharges in bands 1-3; RC383 says bands 6-10 (one of our questions for EMA)
    assert breached_rules(bids, skip=()) == ["discharging outside bands 6-10"]
    assert validate_bids(bids, rules=Rules(rc383_energy_bands=False)) == []


def test_validate_bids_edge_cases():
    # Typo in skipped rule name fails loudly instead of silently passing
    with pytest.raises(ValueError, match="unknown skipped rules"):
        validate_bids(valid_bids(), skip=("not a real rule",))

    # Unknown product shouldn't also trigger "band number out of range"
    assert breached_rules(changed(2, product="Reserve")) == ["unknown product"]

    # Skipping negative reserve price shouldn't compare negative prices against the positive upper cap
    neg_reg = changed(2, price=-301.0)
    assert breached_rules(neg_reg, rules=Rules(non_negative_reserve_prices=False)) == []

    # reserve_decimals=None disables the decimal precision check completely
    assert validate_bids(changed(2, mw=29.1234567), reserve_decimals=None) == []


def test_to_template_converts_utc_to_sgt():
    utc_bids = valid_bids().assign(period_sgt=pd.Timestamp("2026-10-31 16:00:00+00:00"))
    sheet = to_template(utc_bids)
    assert (sheet["Trading Date"] == pd.Timestamp("2026-11-01")).all()
    assert (sheet["Trading Period"] == 1).all()
