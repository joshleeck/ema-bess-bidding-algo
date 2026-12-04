import pandas as pd
import pytest

from src import timing
from src.bids import from_template, to_template, validate_bids
from src.data_loading import TEMPLATE
from src.rules import Rules

T = pd.Timestamp("2026-11-01 00:00", tz=timing.TZ)
BLANK, INFINITE = float("nan"), float("inf")


def valid_bids():
    """Charge 40 MW below $100, discharge 30 MW above $300, and 30 MW of regulation at $0.00."""
    return pd.DataFrame({
        "period_sgt": [T, T, T],
        "product": ["Energy", "Energy", "Regulation"],
        "band": [1, 2, 1],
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
    (changed(2, price=-0.01), "price outside $0.00 to $4,500.00"),
    (changed(2, mw=-30.0), "negative MW in a reserve product"),
    (changed(2, mw=29.95), "too many decimals in a reserve MW"),
    (changed(1, price=50.0), "prices not rising with band number"),
    (changed(1, price=100.0), "discharging not priced above charging"),
    (changed(0, mw=-100.1), "charging or discharging over 100 MW"),
    (changed(1, mw=100.1), "charging or discharging over 100 MW"),
    (changed(2, mw=140.1), "energy + reserves over 100 MW"),  # charging 40 MW makes room for 140 MW of reserves
])
def test_each_rule_is_caught(bids, rule):
    assert rule in breached_rules(bids, reserve_decimals=1, skip=())


@pytest.mark.parametrize("energy_mw, reserve_mw, breaches", [
    ([-100.0], [100.0, 100.0], []),  # FAQ 11: charging 100 MW makes room for 200 MW of reserves
    ([-60.0, 60.0], [80.0, 80.0], []),  # FAQ 12: offering both ways; charging, up to 160 MW of reserves fit
    ([-60.0, 60.0], [80.0, 80.1], ["energy + reserves over 100 MW"]),
    ([60.0], [20.0, 20.0], []),  # FAQ 12: discharging 60 MW, up to 40 MW of reserves fit
    ([60.0], [20.0, 20.1], ["energy + reserves over 100 MW"]),
])
def test_charging_counts_as_negative_within_the_100_mw(energy_mw, reserve_mw, breaches):
    bids = pd.DataFrame({
        "period_sgt": T,
        "product": ["Energy"] * len(energy_mw) + ["Primary Reserve", "Contingency Reserve"],
        "band": [*range(1, len(energy_mw) + 1), 1, 1],
        "price": [100.0, 300.0][:len(energy_mw)] + [0.0, 0.0],
        "mw": energy_mw + reserve_mw,
    })
    assert breached_rules(bids) == breaches


@pytest.mark.parametrize("prices, breaches", [
    ([0.0, 4500.0, 4500.0], []),  # FAQ 14: from $0.00 to $4,500.00 inclusive, in every product
    ([-0.01, 4500.0, 4500.0], ["price outside $0.00 to $4,500.00"]),  # charging
    ([0.0, 4500.01, 4500.0], ["price outside $0.00 to $4,500.00"]),  # discharging
    ([0.0, 4500.0, 4500.01], ["price outside $0.00 to $4,500.00"]),  # regulation
])
def test_prices_must_be_from_0_to_4500_dollars(prices, breaches):
    assert breached_rules(valid_bids().assign(price=prices)) == breaches


def test_rules_ema_hasnt_confirmed_can_be_turned_off():
    assert breached_rules(changed(2, mw=29.95), reserve_decimals=2) == []
    assert breached_rules(changed(1, price=300.001), skip=("price not in whole cents",)) == []
    assert validate_bids(changed(1, price=300.001), rules=Rules(whole_cent_prices=False)) == []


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


def test_template_example_reads_and_is_valid():
    bids = from_template(pd.read_excel(TEMPLATE, sheet_name="Bid Submission"))
    assert len(bids) == 9  # 1 Nov period 1: 3 energy bands and 2 bands for each reserve
    assert (bids["period_sgt"] == T).all()
    # it discharges in bands 1-3, which FAQ 16 allows: bands are filled from band 1
    assert validate_bids(bids, skip=()) == []


def test_validate_bids_edge_cases():
    # Typo in skipped rule name fails loudly instead of silently passing
    with pytest.raises(ValueError, match="unknown skipped rules"):
        validate_bids(valid_bids(), skip=("not a real rule",))

    # Unknown product shouldn't also trigger "band number out of range"
    assert breached_rules(changed(2, product="Reserve")) == ["unknown product"]

    # reserve_decimals=None disables the decimal precision check completely
    assert validate_bids(changed(2, mw=29.1234567), reserve_decimals=None) == []


def test_to_template_converts_utc_to_sgt():
    utc_bids = valid_bids().assign(period_sgt=pd.Timestamp("2026-10-31 16:00:00+00:00"))
    sheet = to_template(utc_bids)
    assert (sheet["Trading Date"] == pd.Timestamp("2026-11-01")).all()
    assert (sheet["Trading Period"] == 1).all()
