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
| | all regulation, for scale | 1,101,911 | 992,436 | 1,584 |
| [01](01_average_day.ipynb) | average-day plan | 1,402,648 | 1,265,376 | 0 |
| [01](01_average_day.ipynb) | average-day plan + tight rule | 1,402,648 | 1,265,376 | 0 |
| [02](02_price_for_shortages.ipynb) | average-day plan, reserves priced for shortages | 1,390,960 | 1,304,179 | 0 |
| [03](03_hold_reserves.ipynb) | hold reserves all month | 1,325,422 | 1,192,370 | 0 |
| [03](03_hold_reserves.ipynb) | hold reserves all month, priced for shortages under 116 MW | 1,322,562 | 1,237,068 | 0 |
| | perfect foresight, for scale (not an upper bound: its bids move the prices it planned with) | 1,345,162 | 1,235,641 | 0 |

Notebook 02 also scores 4–31 Oct, which has EMA's biggest event (12–13 Oct), cleared again with EMA's October offers: the average-day plan earns \$2,078,238, and with reserves priced for shortages \$2,148,210 (+\$70.0k). Notebook 03 scores it too: hold earns \$2,005,751, and hold priced for shortages \$2,086,437 (+\$8.2k on the plan).

We submit strategy 02 (`src/run.py`, since 8 Dec): it earns the most on 4–31 Oct and in projected November, though strategy 01 earns \$11.7k more over 1 Sep – 3 Oct.

The bids and the projected market use our net demand forecast ([notebook 10](../10_forecasting_net_demand.ipynb)), so November's numbers differ from earlier versions of this table, and so do strategy 02's. Since 7 Dec, the strategies also plan without room to charge (below), so every row but all regulation differs from earlier versions. The version that planned for it is in the git history (commit 11f2a00).

Before EMA's FAQ, this table also had tests at fixed prices, and with and without RC386's SOC limits on reserves. That version is in the git history (commit f2dd7c4).

**November with and without room to charge.** EMA hasn't said whether it checks that regulation has room to charge (RC386). Since 7 Dec, our strategies plan as if it doesn't (`regulation_room_to_charge` in `src/rules.py`, off by default), and the table above scores them that way: we submit without it. Planned for it, a strategy earns the same whether EMA checks it or not. Planned without it, it earns more if EMA doesn't check it, and much less if it does ([03](03_hold_reserves.ipynb), section 1):

| Notebook | Strategy | Planned with it | Without it, if EMA doesn't check | Without it, if EMA checks | Without it pays if the chance EMA checks is under |
|---|---|--:|--:|--:|--:|
| [01](01_average_day.ipynb) | average-day plan | 1,098,114 | 1,265,376 | 454,027 | 20.6 % |
| [02](02_price_for_shortages.ipynb) | average-day plan, reserves priced for shortages | 1,138,020 | 1,304,179 | 476,259 | 20.1 % |
| [03](03_hold_reserves.ipynb) | hold reserves all month, priced for shortages under 116 MW | 1,165,061 | 1,237,068 | 971,573 | 27.1 % |

The last column is the gain if EMA doesn't check, over that gain plus the loss if it does.

## Ideas to try next

Collected from the notebooks' last sections, most promising first. Each links to the evidence. Cross one out when a notebook tries it.

1. Fix or drop the tight rule. The tight rule leaves the battery low for the rest of the month ([01](01_average_day.ipynb), sections 2–3). Strategy 02 needs the same fix: keep the plan's charging out of the periods it prices, and plan the energy again around them. On 13 Oct, charging there cost \$23.5k ([02](02_price_for_shortages.ipynb), sections 1 and 3). Hold ([03](03_hold_reserves.ipynb)) avoids both problems by trading no energy after its first period, but without room to charge it earns less than the plan.
2. ~~Choose strategy 02's threshold again, for our net demand forecast~~ Tried in [03](03_hold_reserves.ipynb): the same break-even rule on Jul–Aug gives 116 MW, which earns \$9.7k more than 150 MW over 1 Sep – 3 Oct, and \$5.9k more in projected November ([02](02_price_for_shortages.ipynb), section 2; [03](03_hold_reserves.ipynb), section 1). Without room to charge, a false alarm costs about \$1.4k, not \$1.3k, and the rule gives 112 MW, which prices the same November periods.
3. Sell what's left at the end of November: hold ends the month at 59.23 MWh, which EMA doesn't pay for ([03](03_hold_reserves.ipynb), section 3). The average-day plan already sells it, in its last period.
4. Score the 19–20 Nov event over net demand scenarios. Pricing for shortages gains on the MW short below our 100 MW, and the projected market takes one forecast as November's net demand: with ours in place of EMA's, strategy 02's November gain went from +\$9.7k to +\$39.9k, when we still planned for room to charge ([02](02_price_for_shortages.ipynb), section 3).
5. Add 4–31 Oct to the scorecard: it is the only window with a big event that can be cleared again with EMA's offers ([02](02_price_for_shortages.ipynb), section 3).
6. Forecast each day separately, from tightness and the 19-day event pattern ([01](01_average_day.ipynb), section 3).
7. Sell into the 550 MW events' shortages ([01](01_average_day.ipynb), section 3). The plan already holds 95 MWh from 05:00 until it sells in the evening, but it sells at the same time every day. On 19 Nov, its 18:00 sale fell in a shortage that strategy 02 priced, and sold at the shortage price ([02](02_price_for_shortages.ipynb), sections 1 and 3). On hold, it would be a discharge offer priced to clear only when the market is very tight, with the reserves after it backed whether or not it clears ([03](03_hold_reserves.ipynb), section 3).

## Adding a strategy

1. Write it in `src/` as a function `strategy(history, periods, ...)` that returns a bid table, like `average_day_plan()` in `src/bidding.py`. Reuse `best_schedule()` and `schedule_bids()` (`src/planning.py`) where they fit.
2. Start the next notebook here with the same three parts. Call `scorecard()` as notebook 01 does, with November's market projected (`project_market()` in `src/projection.py`), and include the best strategy so far, so that both are scored by the same code.
3. Add its rows to both tables above (for the second, also plan it with room to charge, as notebook 03 does), and its ideas to the list.
