import pandas as pd
import pytest
from openpyxl import load_workbook

from src import timing
from src.bids import from_template, validate_bids
from src.data_loading import TEMPLATE
from src.run import (
    DECEMBER_START,
    NOVEMBER_START,
    SUBMISSION_SHEET,
    november_periods,
    submission_table,
    write_submission_workbook,
)


def periods(count=2):
    return pd.date_range(NOVEMBER_START, periods=count, freq=timing.PERIOD_LENGTH)


def sample_bids():
    window = periods()
    return pd.DataFrame({
        "period_sgt": [window[0], window[0], window[1], window[1]],
        "product": ["Energy", "Primary Reserve", "Energy", "Regulation"],
        "band": [1, 1, 1, 1],
        "price": [4500.0, 0.0, 0.0, 0.0],
        "mw": [-20.0, 20.0, 30.0, 20.0],
    })


def test_submission_table_has_every_period_product_pair_and_keeps_empty_bands_blank():
    table = submission_table(sample_bids(), periods())

    assert len(table) == 2 * 4
    assert table[["Trading Date", "Trading Period", "Product"]].values.tolist() == [
        [pd.Timestamp("2026-11-01"), 1, "Energy"],
        [pd.Timestamp("2026-11-01"), 1, "Primary Reserve"],
        [pd.Timestamp("2026-11-01"), 1, "Contingency Reserve"],
        [pd.Timestamp("2026-11-01"), 1, "Regulation"],
        [pd.Timestamp("2026-11-01"), 2, "Energy"],
        [pd.Timestamp("2026-11-01"), 2, "Primary Reserve"],
        [pd.Timestamp("2026-11-01"), 2, "Contingency Reserve"],
        [pd.Timestamp("2026-11-01"), 2, "Regulation"],
    ]
    assert table.loc[2, "Price 1 ($/MWh)"] is pd.NA or pd.isna(table.loc[2, "Price 1 ($/MWh)"])
    assert table.loc[2, "Quantity 1 (MW)"] is pd.NA or pd.isna(table.loc[2, "Quantity 1 (MW)"])


def test_submission_table_rejects_bids_outside_the_window():
    outside = sample_bids().iloc[[0]].assign(period_sgt=pd.Timestamp("2026-10-31 23:30", tz=timing.TZ))
    with pytest.raises(ValueError, match="outside the submission window"):
        submission_table(outside, periods())


def test_november_periods_requires_complete_gate_eligible_forecasts():
    all_periods = pd.date_range(NOVEMBER_START, DECEMBER_START, freq=timing.PERIOD_LENGTH, inclusive="left")
    forecasts = pd.DataFrame({
        "period_sgt": all_periods,
        "issue_time_sgt": all_periods - timing.GATE_CLOSURE,
    })

    assert november_periods(forecasts).equals(all_periods)
    with pytest.raises(ValueError, match="cover all 1440"):
        november_periods(forecasts.iloc[:-1])


def test_november_periods_rejects_forecast_issued_after_gate_closure():
    all_periods = pd.date_range(NOVEMBER_START, DECEMBER_START, freq=timing.PERIOD_LENGTH, inclusive="left")
    forecasts = pd.DataFrame({
        "period_sgt": all_periods,
        "issue_time_sgt": all_periods - timing.GATE_CLOSURE,
    })
    forecasts.loc[0, "issue_time_sgt"] = all_periods[0]

    with pytest.raises(ValueError, match="after gate closure"):
        november_periods(forecasts)


def test_write_submission_workbook_preserves_other_sheets_and_round_trips_bids(tmp_path):
    output = tmp_path / "submission.xlsx"

    write_submission_workbook(sample_bids(), periods(), TEMPLATE, output)

    original = load_workbook(TEMPLATE, data_only=False)
    generated = load_workbook(output, data_only=False)
    assert generated.sheetnames == original.sheetnames
    for sheet_name in original.sheetnames:
        if sheet_name != SUBMISSION_SHEET:
            original_values = list(original[sheet_name].values)
            generated_values = list(generated[sheet_name].values)
            assert generated_values == original_values
    generated.close()
    original.close()

    read_back = pd.read_excel(output, sheet_name=SUBMISSION_SHEET)
    read_back_bids = from_template(read_back)
    assert validate_bids(read_back_bids) == []
    assert len(read_back_bids) == len(sample_bids())


def test_write_submission_workbook_cannot_overwrite_source_template(tmp_path):
    with pytest.raises(ValueError, match="must not overwrite"):
        write_submission_workbook(sample_bids(), periods(), TEMPLATE, TEMPLATE)