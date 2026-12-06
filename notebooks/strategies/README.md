# Strategies

One notebook per bidding strategy we try, numbered in the order we tried them. Each notebook has three parts:

1. **Write-up** (first cell): the strategy, its methodology and key assumptions, how it treats the BESS operating constraints, and what is automated and what still needs a person. EMA asks for these in the submission's strategy description.
2. **Results** (section 1): `scorecard()` in `src/scorecard.py` runs the same tests for every strategy, so that their results can be compared (table below).
3. **Learnings and ideas to try next** (last section).

## Results

Total revenue (\$), with each strategy's bids scored as EMA scores them: the market is cleared again with our bids in it ([notebook 05](../05_reclearing_m3.ipynb)), within EMA's limits (EMA's FAQ, Dec 2026). In two windows:
- **1 Sep – 3 Oct** (33 days), after seeing Jul–Aug. The window ends where the training offer stacks end.
- **November,** the month EMA scores, after seeing Jul–Oct (30 days). EMA keeps November's outcomes, so its market is projected ([notebook 06](../06_projecting_november.ipynb)).

The tests cover different days, so compare rows within a column. When a notebook is run again, update its rows.

| Notebook | Strategy | 1 Sep – 3 Oct | November (projected) | Most SOC breach periods in a test |
|---|---|--:|--:|--:|
| | all regulation, for scale | 1,101,911 | 992,261 | 1,584 |
| [01](01_average_day.ipynb) | average-day plan | 1,202,229 | 1,097,868 | 0 |
| [01](01_average_day.ipynb) | average-day plan + tight rule | 1,202,229 | 1,097,868 | 0 |
| [02](02_price_for_shortages.ipynb) | average-day plan, reserves priced for shortages | 1,185,097 | 1,107,608 | 0 |
| | perfect foresight, for scale (not an upper bound: its bids move the prices it planned with) | 1,192,234 | 1,061,010 | 0 |

Notebook 02 also scores 4–31 Oct, which has EMA's biggest event (12–13 Oct), cleared again with EMA's October offers: the average-day plan earns \$1,910,434, and with reserves priced for shortages \$1,972,575 (+\$62.1k).

Before EMA's FAQ, this table also had tests at fixed prices, and with and without RC386's SOC limits on reserves. That version is in the git history (commit f2dd7c4).

## Ideas to try next

Collected from the notebooks' last sections, most promising first. Each links to the evidence. Cross one out when a notebook tries it.

1. Fix or drop the tight rule: it leaves the battery low for the rest of the month ([01](01_average_day.ipynb), sections 2–3). Strategy 02 needs the same fix: keep the plan's energy out of the periods it prices, and plan the energy again around them. On 13 Oct, charging and selling there cost \$11.9k ([02](02_price_for_shortages.ipynb), sections 1 and 3).
2. Score the 19–20 Nov event over net demand scenarios. Pricing for shortages gains on the MW short below our 100 MW, and the projected market takes one forecast as November's net demand ([02](02_price_for_shortages.ipynb), section 3).
3. Add 4–31 Oct to the scorecard: it is the only window with a big event that can be cleared again with EMA's offers ([02](02_price_for_shortages.ipynb), section 3).
4. Forecast each day separately, from tightness and the 19-day event pattern ([01](01_average_day.ipynb), section 3).
5. Start 550 MW events with energy to sell ([01](01_average_day.ipynb), section 3). Strategy 02 found no need to charge up for its reserves, and selling at \$0.00 into a small shortage ends it, so this now competes with pricing reserves for shortages ([02](02_price_for_shortages.ipynb), section 3).

## Adding a strategy

1. Write it in `src/` as a function `strategy(history, periods, ...)` that returns a bid table, like `average_day_plan()` in `src/bidding.py`. Reuse `best_schedule()` and `schedule_bids()` (`src/planning.py`) where they fit.
2. Start the next notebook here with the same three parts. Call `scorecard()` as notebook 01 does, with November's market projected (`project_market()` in `src/projection.py`), and include the best strategy so far, so that both are scored by the same code.
3. Add its rows to both tables above, and its ideas to the list.
