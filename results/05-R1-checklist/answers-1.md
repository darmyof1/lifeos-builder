# Answers before the build

Objective: "a dashboard of my spending by month and category".
Plan: one page. Top: this month so far, budgets already passed, biggest category. Then total per month,
a month x category table, and one block per category with spent against budget. Nothing about sleep or workouts.

## CFO
- **One currency, right rate?** All in DOP. USD lines use the rate of the month of the line's own `date` (not `recorded`). P0150 is recorded in December but dated November, so it takes the November rate. If a rate is missing, the total is shown as "not known", never guessed.
- **Corrections, deletions, refunds; nothing twice?** Only the last line of a correction chain counts (P0005 -> P0006 -> P0168). A deletion removes the purchase. A refund is subtracted in its own month and category, so a category can go below zero in a month.
- **Current month not finished?** December runs to the 20th. It is labelled "so far" everywhere and left out of averages. It is compared only with the first 20 days of earlier months.
- **Missing budget?** "fun" has no budget in any month. Show "no budget set"; write no budget or over_budget fact for it.
- **Parts add up?** Exact decimals, rounded only for display. Test rows, columns and grand total; recalculate with separate code.
- **Two or three numbers that matter?** Spent this month so far; how far budgets are already passed; where most of the money goes.

## CMO
- **Which question, answer in ten seconds?** "Where does my money go, and am I over budget?" Three boxes at the top answer it.
- **Measures defined and right?** Spent = after corrections, deletions and refunds. Over budget = spent minus budget, 0 if not over. A total against budget would mix in "fun", which has none, so budgets are compared per category only.
- **Enough days? Link, not cause?** Five full months: enough to describe, not to call a trend. The page gives no causes.
- **Missing days?** A day without a purchase may be a day with none or one not written down; the data cannot tell. Say so.
- **Fair comparison, right chart?** Same number of days for the current month. Bars from zero on one scale per block, budget as a mark. No pie, no stacked bars.
- **Take away?** Sleep, workouts, goals, forecasts, lists of purchases.

Decision: no questions to the CEO are needed.
