# BESS Bidding Algorithm

A bidding algorithm for a hypothetical **100 MW / 100 MWh Battery Energy Storage System (BESS)**, developed for **Phase 1** of the EMA BESS Bidding Algorithm Competition. The algorithm generates price-quantity bidding schedules across four market products:

- Energy
- Primary Reserve
- Contingency Reserve
- Regulation

> **Submission deadline:** 11 December 2026, 23:59 SGT, to `EMA_Energy_Storage@ema.gov.sg`

---

## Table of Contents

1. [Overview](#overview)
2. [Repository Structure](#repository-structure)
3. [Setup](#setup)
4. [Data](#data)
5. [Usage](#usage)
6. [Strategy Description](#strategy-description)
7. [Timing and No-Lookahead Compliance](#timing-and-no-lookahead-compliance)
8. [BESS Operating Constraints](#bess-operating-constraints)
9. [Automation vs Human Intervention](#automation-vs-human-intervention)
10. [Reproducibility](#reproducibility)
11. [Submission Checklist](#submission-checklist)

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

> Update this section to match the final layout.

```
.
├── README.md
├── requirements.txt          # Python dependencies (or renv.lock / DESCRIPTION for R)
├── data/
│   ├── raw/                  # EMA-provided files (NOT committed, see Data)
│   └── processed/            # Derived features / intermediate files
├── src/
│   ├── data_loading.py       # Load/validate EMA datasets; merge Part 1 + Part 2 offer stacks
│   ├── features.py           # Feature engineering (timing-safe)
│   ├── model.py              # Price / clearing outcome estimation
│   ├── bidding.py            # Price-quantity bid construction per product
│   ├── constraints.py        # BESS power / energy / SOC handling
│   └── run.py                # Entry point: produces the submission workbook
├── notebooks/                # Exploration and validation
├── output/
│   └── BESS_Competition_Template.xlsx   # Final bidding schedules
└── docs/
    └── strategy.md           # Extended strategy write-up (optional)
```

## Setup

**Requirements:** Python 3.x (or R), plus the packages listed in `requirements.txt`.

```bash
git clone <repository-url>
cd <repository-name>

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Data

The datasets are provided by EMA across two emails and are **not** included in this repository.

| Email | Contents |
|-------|----------|
| Part 1 of 2 | First part of the training dataset, and the bidding submission template (`BESS_Competition_Template.xlsx`) |
| Part 2 of 2 | Remaining training dataset, and the one-month test dataset |

The delayed historical offer stack training data is split across both parts. **The Part 1 and Part 2 offer stack files must be combined to form the complete four-month training dataset** before developing and validating the algorithm. This is done in `src/data_loading.py`.

To run the code:

1. Confirm you have received both emails and all files.
2. Place the raw files from both emails in `data/raw/`, keeping the original filenames.
3. Place `BESS_Competition_Template.xlsx` in the location expected by `src/run.py`.

Data files are excluded from version control via `.gitignore`.

## Usage

```bash
# 1. (Optional) Train / calibrate on the four-month training set
python src/run.py --mode train

# 2. Generate bidding schedules for the one-month test period
python src/run.py --mode test --output output/BESS_Competition_Template.xlsx
```

> Adjust commands and arguments to match the implemented CLI.

The output is the completed Excel template containing price-quantity bids for Energy, Primary Reserve, Contingency Reserve and Regulation for every trading period in the test month.

## Strategy Description

> Fill in with your own approach. EMA asks for the methodology, key assumptions, treatment of BESS operating constraints, and the automation boundary.

### Methodology

*Describe how the algorithm works end to end, for example: how market conditions are analysed, how clearing prices or offer stack behaviour are estimated, how capacity is allocated across products, and how price-quantity bid curves are constructed.*

### Key Assumptions

- *Assumption 1*
- *Assumption 2*
- *Assumption 3*

### Validation

*Describe how the algorithm was validated on the training period (for example, a rolling or walk-forward backtest that respects the data availability rules below) and the metrics used.*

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

## Automation vs Human Intervention

*Clearly state which parts of the pipeline are fully automated and which, if any, need human judgement.*

| Stage | Automated? | Notes |
|-------|-----------|-------|
| Data loading and validation | Yes / No | |
| Feature engineering | Yes / No | |
| Model training / calibration | Yes / No | |
| Bid generation | Yes / No | |
| Parameter review / overrides | Yes / No | |

## Reproducibility

The submitted Excel bidding schedules can be reproduced by running the code in this repository. EMA may run and verify the code, and submissions that cannot be reproduced may be disqualified.

- Fixed random seeds are used where randomness is involved.
- Dependencies are pinned in `requirements.txt`.
- A single command regenerates the submission workbook from the raw data (see [Usage](#usage)).
- Runtime and environment: *state Python/R version, OS tested, approximate runtime.*

## Submission Checklist

- [ ] Part 1 and Part 2 offer stack data combined into the full four-month training set
- [ ] Executable code in Python or R, with instructions and dependencies
- [ ] Completed `BESS_Competition_Template.xlsx` covering the full one-month test period
- [ ] Bids for all four products: Energy, Primary Reserve, Contingency Reserve, Regulation
- [ ] Brief strategy description (methodology, assumptions, constraint handling, automation boundary)
- [ ] Excel output verified as reproducible from the submitted code
- [ ] No-lookahead rules (65-minute gate closure, 28-day offer stack delay) verified
- [ ] Emailed to `EMA_Energy_Storage@ema.gov.sg` by **11 December 2026, 23:59 SGT**

## Disclaimer

This project uses a hypothetical dataset provided by EMA solely for the purposes of the competition. Refer to EMA's competition paper for the prevailing terms and conditions.

## License

*Add a license of your choice (for example MIT), or note that the code is shared for competition purposes only.*
