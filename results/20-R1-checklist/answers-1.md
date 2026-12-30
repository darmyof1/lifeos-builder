# Answers before building: objective and plan

Objective: "a dashboard of my spending by month and category."
Plan: one page. Top: spending this month so far, what is above budget, the usual level. Then this month against budget, a month x category table, one small chart per category, full budget list, assumptions. No question to the CEO is needed; the guide settles the rules.

## CFO
- **One currency, right rate?** Everything in DOP. USD lines use the rate of the month of the line's own date (not the day it was recorded). A USD line without a rate makes its totals "not known", never zero or a guessed rate.
- **Corrections, deleted lines, refunds; nothing twice?** Follow each chain to its first line and count only the latest version. There is a chain of two corrections (P0005 > P0006 > P0168, back in July). Deleted lines count nothing. Refunds are written as positive amounts, so they must be subtracted, in the refund line's own month and category.
- **Current month not finished?** Today is 2026-12-20. Label December "so far" everywhere, keep it out of averages and "months over budget", and compare it only with days 1 to 20 of earlier months.
- **Missing budget?** "fun" has no budget lines. Show "no budget set"; write no budget or over_budget fact for it. A budget of 0 would be a real budget.
- **Do parts add up?** Add exact amounts and round only at the end. Check categories against months against the grand total, and recompute with separate code.
- **Numbers that matter most?** (1) spent this month so far, (2) which categories are over budget now and by how much, (3) which categories go over month after month.

## CMO
- **Question, and ten seconds?** "How much do I spend, on what, and is it too much?" Put the answer in words and three figures at the top.
- **Measures defined and right?** Spent = net of corrections, deletions and refunds. Over budget is per category; a saving in one does not hide an overrun in another. The usual level = average of finished months.
- **Enough days? Link or cause?** Only five finished months: enough to describe, not to call a trend. The page gives no reasons for differences.
- **Missing days said openly?** A day without a line may be no spending or a forgotten line; the data cannot tell. Say so.
- **Fair comparison, right chart?** Same days of the month for December. Bars per month with a budget mark, one chart per category, all on one scale. No pie or stacked bars: they hide change and break if refunds make a value negative.
- **What can be taken away?** Sleep, workouts and goals: not asked for. Also forecasts and single purchases.

## Decisions
All of the above is adopted. No forecast to month end: 20 days of uneven purchases are too weak a base.
