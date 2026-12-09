"""Create the EMA submission workbook for Average Day Plan + Pricing for Shortages: the average-day plan with reserves
priced for shortages (price_for_shortages in src/bidding.py)."""

import argparse
from copy import copy
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from src import timing
from src.bidding import price_for_shortages
from src.bids import PRODUCTS, TEMPLATE_KEYS, to_template, validate_bids
from src.data_loading import DATA, TEMPLATE, available_prices, bid_forecasts, load_prices, load_stacks

NOVEMBER_START = pd.Timestamp("2026-11-01", tz=timing.TZ)
DECEMBER_START = pd.Timestamp("2026-12-01", tz=timing.TZ)
SUBMISSION_SHEET = "Bid Submission"
OUTPUT = DATA.parent / "output" / "BESS_Competition_Template_Submission.xlsx"
TEMPLATE_COLUMNS = TEMPLATE_KEYS + [
    column for band in range(1, 11)
    for column in (f"Price {band} ($/MWh)", f"Quantity {band} (MW)")
]


def november_periods(forecasts):
    """Return all 1,440 November 2026 periods with forecasts available by each period's gate closure."""
    november = forecasts.loc[
        forecasts["period_sgt"].ge(NOVEMBER_START) & forecasts["period_sgt"].lt(DECEMBER_START)
    ].sort_values("period_sgt")
    periods = timing.to_sgt(november["period_sgt"])
    expected = pd.date_range(NOVEMBER_START, DECEMBER_START, freq=timing.PERIOD_LENGTH, inclusive="left")
    if not periods.equals(expected):
        raise ValueError(f"November forecasts must cover all {len(expected)} half-hour periods exactly once")
    if (november["issue_time_sgt"] > november["period_sgt"] - timing.GATE_CLOSURE).any():
        raise ValueError("November period list includes a forecast issued after gate closure")
    return periods


def submission_table(bids, periods):
    """Expand active offers into every date/period/product row required by the EMA template."""
    periods = timing.to_sgt(periods)
    timing.check_consecutive(periods)
    breaches = validate_bids(bids)
    if breaches:
        raise ValueError("invalid bids:\n" + "\n".join(breaches))
    bid_periods = timing.to_sgt(bids["period_sgt"])
    if not bid_periods.isin(periods).all():
        raise ValueError("bids include periods outside the submission window")

    template_bids = to_template(bids)
    rows = [
        {
            "Trading Date": period.tz_localize(None).normalize(),
            "Trading Period": int(trading_period),
            "Product": product,
        }
        for period, trading_period in zip(periods, timing.trading_period(periods))
        for product in PRODUCTS
    ]
    grid = pd.DataFrame(rows)
    full = grid.merge(template_bids, on=TEMPLATE_KEYS, how="left", validate="one_to_one", sort=False)
    return full[TEMPLATE_COLUMNS]


def _find_header(sheet):
    required = set(TEMPLATE_COLUMNS)
    for row in range(1, sheet.max_row + 1):
        columns = {
            sheet.cell(row, column).value: column
            for column in range(1, sheet.max_column + 1)
            if sheet.cell(row, column).value is not None
        }
        if required.issubset(columns):
            return row, columns
    raise ValueError(f"could not find the full bid header in the {SUBMISSION_SHEET!r} sheet")


def write_submission_workbook(bids, periods, template_path=TEMPLATE, output_path=OUTPUT):
    """Write validated bids to a copy of the template, preserving its other sheets and formatting."""
    template_path, output_path = Path(template_path), Path(output_path)
    if template_path.resolve() == output_path.resolve():
        raise ValueError("output_path must not overwrite the original competition template")
    table = submission_table(bids, periods)
    workbook = load_workbook(template_path)
    if SUBMISSION_SHEET not in workbook.sheetnames:
        raise ValueError(f"template is missing the {SUBMISSION_SHEET!r} sheet")
    sheet = workbook[SUBMISSION_SHEET]
    header_row, columns = _find_header(sheet)

    product_styles = {}
    product_heights = {}
    product_column = columns["Product"]
    for row in range(header_row + 1, sheet.max_row + 1):
        product = sheet.cell(row, product_column).value
        if product in PRODUCTS and product not in product_styles:
            product_styles[product] = {
                name: copy(sheet.cell(row, column)._style) for name, column in columns.items()
            }
            product_heights[product] = sheet.row_dimensions[row].height
    if set(product_styles) != set(PRODUCTS):
        missing = sorted(set(PRODUCTS) - set(product_styles))
        raise ValueError(f"template is missing sample rows for products: {missing}")

    last_existing_row = sheet.max_row
    for row in range(header_row + 1, last_existing_row + 1):
        for column in columns.values():
            sheet.cell(row, column).value = None

    for row_number, record in enumerate(table.to_dict("records"), start=header_row + 1):
        product = record["Product"]
        for name, column in columns.items():
            value = record.get(name)
            if pd.isna(value):
                value = None
            elif isinstance(value, pd.Timestamp):
                value = value.to_pydatetime()
            sheet.cell(row_number, column).value = value
            sheet.cell(row_number, column)._style = copy(product_styles[product][name])
        sheet.row_dimensions[row_number].height = product_heights[product]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    workbook.close()
    return output_path


def generate_submission(template_path=TEMPLATE, output_path=OUTPUT):
    """Generate the full November Average Day Plan + Pricing for Shortages workbook using each period's gate-eligible
    forecasts.

    The historical prices and offer stacks are limited to those published by the first period's gate closure.
    Forecasts are limited separately to each target period's gate closure, so this models rolling decisions, not a
    static workbook finalized once before November.
    """
    forecasts = bid_forecasts()
    periods = november_periods(forecasts)
    history = available_prices(load_prices(), periods[0])
    if history.empty:
        raise ValueError("no training clearing prices were available by the first November gate closure")
    bids = price_for_shortages(history, periods, forecasts=forecasts, stacks=load_stacks())
    return write_submission_workbook(bids, periods, template_path, output_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=TEMPLATE, help="EMA competition workbook")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="path for the populated workbook")
    args = parser.parse_args(argv)
    output_path = generate_submission(args.template, args.output)
    print("Forecasts are gated per target period; confirm EMA permits rolling decisions before submitting.")
    print(f"Created the Average Day Plan + Pricing for Shortages submission workbook: {output_path}")


if __name__ == "__main__":
    main()