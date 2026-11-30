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
│   ├── Phase_1_*.zip         # an earlier repack of EMA's datasets (not read by the code, see Data)
│   ├── BESS_Competition_Template.xlsx   # EMA's bid submission template
│   └── raw/                  # EMA's three dataset zips, unzipped in place (NOT committed, see Data)
├── notebooks/
│   ├── 01_objective_and_data.ipynb      # what the competition asks for, and the data
│   ├── 02_backtest_m0.ipynb             # backtest harness check and reference strategies
│   ├── 03_market_clearing_m1.ipynb      # re-running EMA's market from the offer stacks
│   ├── 04_average_day_strategy.ipynb    # our first strategy: backtest, and where it does well and badly
│   └── 05_reclearing_m3.ipynb           # strategies when our bids can move prices
├── src/
│   ├── timing.py             # trading periods (48 a day, SGT)
│   ├── battery.py            # BESS parameters and SOC arithmetic
│   ├── bids.py               # the bid table: offer-rule checks, template layout
│   ├── data_loading.py       # read the EMA files
│   ├── clearing.py           # clear our bids: at fixed prices, or by clearing the market again with them
│   ├── backtest.py           # backtest: check bids -> clear -> deliver within SOC -> revenue
│   ├── planning.py           # best schedule for given prices; turn a schedule into bids
│   ├── reference_strategies.py  # simple strategies and the perfect-foresight upper bound
│   ├── bidding.py            # our bidding strategy (average-day plan, with the tight rule)
│   ├── plotting.py           # chart style for the notebooks
│   ├── features.py           # (planned) feature engineering (timing-safe)
│   ├── model.py              # (planned) price / clearing outcome estimation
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

# put EMA's three dataset zips in data/raw/ (not committed), then unzip them there
unzip "data/raw/(Part 1) Phase_1_Competition_Training_Datasets.zip" -d data/raw
unzip "data/raw/(Part 2) Phase_1_Competition_Training_Datasets.zip" -d data/raw
unzip data/raw/Phase_1_Competition_Test_Dataset.zip -d data/raw

uv run pytest                         # run the tests
```

Run scripts with `uv run python <script>`. For notebooks, select `.venv` as the kernel in VS Code or Jupyter.

## Data

The code reads EMA's three dataset zips as EMA sent them. They are not committed: put them in `data/raw/`, which git ignores, and unzip them there (Setup). `src/data_loading.py` holds the paths, with EMA's own folder and file names.

| Zip | What's in it |
|---|---|
| `(Part 1) Phase_1_Competition_Training_Datasets.zip` | Jul–Oct clearing prices and pre-dispatch forecasts; offer stacks part 1 (3 Jun – 3 Aug) |
| `(Part 2) Phase_1_Competition_Training_Datasets.zip` | offer stacks part 2 (3 Aug – 3 Oct) |
| `Phase_1_Competition_Test_Dataset.zip` | November pre-dispatch forecasts; offer stacks for 4 Oct – 2 Nov |

The `data/Phase_1_*.zip` files in git are an earlier repack of the same data. The code doesn't read them: their folder and file names differ from EMA's, and the repack's Part 1 offer stacks were re-saved (`0.0` written as `0`; the values are unchanged).

The delayed historical offer stack training data is split across two parts. **The Part 1 and Part 2 offer stack files must be combined to form the complete four-month training dataset** before developing and validating the algorithm. `load_stacks()` in `src/data_loading.py` does this, and also fixes Part 1's 8-hour timestamp shift (notebook 01, section 5).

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

**Forecasts:** `load_forecasts()` in `src/data_loading.py` keeps only the latest forecast issued by gate closure for each period (tested in `tests/test_data_loading.py`). It never reads the training file's actual load and solar. It loads the Jul–Oct and November forecasts together, because November's tight level comes from how tight past shortages were forecast to be. `tests/test_bidding.py` also checks that a later forecast never changes an earlier bid.

*Offer stacks: our strategy doesn't use them yet. When it does, describe here where the 28-day rule is enforced and tested.*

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
