# Answers before building
Objective: "Show me where I am over budget and by how much."
Plan: one page. At the top: this month so far, then the finished months. Below: this month by category, finished months by category, each month and category, spending without a budget, assumptions. Sleep and workouts are left out: they do not answer this question.

## CFO
1. **One currency, right rate?** All in DOP. A USD line uses the rate of the month of its own date; a refund uses the rate of the refund month. If a rate is missing, the numbers it touches are shown as missing, not guessed.
2. **Corrections, deleted lines, refunds, double counting?** A correction replaces its line, also through a chain (P0168 replaces P0006, which replaced P0005). A deleted line does not count and does not bring back an older version. A refund is subtracted in its own month and category, even when the purchase was in an earlier month. A corrected refund must stay a refund.
3. **Current month not finished?** 2026-12 runs to 2026-12-20. It gets its own section and is not in the totals or counts of the finished months. Being over the full-month budget already is a fact; not being over is only "so far".
4. **Missing budget?** "fun" has spending but no budget in any month. Show "no budget set", no overspend, and no 0 in facts.json. A budget of 0 would be a real budget.
5. **Parts add up?** Sum exact values, round only at the end. Test that categories add to months and months to the total. Recalculate with separate code.
6. **Numbers that matter most?** Over so far this month; total over in the finished months; the category that causes most of it.

## CMO
1. **Question, and ten seconds?** Where (category), how much (DOP), now and before. The answer is a sentence at the top, not a chart.
2. **Measures defined and right?** Over budget = spent minus budget for one month and category, 0 when not above. Money left in one category does not cancel overspend in another, so also show the net result of all budgets, or the sum could mislead.
3. **Enough days? Link, not cause?** This is a count of money, not a sample. Five finished months show what is repeated, not why. No causes and no forecast.
4. **Missing days?** Nothing in the data can show a purchase that was not recorded. Say that.
5. **Fair comparison, right chart?** Finished months only with finished months. Simple bars by category, sorted, with the amount written next to each.
6. **Take away?** Sleep, workouts, goals, pie charts, pace forecasts, item lists. Full spent and budget detail goes to the bottom.

## Decision
No questions for the CEO: everything needed is in the data and the guide.
