import pandas as pd
from helpers import prices_table

from src.bids import bid_table
from src.clearing import clear_price_taker


def test_rc383_example():
    # RC383 section 3.1.2: charge -1 MW at -$200, $0 and $200; discharge +1 MW at $400 and $600
    prices = prices_table(energy=[-300.0, -100.0, 100.0, 300.0, 500.0, 800.0])
    periods = prices["period_sgt"]
    bids = pd.concat([
        bid_table(periods, "Energy", 1, -200.0, -1.0),
        bid_table(periods, "Energy", 2, 0.0, -1.0),
        bid_table(periods, "Energy", 3, 200.0, -1.0),
        bid_table(periods, "Energy", 6, 400.0, 1.0),
        bid_table(periods, "Energy", 7, 600.0, 1.0),
    ], ignore_index=True)
    assert clear_price_taker(bids, prices)["energy_mw"].tolist() == [-3, -2, -1, 0, 1, 2]


def test_reserve_band_clears_only_below_the_price():
    prices = prices_table(energy=[100.0], regulation=10.0)
    periods = prices["period_sgt"]
    bids = pd.concat([
        bid_table(periods, "Regulation", 1, 9.99, 20.0),  # below the price: clears
        bid_table(periods, "Regulation", 2, 10.00, 30.0),  # at the price: does not clear
        bid_table(periods, "Regulation", 3, 10.01, 40.0),  # above the price: does not clear
    ], ignore_index=True)
    assert clear_price_taker(bids, prices)["regulation_mw"].tolist() == [20.0]


def test_periods_without_bids_clear_nothing():
    prices = prices_table(energy=[100.0, 200.0])
    bids = bid_table(prices["period_sgt"][:1], "Energy", 6, 50.0, 10.0)
    assert clear_price_taker(bids, prices)["energy_mw"].tolist() == [10.0, 0.0]
