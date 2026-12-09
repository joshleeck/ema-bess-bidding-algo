# Average Day Plan + Pricing for Shortages

## Summary

The strategy builds a continuous battery schedule from historical time-of-day median prices, then reprices only its reserve bids when a projected capacity margin signals possible shortage. If the projected margin is below 150 MW, Primary Reserve, Contingency Reserve, and Regulation quantities in the schedule are offered at $749.99/MWh, one cent below the assumed $750/MWh Primary Reserve shortfall price. Otherwise, reserve offers are priced at $0/MWh. The strategy does not change the planned energy schedule or reserve quantities when it reprices.

## Method

1. **Estimate typical prices:** for Energy, Primary Reserve, Contingency Reserve, and Regulation, take the median training clearing price for the same trading period of the day. Use only training data prices published by the first target period's gate closure.
2. **Optimize the battery schedule:** optimize all half-hour periods in the month as one chronological schedule against those price estimates. The battery's state of charge (SOC) carries between periods; the schedule does not reset at midnight or optimize each day independently. Charge at $4,500/MWh and offer discharge and reserves at $0/MWh in the baseline schedule.
3. **Project capacity margin:** calculate total capacity minus expected net demand, projected outages, and reserve requirements. Expected net demand uses the mean of each period's 2-hour and 3-hour load forecasts; solar forecasts follow a fitted daily solar profile and do not use the provided solar forecast data. Projected outages combine schedules fitted from eligible training offer stacks with the latest forecasted derating available by gate closure.
4. **Reprice for possible shortage:** when projected margin is below 150 MW, set the schedule's reserve offer prices to $749.99/MWh. Leave them at $0/MWh otherwise. This augments the bidding schedule from Step 2.

## BESS operating constraints and bid format

- The modeled battery is 100 MW / 100 MWh. SOC starts at 50 MWh, stays between 5 and 95 MWh, and carries continuously between half-hour periods without a daily reset.
- Round-trip efficiency is 85%, split evenly between charging and discharging (about 92.2% each way). SOC changes according to the modeled energy dispatch; reserve activation is assumed to be zero.
- Each charge or discharge direction is limited to 100 MW, and simultaneous charging and discharging is prohibited. Under the offer convention, charging is negative MW; the signed energy offer plus all three nonnegative reserve offers must be no more than 100 MW.
- SOC above the 5 MWh minimum must back all offered reserves for the full 30-minute period. The optimizer checks backing against SOC at both the start and end of the period; charging is not counted as reserve backing.
- No battery cycle-count limit is applied, consistent with the competition FAQ.
- Prices are constrained to $0–$4,500/MWh; charging is priced at $4,500/MWh and baseline discharge and reserve offers at $0/MWh. Reserve quantities are rounded down to nearest 0.1 MW. Prices are in whole cents.

## Details of method

### Step 1

For each of the four products, we group historical clearing prices by trading period of the day (the same half-hour slot, from 1 to 48) and use that slot's median as the expected price. The median represents a typical day and is less distorted than the mean by occasional extreme price spikes. These estimates guide the schedule optimization; they are not the prices submitted in the bids. This step is a key feature of the strategy: it accounts for the daily pattern in market-clearing prices and supports more consistent revenue.

### Step 2

We use a linear program to optimise the schedule, seeking the greatest estimated revenue at the Step 1 prices (i.e. assuming that market-clearing prices match average-day prices) while tracking SOC continuously from the starting level through every period. The program first determines the energy path; that path is then run through the battery model, and the reserve quantities are optimized with energy fixed so that they fit the resulting SOC trajectory. The optimization enforces the battery's energy, reserve-backing, power, and SOC limits.

To make our bids more likely to clear, we offer reserves at $0/MWh. This does not mean that the revenue is $0, because revenue is determined by the eventual market-clearing price. Likewise, to make the charging offer more likely to clear, we use the highest permitted price, $4,500/MWh, based on EMA's FAQ. Steps 3 and 4 aim to improve revenue by accounting for how our bids may affect market-clearing prices and by using patterns identified in the training data.

### Step 3

Using training data, we reverse-engineered how each plant's offer price and MW quantity in each band are determined, as well as the market-clearing mechanism and the resulting market-clearing price without our bids. This allowed us to reclear the market with our bids in the November 2026 test dataset and further refine our strategy. Doing so requires us to anticipate shortages and how our bids interact with the market.

We found that contingency events follow a 19-day cycle, while planned and scheduled outages follow regular cycles with fixed intervals and durations. Therefore, for each target period, we can reasonably estimate the system capacity margin: total generation capacity minus expected net demand, projected outages, and required reserves. The component we estimated least accurately was expected net demand.

Further analysis showed that estimating net demand as the average of the period's 2-hour and 3-hour load forecasts, and estimating solar availability from a fitted daily half-sine profile, resulted in lower root-mean-square error than using only the 2-hour load and solar forecasts (because of gate-closure constraints). This improves the accuracy of the projected capacity margin.

A lower margin indicates less spare capacity and therefore a greater possibility of shortage; it is a scarcity indicator. The extent of the scarcity would inform when we should adjust our bid prices.

### Step 4

We chose a threshold of 150 MW based on training data to decide whether to adjust our reserve offer prices. If we reprice and a shortage does not occur, we may lose potential revenue if our bids do not clear. If we do not reprice and a shortage occurs, we may miss out on potential revenue from selling at higher prices. We found that 150 MW was a suitable empirical trigger by weighing these trade-offs against the observed likelihood of shortages at different projected margins.

We aim to maximize revenue by setting repriced reserve offers at $0.01/MWh below the value that Primary Reserve clearing prices reached during shortage periods ($750/MWh). This is intended to allow our bids to partially clear.

## Key assumptions and limitations

- Solar availability is estimated using a daily half-sine profile fitted on training data, with a peak of 698 MW. This profile may not reflect actual weather conditions or cloud cover.
- The minimum and maximum bid prices are specified in the FAQ, and we optimized our bidding schedule based on those prices. They may not be representative of actual market conditions.
- The 150 MW threshold was chosen based on identified patterns in projected outages and required reserves. These patterns may not reflect actual outages.
- Bidding $0.01 below $750/MWh may not be a sustainable strategy because it assumes the market will not adjust to our bidding schedule in the long term.

## Automation and human intervention

The code does not require human intervention to produce the bidding schedule. However, this strategy relies on assumptions intended to maximize the BESS's total net revenue. Human intervention may be needed to recalibrate the thresholds and approach for operational use.