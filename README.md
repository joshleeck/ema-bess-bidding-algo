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
8. [Rules EMA Hasn't Confirmed](#rules-ema-hasnt-confirmed)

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
│   └── strategies/                      # one notebook per strategy we try: write-up, results, learnings
│       ├── README.md                    # how strategies are compared, all their results, ideas to try next
│       └── 01_average_day.ipynb         # average-day plan, and don't charge when tight (was notebook 04)
├── src/
│   ├── rules.py              # unconfirmed hackathon rules in one place (toggleable)
│   ├── timing.py             # trading periods (48 a day, SGT), gate closure and 28-day delay
│   ├── battery.py            # BESS parameters, SOC arithmetic, and the reserves SOC can back
│   ├── bids.py               # the bid table: offer-rule checks, template layout
│   ├── data_loading.py       # read the EMA files and enforce timing cutoffs
│   ├── clearing.py           # clear our bids: at fixed prices, or by clearing the market again with them
│   ├── backtest.py           # backtest: check bids -> clear -> deliver within SOC -> revenue
│   ├── scorecard.py          # the standard tests every strategy is compared on
│   ├── projection.py         # November's market for scoring: offers, outages, net demand, requirements, prices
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

Until we choose the strategy to submit, each strategy we try is written up in the first cell of its notebook in [`notebooks/strategies/`](notebooks/strategies/README.md), next to its results and learnings.

### Methodology

*Describe how the algorithm works end to end, for example: how market conditions are analysed, how clearing prices or offer stack behaviour are estimated, how capacity is allocated across products, and how price-quantity bid curves are constructed.*

## Timing and No-Lookahead Compliance

The algorithm uses only information that would have been available at the time of each bidding decision. Use of future information may result in disqualification.

| Information | Rule applied |
|-------------|--------------|
| Pre-dispatch forecasts | Only forecasts available before **gate closure**, assumed to be **65 minutes before** the start of the trading period. Example: for a period starting 12:00 pm, only forecasts available by 10:55 am are used. |
| Historical offer stacks | Only offer stacks **published by gate closure**, by EMA's `assumed_publication_time_sgt` column (the period's start + 28 days 8 hours). Example: for the period starting 30 November 00:00 (gate closure 29 November 22:55), only offer stacks up to 1 November 14:30 are used. This is stricter than "28 calendar days after the trading date", which would allow all of 2 November. |

**Forecasts:** `load_forecasts()` in `src/data_loading.py` keeps only the latest forecast issued by gate closure for each period (tested in `tests/test_data_loading.py`). It never reads the training file's actual load and solar. It loads the Jul–Oct and November forecasts together, because November's tight level comes from how tight past shortages were forecast to be. `tests/test_bidding.py` also checks that a later forecast never changes an earlier bid, for any product.

**Offer stacks:** `available_stacks()` in `src/data_loading.py` enforces the 28-day delay rule (tested in `tests/test_data_loading.py`). By default it keeps only stacks published by gate closure; `stack_delay_mode` in `src/rules.py` can switch it to the trading-date rule (see "Rules EMA Hasn't Confirmed"). Our current strategy (`average_day_plan`) does not read offer stacks yet.

**Scoring November:** `src/projection.py` projects November's market (`project_market()`, notebook 06), so that bids can be scored there: at its prices without our bids, or by clearing the market again with them. The scorecard scores every strategy there (`src/scorecard.py`). It uses each period's latest forecast, issued 30 minutes before it (`load_forecasts(cutoff=pd.Timedelta(0))`), in place of the actual outcome. That's after gate closure, so it is for scoring only: the bidding code never uses it.

**External data:** The Call for Participation (§6) mentions external data, but EMA's Phase 1 dataset email (Part 1) requires participants to use *only* EMA-provided data. We follow the stricter email rule.

## BESS Operating Constraints

The hypothetical battery is **100 MW / 100 MWh**. Because dispatch and SOC are unknown at bidding time, the algorithm must account for them conservatively.

*Describe how the following are handled:*

- *Maximum charge and discharge power (100 MW)*
- *Energy capacity (100 MWh) and SOC limits*
- *Joint capacity allocation across Energy, Primary Reserve, Contingency Reserve and Regulation, avoiding commitments that cannot be delivered simultaneously*
- *Round-trip efficiency, if applicable*
- *SOC uncertainty, since SOC is determined by EMA's market simulation*

## Rules EMA Hasn't Confirmed

EMA's hackathon documents don't settle these rules—some come from the live Singapore Wholesale Electricity Market (SWEM) rules rather than the hackathon brief—so we don't know if EMA's simulator will enforce them. By default we follow the conservative option where breaking a rule could cost far more than following it.

All unconfirmed rule toggles live in one place: `Rules` / `DEFAULT` in `src/rules.py`. You can either edit defaults in `src/rules.py` or pass a modified copy (`rules=rules.DEFAULT.replace(...)`) to any function with a `rules` argument, such as `average_day_plan()`, `validate_bids()` and `backtest()`. In `backtest()` and `evaluate()`, `rules` only sets how the bids are checked and scored: a strategy takes its own (`partial(average_day_plan, rules=...)`).

| Rule | Where it comes from | Setting in `src/rules.py` | Default | To toggle / change |
|---|---|---|---|---|
| Reserves and regulation need SOC headroom behind them (enough stored energy to deliver, and room to charge for regulation) | RC386 (Appendix 6D, D.19A.1–4, effective 12 Aug 2025); Template *Assumptions* instead states 0 MWh activation | `reserve_headroom` | `True` | `False` |
| How the 15 % round-trip loss (85 % RTE) splits between charging and discharging (`even`, `all_on_charge`, `all_on_discharge`) | Call for Participation §3 & Template *Assumptions* give only the total 85 % RTE | `planning_split`, `evaluation_split` | `"all_on_discharge"`, `"even"` | Any key in `battery.EFFICIENCY_SPLITS` (planning for `"all_on_discharge"` stays within SOC & headroom limits under all 3 splits) |
| Highest and lowest offer prices for each product (Energy ±\$4,500, Primary \$4,250, Contingency \$3,250, Regulation \$300) | RC383 5.2B.3, Chapter 6 (5.3.4 & 5.4.5), [Appendix 6J (1 Jan 2026)](https://www.home.emcsg.com/-/media/Market-Administration/Market-Rules/01Jan2026/Clean/Appendix-6J-Price-Limits-and-Constraint-Violation-Penalties-1Jan26.pdf) J.1.7 & J.2 (`VoLL = $5,000`, `CDC = -$5,000`). Note: EMA's synthetic Regulation clearing prices reach \$1,200/MWh vs Appendix 6J's \$300 offer cap | `price_limits` | Appendix 6J caps | Set product cap to `float("inf")` (or EMA's cap); `schedule_bids()` automatically caps charging bid price to `price_limits["Energy"]` |
| Reserve/regulation MW in 1 decimal place (EMA's synthetic stacks use 3 decimals; the template doesn't say). Storage has no such rule for energy MW (Chapter 6's 5.2.5 is for other plants: 5.2.1), so `best_schedule()` rounds them to 6 decimals, which makes them reproducible | Chapter 6, 5.3.5 and 5.4.6 | `reserve_decimals` | `1` | `6` (only drops solver noise) or `None` (no check or rounding; a period's total can then pass 100 MW by under 0.000001 MW) |
| Charging only in Energy bands 1–5 and discharging only in bands 6–10 | RC383 Annex 1, 5.2B.2.4 (the template's *Bid Submission* example discharges in bands 1–3) | `rc383_energy_bands` | `True` | `False` (turns off band-range checks *and* switches generated discharge bids to start at band 1) |
| The 100 MW combined cap counts charging and discharging bands together | Strict reading of Template *Instructions* vs RC383 §3.1.2b (only one direction can clear) | `strict_power_cap` | `True` | `False` (still checks `max(charge, discharge) + reserves <= 100 MW`) |
| Prices in whole cents, and \$0.00 for any 0 MW band | RC383 5.2B.3.1 & 5.2B.4; Chapter 6, 5.3.4, 5.3.6, 5.4.5 & 5.4.7 | `whole_cent_prices`, `zero_mw_priced_zero` | `True`, `True` | `False` |
| No negative prices for reserve or regulation offers | Chapter 6, 5.3.4 and 5.4.5 | `non_negative_reserve_prices` | `True` | `False` |
| Offer stack 28-day delay: only stacks published by gate closure, by EMA's CSV column `assumed_publication_time_sgt` (`period_sgt + 28d 8h`), vs every stack up to trading date `D - 28` | Template *Instructions* (the column "indicates when the information is assumed to become available"; only stacks "published before their bidding decision" may be used) vs Email Part 1's example (bids for 30 Nov use stacks up to 2 Nov) | `stack_delay_mode` | `"publication_time"` | `"trading_date"` (less strict: for 30 Nov 00:00 it also uses 2 Nov stacks published after gate closure) |
| Whether EMA re-clears the market with our bids or evaluates at fixed prices | Call for Participation §10 ("simulating the market outcomes arising from the bids") | `clear` option of `backtest()` / `evaluate()` | `clear_price_taker` | `partial(clear_market, stacks=..., history=...)` |

**Additional notes on unconfirmed or out-of-scope SWEM rules:**
- **Template rules always apply:** turning off `rc383_energy_bands` or `strict_power_cap` never disables the template's core rules (ascending prices, discharging priced strictly above charging, and `max(charge, discharge) + reserves <= 100 MW`).
- **RC383 §3.2.2 (up to 200 MW reserves while charging, non-stacking primary/contingency under D.17.2.4A):** intentionally not used. Template *Instructions* explicitly caps combined Energy + Ancillary Services at 100 MW (matching its Period 1 example), and Notebook 03 confirms EMA's synthetic market engine sums all 4 products against each plant's `available_mw`.
- **Our battery's ramp rate (RC383 D.19.1.1A & D.19.1.2A):** not modelled. RC383 limits storage by ramp rates that EMA's template doesn't ask for, so neither our planning nor `clear_market` limits how fast our battery's energy changes. The synthetic plants' 42 % ramp share (`RAMP_SHARE`, notebook 03) was fitted to EMA's prices and doesn't apply to us.
- **SOC / headroom violation consequence (CFP §10 & §19, Template *Assumptions*, RC383 Table 2 S/N 4):** `settle()` clips undeliverable energy/reserves and counts breach periods without an extra financial penalty; EMA could penalise or disqualify breaches, so our strategies target 0 breaches under all 3 RTE splits.
- **Exact price-equality clearing & tie-breaking (RC383 §3.1.2c–d vs Annex 1 D.20A):** `clear_price_taker` follows RC383 §3.1.2c–d literally (strict `<` / `>`, no clearing on equality); `clear_market` solves the LP without D.20A pro-rata tie-breaking penalties.
- **Notebooks:** Notebooks 02 and 05, and sections 2–6 of strategy 01 (`notebooks/strategies/01_average_day.ipynb`), were written before RC386 headroom was added, so they pass `HEADROOM = False` explicitly. Every strategy's results table (`scorecard()` in `src/scorecard.py`) runs each test with and without it. Pass `rules=rules.DEFAULT.replace(...)` (or `headroom=True/False`, `split=...`) to compare configurations.

## Disclaimer

This project uses a hypothetical dataset provided by EMA solely for the purposes of the competition. Refer to EMA's competition paper for the prevailing terms and conditions.
