# BESS Bidding Algorithm

A bidding algorithm for a hypothetical **100 MW / 100 MWh Battery Energy Storage System (BESS)**, developed for the EMA BESS Bidding Algorithm Competition. The algorithm generates price-quantity bidding schedules across four market products:

- Energy
- Primary Reserve
- Contingency Reserve
- Regulation

---

## Table of Contents

1. [Overview](#overview)
2. [Repository Structure](#repository-structure)
3. [Setup](#setup)
4. [Data](#data)
5. [Strategy Description](#strategy-description)
6. [Timing and No-Lookahead Compliance](#timing-and-no-lookahead-compliance)
7. [BESS Operating Constraints](#bess-operating-constraints)

---

## Overview

The competition dataset spans five months:

| Period | Length | Purpose |
|--------|--------|---------|
| Training | 4 months | Develop, train and validate the algorithm |
| Test | 1 month | Apply the algorithm to produce bidding schedules for submission |

**Training data** (delivered in two parts, combined into the full four-month set) includes pre-dispatch forecasts (demand, solar generation), delayed historical offer stacks for Energy and Ancillary Services, and market clearing prices for Energy, Primary Reserve, Contingency Reserve and Regulation.

**Test data** includes pre-dispatch forecasts and delayed historical offer stacks only. Clearing prices and offer stacks for the test period are **not** provided, so bids must be made under uncertainty about market outcomes, dispatch and state of charge (SOC). EMA simulates clearing and evaluates dispatch, SOC and revenue.

## Repository Structure

Items marked *(planned)* don't exist yet.

```
.
├── README.md
├── requirements.txt          # pinned Python dependencies
├── pytest.ini                # test settings (run the tests with: uv run pytest)
├── data/
│   ├── Phase_1_*.zip         # EMA datasets as received (unzip into raw/, see Setup)
│   ├── BESS_Competition_Template.xlsx   # EMA's bid submission template
│   └── raw/                  # unzipped EMA files (NOT committed, see Data)
├── notebooks/
│   ├── 01_objective_and_data.ipynb      # what the competition asks for, and the data
│   └── 02_backtest_m0.ipynb             # backtest harness check and reference strategies
├── src/
│   ├── timing.py             # trading periods (48 a day, SGT)
│   ├── battery.py            # BESS parameters and SOC arithmetic
│   ├── bids.py               # the bid table: offer-rule checks, template layout
│   ├── data_loading.py       # read the EMA files
│   ├── clearing.py           # backtest: clear our bids against market prices
│   ├── backtest.py           # backtest: check bids -> clear -> deliver within SOC -> revenue
│   ├── reference_strategies.py  # simple strategies and the perfect-foresight upper bound
│   ├── features.py           # (planned) feature engineering (timing-safe)
│   ├── model.py              # (planned) price / clearing outcome estimation
│   ├── bidding.py            # (planned) our bidding strategy
│   └── run.py                # (planned) entry point: produces the submission workbook
├── tests/                    # unit tests on hand-worked examples, including RC383's
├── output/
│   └── BESS_Competition_Template.xlsx   # (planned) final bidding schedules
└── docs/
    └── strategy.md           # (planned, optional) extended strategy write-up
```

## Setup

Python 3.12 (pinned in `.python-version`), with dependencies pinned in `requirements.txt`. We use [uv](https://docs.astral.sh/uv/) locally; `pip install -r requirements.txt` in any Python 3.12 virtual environment works too.

```bash
uv venv                               # create .venv (Python 3.12)
uv pip install -r requirements.txt    # install pinned dependencies

# unpack the EMA datasets into data/raw/ (not committed)
unzip data/Phase_1_Competition_Training_Datasets.zip -d data/raw
unzip data/Phase_1_Competition_Test_Dataset.zip -d data/raw

uv run pytest                         # run the tests
```

Run scripts with `uv run python <script>`. For notebooks, select `.venv` as the kernel in VS Code or Jupyter.

## Data

| First part of the training dataset, the one-month test dataset, and the bidding submission template (`BESS_Competition_Template.xlsx`)  |

The delayed historical offer stack training data is split across two parts. **The Part 1 and Part 2 offer stack files must be combined to form the complete four-month training dataset** before developing and validating the algorithm. This is done in `src/data_loading.py`.

## Strategy Description

> Fill in with your own approach. EMA asks for the methodology, key assumptions, treatment of BESS operating constraints, and the automation boundary.

### Methodology

*Describe how the algorithm works end to end, for example: how market conditions are analysed, how clearing prices or offer stack behaviour are estimated, how capacity is allocated across products, and how price-quantity bid curves are constructed.*

## Timing and No-Lookahead Compliance

The algorithm uses only information that would have been available at the time of each bidding decision. Use of future information may result in disqualification.

| Information | Rule applied |
|-------------|--------------|
| Pre-dispatch forecasts | Only forecasts available before **gate closure**, assumed to be **65 minutes before** the start of the trading period. Example: for a period starting 12:00 pm, only forecasts available by 10:55 am are used. |
| Historical offer stacks | Assumed available **28 calendar days** after the trading date. Example: for bids on 30 November, only offer stacks for 2 November and earlier are used. |

*Describe where in the code these rules are enforced (for example, a single function that filters data by availability timestamp) and any tests that check them.*

## BESS Operating Constraints

The hypothetical battery is **100 MW / 100 MWh**. Because dispatch and SOC are unknown at bidding time, the algorithm must account for them conservatively.

*Describe how the following are handled:*

- *Maximum charge and discharge power (100 MW)*
- *Energy capacity (100 MWh) and SOC limits*
- *Joint capacity allocation across Energy, Primary Reserve, Contingency Reserve and Regulation, avoiding commitments that cannot be delivered simultaneously*
- *Round-trip efficiency, if applicable*
- *SOC uncertainty, since SOC is determined by EMA's market simulation*

## Disclaimer

This project uses a hypothetical dataset provided by EMA solely for the purposes of the competition. Refer to EMA's competition paper for the prevailing terms and conditions.
