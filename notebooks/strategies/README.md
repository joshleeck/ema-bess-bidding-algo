# Strategies

One notebook per bidding strategy we try, numbered in the order we tried them. Each notebook has three parts:

1. **Write-up** (first cell): the strategy, its methodology and key assumptions, how it treats the BESS operating constraints, and what is automated and what still needs a person. EMA asks for these in the submission's strategy description.
2. **Results** (section 1): `scorecard()` in `src/scorecard.py` runs the same tests for every strategy, so that their results can be compared (table below).
3. **Learnings and ideas to try next** (last section).

## Results

Total revenue (\$). Every strategy is scored with all the round-trip loss on discharge:
- **Fixed prices:** as if our bids don't move prices.
- **Re-cleared:** with the market cleared again with our bids in it ([notebook 05](../05_reclearing_m3.ipynb)).
- **RC386:** with RC386's SOC limits on reserves, which EMA hasn't confirmed.

In two windows:
- **Sep–Oct,** after seeing Jul–Aug: at fixed prices over Sep–Oct (61 days), and re-cleared over 1 Sep – 3 Oct (33 days), where the training offer stacks end.
- **November,** the month EMA scores, after seeing Jul–Oct (30 days). EMA keeps November's outcomes, so its market is projected ([notebook 06](../06_projecting_november.ipynb)). Its fixed prices are the projected ones, without our bids.

The tests cover different days, so compare rows within a column. The last column counts every test, November's too. When a notebook is run again, update its rows.

**Sep–Oct**

| Notebook | Strategy | Fixed prices | Fixed, RC386 | Re-cleared | Re-cleared, RC386 | Most SOC breach periods in a test |
|---|---|--:|--:|--:|--:|--:|
| | all regulation, for scale | 3,755,757 | 2,873,154 | 1,327,989 | 1,015,912 | 2,928 |
| [01](01_average_day.ipynb) | average-day plan (ignores RC386) | 3,884,682 | 482,937 | 1,408,795 | 187,954 | 2,806 |
| [01](01_average_day.ipynb) | average-day plan + tight rule (ignores RC386) | 4,002,029 | 557,982 | 1,408,795 | 187,954 | 2,808 |
| [01](01_average_day.ipynb) | average-day plan (plans for RC386) | 3,469,080 | 3,469,080 | 1,200,542 | 1,200,542 | 0 |
| [01](01_average_day.ipynb) | average-day plan + tight rule (plans for RC386) | 3,433,118 | 3,433,118 | 1,200,542 | 1,200,542 | 0 |
| | perfect foresight, for scale (an upper bound only at fixed prices) | 4,183,926 | 3,634,747 | 1,470,836 | 1,162,837 | 0 |

**November (projected)**

| Notebook | Strategy | Fixed prices | Fixed, RC386 | Re-cleared | Re-cleared, RC386 |
|---|---|--:|--:|--:|--:|
| | all regulation, for scale | 1,331,187 | 1,018,358 | 1,195,843 | 914,820 |
| [01](01_average_day.ipynb) | average-day plan (ignores RC386) | 1,440,808 | 285,941 | 1,281,502 | 185,604 |
| [01](01_average_day.ipynb) | average-day plan + tight rule (ignores RC386) | 1,440,808 | 285,941 | 1,281,502 | 185,604 |
| [01](01_average_day.ipynb) | average-day plan (plans for RC386) | 1,210,136 | 1,210,136 | 1,081,546 | 1,081,546 |
| [01](01_average_day.ipynb) | average-day plan + tight rule (plans for RC386) | 1,210,136 | 1,210,136 | 1,081,546 | 1,081,546 |
| | perfect foresight, for scale (an upper bound only at fixed prices) | 1,552,450 | 1,292,465 | 1,307,015 | 1,007,676 |

## Ideas to try next

Collected from the notebooks' last sections, most promising first. Each links to the evidence. Cross one out when a notebook tries it.

1. Start 550 MW events full ([01](01_average_day.ipynb), section 7).
2. Skip trades that won't pay: expensive nights other than 550 MW days, and the second day of an event ([01](01_average_day.ipynb), section 7).
3. Forecast each day separately, from tightness and the 19-day event pattern ([01](01_average_day.ipynb), section 7).
4. Spread the charging over more periods, so that our buying doesn't push the price up a step when the market is cleared again ([01](01_average_day.ipynb), section 7).
5. Study the plan for RC386: when it trades, what it holds, and why the tight rule loses money with it ([01](01_average_day.ipynb), section 7).
6. Choose better selling times ([01](01_average_day.ipynb), section 7).

## Adding a strategy

1. Write it in `src/` as a function `strategy(history, periods, ...)` that returns a bid table, like `average_day_plan()` in `src/bidding.py`. Reuse `best_schedule()` and `schedule_bids()` (`src/planning.py`) where they fit.
2. Start the next notebook here with the same three parts. Call `scorecard()` as notebook 01 does, with November's market projected (`project_market()` in `src/projection.py`), and include the best strategy so far, so that both are scored by the same code.
3. Add its rows to both tables above, and its ideas to the list.
