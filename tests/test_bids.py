import pandas as pd
import pytest

from src import timing
from src.bids import from_template, to_template, validate_bids
from src.data_loading import TEMPLATE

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
    (changed(0, band=7), "charging outside bands 1-5"),
    (changed(1, band=5), "discharging outside bands 6-10"),
    (changed(1, price=50.0), "prices not rising with band number"),
    (changed(2, mw=31.0), "energy + reserves over 100 MW"),
])
def test_each_rule_is_caught(bids, rule):
    assert any(breach.startswith(rule) for breach in validate_bids(bids))


def test_price_limits_can_be_changed_or_turned_off():
    bids = valid_bids().assign(price=[-300.0, 300.0, 50.0])  # charge, discharge, regulation
    limits = {"Energy": 300.0, "Regulation": 50.0}
    assert validate_bids(bids, limits) == []
    assert validate_bids(bids, {**limits, "Energy": 299.99})[0].startswith("price beyond the limit: 2 rows")
    assert validate_bids(bids, {**limits, "Regulation": 49.99})[0].startswith("price beyond the limit: 1 rows")

    no_limits = {"Energy": INFINITE, "Regulation": INFINITE}
    assert validate_bids(changed(1, price=99999.0), no_limits) == []
    assert validate_bids(changed(1, price=INFINITE), no_limits)[0].startswith("infinite price or MW")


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
    assert [breach.split(":")[0] for breach in validate_bids(bids)] == ["discharging outside bands 6-10"]
