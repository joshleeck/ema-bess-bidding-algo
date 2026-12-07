# BESS Bidding Strategy — Phase 1 Submission

## Strategy and scope

The proposed schedule uses an average-day strategy for the 1–30 November 2026 test period. It estimates typical prices from the July–October training data and optimizes the battery's energy and ancillary-service quantities across the full month. The strategy does not use a scarcity trigger, forecast net demand, forecast outages, or projected generator offer stacks to change its bids.

The schedule is generated offline in a copy of EMA's competition workbook. The supplied template is not overwritten, and EMA-calculated outcome fields are not completed by the generator. Generating the workbook does not submit bids to EMA.

## Methodology

1. **Select eligible historical prices.** The calculation uses training clearing prices assumed to have been published by gate closure for the first submission period. The same historical information set is used to plan the whole month.
2. **Estimate period prices.** For Energy, Primary Reserve, Contingency Reserve, and Regulation, the estimated price for each half-hour is the historical median for the corresponding half-hour of the day. The median reduces the influence of occasional extreme prices. It represents a typical-price estimate, not a forecast of scarcity or a guarantee of the clearing price.
3. **Optimize the schedule jointly.** A linear program selects charging, discharging, reserve quantities, and the state of charge (SOC) for every half-hour in the contiguous submission period. It maximizes modeled revenue at the estimated prices, applying the 0.5-hour settlement duration and the operating constraints below. SOC carries forward continuously; it is not reset each day.
4. **Prepare the workbook.** Active offers are placed in the first price/quantity band. Charging is represented as negative Energy MW and offered at $4,500/MWh; discharging and ancillary-service capacity are offered at $0/MWh. Inactive products have no offer bands. The completed schedule has one row for each date, trading period, and product; the other workbook sheets are retained.

## BESS operating constraints

The schedule models a 100 MW / 100 MWh battery, starting at 50 MWh SOC. SOC is constrained between 5 and 95 MWh throughout the schedule. The assumed 85% round-trip efficiency is split evenly between charging and discharging, giving approximately 92.20% efficiency in each direction. SOC changes account for each 30-minute trading period.

Discharging and reserve commitments are jointly constrained by the 100 MW limit and must be supported by sufficient SOC for a full half-hour. Charging is not counted as SOC backing for reserve commitments. The model does not leave room below maximum SOC for possible downward Regulation activation: EMA's FAQ 8 requires only that reserves be backed by the SOC above the 5% minimum. The schedule does not permit simultaneous charging and discharging in a period, and reserve quantities are rounded down to 0.1 MW precision.

The optimization assumes the starting SOC and planned schedule. Actual cleared quantities, dispatch, and SOC may differ; the schedule generator cannot observe operational outcomes or re-optimize bids during the submission period. The competition's simplified evaluation assumes zero reserve activation, so the modeled reserve holding does not consume SOC, although the schedule still applies the reserve-backing constraint.

## Assumptions and limitations

- July–October time-of-day median prices are informative for November. This approach does not model changing market conditions, forecast net demand, known outages, generator offer stacks, or the probability and severity of scarcity.
- The $0/MWh and $4,500/MWh offer prices are chosen as low/high offers within the competition's permitted range. Actual clearing depends on EMA's market-clearing process and applicable rules; these offers do not guarantee that a quantity will clear.
- The full-month plan does not adapt to realized clearing prices, dispatch, or changes in SOC. Actual feasibility and revenue may therefore differ from the optimized plan.
- Regulation is assumed not to need room below maximum SOC for downward activation. EMA has not said whether it applies this rule from the wider market rules (RC386). If it does, Regulation held while the battery is nearly full would be cut, and revenue would be much lower.
- The use of 0.1 MW reserve precision is a conservative modeling interpretation. It and the Regulation assumption should be checked against the final competition instructions.
- Any revenue calculated using projected prices or projected market outcomes is scenario analysis only and is not actual or guaranteed settlement revenue.

## Automation and human responsibilities

The local schedule-generation process automatically checks that the November forecast file contains all target half-hours and that the forecast issue timestamps meet the configured gate-closure check. Forecast demand, solar, and outage values are not inputs to this average-day bidding strategy. It then selects the eligible historical prices, estimates time-of-day medians, solves the constrained schedule, creates the offers, checks the coded bid constraints, and writes the schedule into a copy of the workbook.

Before submission, a participant must verify the applicable test dates, data and template versions, review the completed workbook and the assumptions that EMA has not confirmed, and decide whether a static full-month plan is appropriate. The participant must create the submission ZIP using the registered email naming convention, upload it through EMA's required channel, and complete any required declarations or sign-off. The software does not perform those actions or submit bids to EMA.