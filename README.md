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
8. [Rules EMA Has Confirmed](#rules-ema-has-confirmed)
9. [Rules EMA Hasn't Confirmed](#rules-ema-hasnt-confirmed)
10. [Submission](#submission)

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
│   ├── 05_reclearing_m3.ipynb           # strategies when our bids can move prices
│   ├── 06_projecting_november.ipynb     # projecting November's market, to backtest on it
│   ├── 07_scarcity_signals_and_bidding_backtest.ipynb  # scarcity signals and gate-closure backtest
│   ├── 08_augmenting_average_day_strategy.ipynb  # better price expectations and SOC use for the average-day plan
│   ├── 09_outage_generator.ipynb        # reverse-engineering and projecting the outage generator
│   ├── 10_forecasting_net_demand.ipynb  # EMA's net demand generator, and the best forecast bids can make of it
│   └── strategies/                      # one notebook per strategy we try: write-up, results, learnings
│       ├── README.md                    # how strategies are compared, all their results, ideas to try next
│       ├── 01_average_day.ipynb         # average-day plan, and don't charge when tight (was notebook 04)
│       ├── 02_price_for_shortages.ipynb # the same plan, with reserves priced for shortages (outage clocks)
│       └── 03_hold_reserves.ipynb       # hold reserves at one SOC all month, priced for shortages as in 02
├── src/
│   ├── rules.py              # unconfirmed hackathon rules in one place (toggleable)
│   ├── timing.py             # trading periods (48 a day, SGT), gate closure and 28-day delay
│   ├── battery.py            # BESS parameters, SOC arithmetic, and the reserves SOC can back
│   ├── bids.py               # the bid table: offer-rule checks, template layout
│   ├── data_loading.py       # read the EMA files and enforce timing cutoffs
│   ├── outages.py            # extract, fit and project generator outages (timing-safe)
│   ├── clearing.py           # clear our bids: at fixed prices, or by clearing the market again with them
│   ├── backtest.py           # backtest: check bids -> clear -> deliver within the battery's limits -> revenue
│   ├── scorecard.py          # the standard tests every strategy is compared on
│   ├── projection.py         # November's market for scoring (bids use only its requirement clock)
│   ├── planning.py           # best schedule for given prices; turn a schedule into bids
│   ├── reference_strategies.py  # simple strategies and the perfect-foresight upper bound
│   ├── bidding.py            # our bidding strategies: average-day plan, hold, and reserves priced for shortages
│   ├── plotting.py           # chart style for the notebooks
│   ├── features.py           # (planned) feature engineering (timing-safe)
│   ├── model.py              # (planned) price / clearing outcome estimation
│   └── run.py                # generate and validate the submission workbook
├── tests/                    # unit tests on hand-worked examples, including RC383's
├── output/
│   └── BESS_Competition_Template_Average_Day_Plan.xlsx   # generated bidding schedules
└── docs/
    └── strategy.md           # submission strategy, assumptions and automation boundary
```

## Setup

Use Python 3.12 (specified in `.python-version`) and install the exact package versions pinned in `requirements.txt`. Run the commands below from the repository root. The standard-library virtual environment workflow does not require `uv`.

### Windows (PowerShell)

```powershell
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If the `py` launcher is unavailable, install Python 3.12 and use `python` in its place.

### macOS / Linux

```bash
python3.12 --version
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

### Competition data

Obtain the three EMA dataset archives through the authorized competition materials; they are not included in this repository. Put the archives in `data/raw/` and extract each one into that same directory, preserving the folder names inside the archives. The `data/raw/` directory is git-ignored. See [Data](#data) for archive contents and the filenames expected by the loaders. The workbook template is `data/BESS_Competition_Template.xlsx`.

On Windows, extract each archive by right-clicking it in File Explorer and choosing **Extract All...**, with `data\raw` as the destination. Or use PowerShell from the repository root:

```powershell
Expand-Archive -LiteralPath 'data\raw\(Part 1) Phase_1_Competition_Training_Datasets.zip' -DestinationPath 'data\raw'
Expand-Archive -LiteralPath 'data\raw\(Part 2) Phase_1_Competition_Training_Datasets.zip' -DestinationPath 'data\raw'
Expand-Archive -LiteralPath 'data\raw\Phase_1_Competition_Test_Dataset.zip' -DestinationPath 'data\raw'
```

On macOS/Linux, with `unzip` installed, run these from the repository root:

```bash
unzip 'data/raw/(Part 1) Phase_1_Competition_Training_Datasets.zip' -d data/raw
unzip 'data/raw/(Part 2) Phase_1_Competition_Training_Datasets.zip' -d data/raw
unzip data/raw/Phase_1_Competition_Test_Dataset.zip -d data/raw
```

For the submission workbook generator, the Part 1 training archive, the test archive, and the template must be present. The Part 2 archive is needed for the complete training offer-stack dataset used in exploratory analysis; having all three archives also supports the full test suite and notebooks.

### Run the project

From the repository root, run the tests and generate the default November schedule with the virtual-environment Python:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m src.run
```

On macOS/Linux, use `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`. The generator writes `output/BESS_Competition_Template_Average_Day_Plan.xlsx` and leaves the supplied template unchanged. Run `.\.venv\Scripts\python.exe -m src.run --help` (Windows) or `.venv/bin/python -m src.run --help` (macOS/Linux) to see options for specifying another template or output path.

For notebooks, select the `.venv` Python interpreter/kernel in VS Code or Jupyter; `ipykernel` is included in `requirements.txt`.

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

The submission uses strategy 02 (`price_for_shortages()` in `src/bidding.py`, [notebook strategies/02](notebooks/strategies/02_price_for_shortages.ipynb)): the average-day plan (`average_day_plan()`, without its optional tight-market rule), with its reserves priced for shortages. It estimates each product's price from the historical median for the same half-hour of the day, then jointly optimizes energy and reserve quantities over the submission horizon. Where a half-hour's projected capacity margin is under 150 MW, it offers that half-hour's reserves at $749.99/MWh, just under the lowest shortfall price, instead of $0/MWh. The full methodology, assumptions, operating constraints and automation boundary are documented in [`docs/strategy.md`](docs/strategy.md).

### Methodology

The linear program maximizes scheduled revenue at those historical median prices while respecting modeled SOC, power and reserve-backing limits. The resulting schedule is converted into one price band per active product: charging at $4,500/MWh, and discharging and reserves at $0/MWh, except the reserves priced for shortages. Each half-hour's margin is projected from what was published by its gate closure: its own net demand forecasts (`bid_forecasts()`), the outages predicted by schedules fitted on the published offer stacks (`project_outage_mw()`), and the reserve requirements' clock (`reserve_requirements()`); see Timing and No-Lookahead Compliance below. In November, 11 half-hours are priced, all on 19 November. Projected prices and market outcomes only score strategies; they are never inputs to the bids.

## Timing and No-Lookahead Compliance

The algorithm uses only information that would have been available at the time of each bidding decision. Use of future information may result in disqualification.

| Information | Rule applied |
|-------------|--------------|
| Pre-dispatch forecasts | Only forecasts available before **gate closure**, assumed to be **65 minutes before** the start of the trading period. Example: for a period starting 12:00 pm, only forecasts available by 10:55 am are used. |
| Historical offer stacks | Only offer stacks **published by gate closure**. EMA's email: a stack is published exactly 28 days after its period starts (ignore the `assumed_publication_time_sgt` column). Example: for the period starting 30 November 00:00 (gate closure 29 November 22:55), only offer stacks up to 1 November 22:30 are used. |
| Clearing prices and system data (Jul–Oct) | Only prices **published by gate closure**. EMA doesn't say when a period's prices are published: we take it to be when the period ends. Example: for the period starting 1 November 00:00 (gate closure 31 October 22:55), only prices up to the 31 October 22:00 period are used. |

**Forecasts:** bids take theirs from `bid_forecasts()` in `src/data_loading.py`: for each period, the average of its own 2 and 3 hour forecasts, both issued by gate closure (`load_forecasts()`, tested in `tests/test_data_loading.py`). Neither reads the training file's actual load and solar. Bids take net demand to be the load forecast less the solar we expect (`expected_net_demand()`): a half-sine that needs only the time of day (`solar_shape_mw()`), whose peak was fitted on the Jul–Aug actual solar (notebook 10). `bid_forecasts()` loads the Jul–Oct and November forecasts together, because November's tight level comes from how tight past shortages were forecast to be. `tests/test_bidding.py` also checks that a later forecast never changes an earlier bid, for any product.

**Offer stacks:** `available_stacks()` in `src/data_loading.py` keeps only the stacks published by gate closure (tested in `tests/test_data_loading.py`). Part 1 labels its stacks for 3–30 Jun 8 hours late. EMA's email confirms that their period numbers are right, so `load_stacks()` moves them back. Strategy 02 (`price_for_shortages()` in `src/bidding.py`) reads only the stacks published by gate closure for its first period, to fit the outage clocks (`published_schedule()` in `src/outages.py`, tested in `tests/test_outages.py`).

**Outages:** `project_outage_mw()` in `src/outages.py` gives a bid the MW out it can know by gate closure (notebook 09, section 5). It adds two things:
- the forced and planned outages, from rules fitted on the 1 Jul – 31 Aug stacks (`fit_outage_schedule()`), all published by 28 Sep. Fitted again on every stack published by November's first gate closure, the rules come out the same;
- any derating already under way, from the latest forecast issued by the period's gate closure, 1.5 hours before it.

`tests/test_outages.py` checks that a later forecast never changes a projection, and notebook 09 projects each November period again from only what was published by its own gate closure. Strategy 02 uses it to project each period's capacity margin (`projected_margin_mw()` in `src/bidding.py`). `tests/test_bidding.py` checks that a forecast issued after a period's gate closure never changes that period's bids, and notebook strategies/02 projects each November period's margin again from only what was published by its own gate closure.

**Prices:** `available_prices()` in `src/data_loading.py` keeps only the prices published by gate closure for the first period bid for (tested in `tests/test_data_loading.py`). `split_window()` in `src/backtest.py` gives a strategy only those, so every backtest and scorecard test does too (tested in `tests/test_backtest.py`). That leaves out the last 3 periods before the window. No bid in our notebooks changes, so their results stand.

**Scoring November:** `src/projection.py` projects November's market (`project_market()`, notebook 06), so that bids can be scored there by clearing the market again with them, as EMA does (FAQ 3). The scorecard scores every strategy there (`src/scorecard.py`). Its net demand is each period's latest load forecast, issued 30 minutes before it (`load_forecasts(cutoff=pd.Timedelta(0))`), less the solar we expect (`expected_net_demand()`), in place of the actual outcome. That's after gate closure, so it is for scoring only: the bidding code never uses it. Bids use only the requirements' clock (`reserve_requirements()`), which needs nothing but the time.

**External data:** The Call for Participation (§6) mentions external data, but EMA's Phase 1 dataset email (Part 1) requires participants to use *only* EMA-provided data. We follow the stricter email rule.

## BESS Operating Constraints

The hypothetical battery is **100 MW / 100 MWh**. Because dispatch and SOC are unknown at bidding time, the algorithm must account for them conservatively.

The plan starts at 50 MWh, carries SOC between all half-hour periods without a daily reset, and keeps SOC between 5 and 95 MWh. It uses 85% round-trip efficiency split evenly between charging and discharging. Energy and reserve commitments are optimized together: discharge and reserves share the 100 MW limit, while charging is represented as negative MW under EMA's convention; reserve quantities must also be backed by SOC for the full period. By default, the plan doesn't leave room below 95 MWh for regulation to be called downwards: EMA hasn't confirmed that rule, and we submit without it ([Rules EMA Hasn't Confirmed](#rules-ema-hasnt-confirmed)). Reserve activation itself is assumed to be zero, as in the competition's simplified evaluation.

The optimizer plans SOC from the assumed initial condition and modeled dispatch; it cannot observe or correct for EMA's actual dispatch or SOC during the submission window. This uncertainty and the rules that EMA has not confirmed require human review; see [`docs/strategy.md`](docs/strategy.md).

## Rules EMA Has Confirmed

EMA's Phase 1 FAQ and its timestamp email (Dec 2026) settled these. The code follows them, with no setting to change.

| Rule | Source | In the code |
|---|---|---|
| EMA clears the market again with each participant's bids in it, one participant at a time | FAQ 3 | `clear_market()` in `src/clearing.py`; every scorecard test |
| Revenue in each period = price × MW × 0.5 h, for every product; charging is a cost | FAQ 4 | `settle()` in `src/backtest.py` |
| SOC starts at 50 % (1 Nov, period 1) and carries over, never reset. No feedback while bidding | FAQ 5–6 | `battery.SOC_START_MWH`, `battery.run()` |
| The 85 % round-trip loss is split evenly: about 92.20 % on charge and on discharge | FAQ 7 | `battery.CHARGE_EFFICIENCY`, `battery.DISCHARGE_EFFICIENCY` |
| The SOC above 5 % must be able to deliver all the reserves, and any discharging, for the whole half hour. At 10 % SOC, that's 10 MW before the loss, 9.22 MW after | FAQ 8 | `battery.reserve_limits()`: planned for in `best_schedule()`, checked in `settle()` |
| MW that don't fit within the battery's limits are cut back, not penalised, and revenue is paid on what's left | FAQ 9 | `settle()`, which counts each such period as an SOC breach |
| No limit on cycles | FAQ 10 | |
| Energy, with charging negative, plus all three reserves must fit within 100 MW. Each direction of energy can offer up to 100 MW, and the battery only charges or discharges in a period, not both | FAQ 11–12 | `validate_bids()` in `src/bids.py`, `best_schedule()` in `src/planning.py`, `battery.backed_share()` |
| Primary and contingency are counted separately | FAQ 13 | the 100 MW and SOC limits add up all three reserves |
| Offer prices from \$0 to \$4,500/MWh, inclusive, in every product | FAQ 14 | `MIN_PRICE`, `MAX_PRICE` in `src/bids.py`. We bid to charge at \$4,500 and offer the rest at \$0.00, so every bid clears |
| Bands are filled from band 1, with prices rising, and charging priced below discharging (no bands 1–5 / 6–10 split). A charging offer clears only if its price is above the clearing price, and a discharging offer only if below | FAQ 16 | `validate_bids()`; `schedule_bids()` bids each product in band 1; `clear_price_taker()` |
| Forecasts and other information only if published by gate closure, 65 min before the period | FAQ 17 | `timing.GATE_CLOSURE`, `load_forecasts()`, `bid_forecasts()`, `available_prices()`, `project_outage_mw()` ([Timing and No-Lookahead Compliance](#timing-and-no-lookahead-compliance)) |
| Offer stacks: published exactly 28 days after their period starts. Part 1's period numbers are right | Timestamp email | `available_stacks()`, `load_stacks()` |

## Rules EMA Hasn't Confirmed

These come from the live Singapore Wholesale Electricity Market (SWEM) rules, which EMA hasn't said it applies. By default we follow the conservative option where breaking a rule could cost far more than following it, except room to charge, which we submit without (our choice, 7 Dec 2026).

All of them live in one place: `Rules` / `DEFAULT` in `src/rules.py`. You can either edit the defaults there or pass a modified copy (`rules=rules.DEFAULT.replace(...)`) to any function with a `rules` argument, such as `average_day_plan()`, `validate_bids()` and `backtest()`. In `backtest()`, `evaluate()` and `scorecard()`, `rules` sets how the bids are checked and scored: a strategy takes its own (`partial(average_day_plan, rules=...)`).

| Rule | Where it comes from | Setting in `src/rules.py` | Default | To change |
|---|---|---|---|---|
| Regulation can be called downwards, so it needs room below SOC max to charge for the whole period: a full battery can't hold regulation. We plan without it. In projected November, the plan then earns \$1.27M if EMA doesn't check it, but \$0.45M if it does. Planned with it, the plan would earn \$1.10M either way (notebook 06, section 6). So planning without it pays if the chance that EMA checks it is under about 21 %. Strategies 01–03 both ways: [notebooks/strategies](notebooks/strategies/README.md) | RC386 (Appendix 6D, D.19A.4, effective 12 Aug 2025). EMA's FAQ 8 mentions only the 5 % minimum | `regulation_room_to_charge` | `False` | `True` |
| Reserve/regulation MW in 1 decimal place (EMA's synthetic stacks use 3 decimals; the template doesn't say). Storage has no such rule for energy MW (Chapter 6's 5.2.5 is for other plants: 5.2.1), so `best_schedule()` rounds them to 6 decimals, which makes them reproducible | Chapter 6, 5.3.5 and 5.4.6 | `reserve_decimals` | `1` | `6` (only drops solver noise) or `None` (no check or rounding; a period's total can then pass 100 MW by under 0.000001 MW) |
| Prices in whole cents, and \$0.00 for any 0 MW band | RC383 5.2B.3.1 & 5.2B.4; Chapter 6, 5.3.4, 5.3.6, 5.4.5 & 5.4.7 | `whole_cent_prices`, `zero_mw_priced_zero` | `True`, `True` | `False` |

**Our readings, where EMA's FAQ leaves room** (not settings: the code follows them):
- **Charging gives the reserves no SOC credit (FAQ 8).** FAQ 8 counts "Energy (discharging)" with the reserves, and doesn't say whether charging adds to what SOC can back. We read it strictly: the SOC at the start of the period must back all the reserves, and so must the SOC at the end, which also covers any discharging (`battery.reserve_limits()`). It's the safest reading: a plan that meets it meets the looser ones too. Under it, FAQ 12's example of charging 60 MW with 160 MW of reserves can't be held in full: charging 60 MW needs SOC of 67.3 MWh or less, which backs at most 115 MW.
- **When a period's prices are published (FAQ 17).** FAQ 17 allows "other market information published at or before" gate closure, but doesn't say when a clearing price is published. We take it to be when its period ends, the later of the two natural readings (`available_prices()`). So bids for 00:00 see prices up to the 22:00 period the day before.
- **A forecast's MW out can be used for another period's bid (FAQ 17).** Each forecast's `known_outage_mw_at_issue` is the MW out when it was issued, whichever period the forecast is for. FAQ 17 allows forecasts "and other market information published at or before" gate closure. So a bid uses the MW out from the latest forecast issued by then, 1.5 hours before its period, although that forecast is for a later period (`project_outage_mw()`).
- **What gets cut, and in what order (FAQ 9).** Energy is cut first, as far as SOC requires. Then all three reserves are cut by the same share, until they fit within 100 MW with the energy delivered, and SOC backs them (`settle()`). Cuts come after clearing, so they don't move prices. Our strategy plans within these limits, so in our tests none of its MW are cut.
- **The 100 MW check on offers (FAQ 11–12).** If a period offers to charge, its reserves can reach 100 MW plus the charging offered. Otherwise they share 100 MW with the discharging offered. FAQ 12's example offer (−60 and +60 MW, with 160 MW of reserves) passes (`validate_bids()`).
- **Ties at the clearing price (FAQ 16 covers energy only).** `clear_price_taker` clears a reserve offer only if it's priced below the clearing price, as for discharging. `clear_market` solves the clearing's linear program, so a band priced exactly at the clearing price can clear in part (it doesn't use RC383's pro-rata tie-breaking, Annex 1 D.20A). The average-day plan bids only at \$0.00 and \$4,500, so for it this matters only when a clearing price is exactly one of those. Strategy 02 also offers reserves at \$749.99. When the market is short by less than that offer, ours is the marginal offer: it sets the price at \$749.99 and clears in part, on the MW short.
- **Our battery's ramp rate (RC383 D.19.1.1A & D.19.1.2A):** not modelled. RC383 limits storage by ramp rates that EMA's template doesn't ask for, so neither our planning nor `clear_market` limits how fast our battery's energy changes. The synthetic plants' 42 % ramp share (`RAMP_SHARE`, notebook 03) was fitted to EMA's prices and doesn't apply to us.

**Notebooks:** 02, 05, 06 and strategy 01 were run again under EMA's rules, and their findings rewritten. 01 and 03, whose outputs didn't change, have "Update" notes where the FAQ answered their questions. The versions from before the FAQ are in the git history (commit f2dd7c4). On 7 Dec, when we chose to submit without room to charge, 02, 05–08 and strategies 01–03 were run again without it, and their findings rewritten. The versions that planned for it are at commit 11f2a00.

## Submission

With the EMA datasets installed as described above, run `python -m src.run` to create `output/BESS_Competition_Template_Average_Day_Plan.xlsx`. This keeps the original template unchanged and populates all November date/period/product rows. Review the generated workbook and strategy assumptions before submitting. Creating the bidding schedule is automated; the final review, registered-email ZIP naming (replace `@` with `_`), upload and competition sign-off remain manual.

EMA's email gives the ZIP naming pattern `emailaddress_email.com_Phase1submission.zip`; the participant must use their own registered email address.

## Disclaimer

This project uses a hypothetical dataset provided by EMA solely for the purposes of the competition. Refer to EMA's competition paper for the prevailing terms and conditions.
