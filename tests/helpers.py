"""Small hand-made inputs shared by the tests."""

import pandas as pd

from src import timing


def offers_table(*offers):
    """One period's offer stack, from (facility_id, product, price, mw, available_mw) tuples."""
    return pd.DataFrame(offers, columns=["facility_id", "product", "price", "mw", "available_mw"])


def prices_table(energy, primary=0.0, contingency=0.0, regulation=0.0):
    """Clearing prices for consecutive periods from 1 Nov 2026 00:00 SGT, one period per energy price."""
    return pd.DataFrame({
        "period_sgt": pd.date_range("2026-11-01", periods=len(energy), freq="30min", tz=timing.TZ),
        "energy_price": energy,
        "primary_price": primary,
        "contingency_price": contingency,
        "regulation_price": regulation,
    })
