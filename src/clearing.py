"""Market clearing for our bids.

M0 treats us as a price-taker: our bids clear against historical prices and do not move them.
A later milestone adds an engine that re-clears the market with our bids in it; it will return the
same table, so everything downstream (SOC, revenue) stays unchanged.
"""

import numpy as np

from src.bids import PRODUCTS


def clear_price_taker(bids, prices):
    """Clear `bids` against the fixed prices in `prices`.

    Returns one row per period in `prices`, with its four prices ({product}_price) and the MW
    cleared for each product ({product}_mw; energy is + when discharging and - when charging).

    A charge band (MW < 0) clears when its price is above the market price. A discharge band or a
    reserve band (MW > 0) clears when its price is below the market price (RC383 section 3.1.2).
    Bands clear whole, and a band priced exactly at the market price does not clear.
    """
    price_columns = [f"{key}_price" for key in PRODUCTS.values()]
    cleared = prices[["period_sgt"] + price_columns].reset_index(drop=True)

    # the market price each band faces
    market = prices.melt(id_vars="period_sgt", value_vars=price_columns,
                         var_name="price_column", value_name="market_price")
    bands = bids.assign(price_column=bids["product"].map(PRODUCTS) + "_price")
    bands = bands.merge(market, on=["period_sgt", "price_column"])
    clears = np.where(bands["mw"] < 0,
                      bands["price"] > bands["market_price"],
                      bands["price"] < bands["market_price"])

    cleared_mw = (bands[clears]
                  .pivot_table(index="period_sgt", columns="product", values="mw", aggfunc="sum")
                  .reindex(index=cleared["period_sgt"], columns=list(PRODUCTS))
                  .fillna(0.0))
    for product, key in PRODUCTS.items():
        cleared[f"{key}_mw"] = cleared_mw[product].to_numpy()
    return cleared
