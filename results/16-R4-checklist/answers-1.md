# Answers before the build

**Objective:** every Monday, see in ten seconds if this month is going well.
**Plan:** one page. Top: a one-line verdict for the current month, then three cards (money against budget, sleep against goal, workouts against goal). Below: money by category, a day-by-day picture of nights and workouts, the bad-night link, earlier months, and how things are counted.
**No questions to the CEO:** the guide and the goals file define "well" enough: budgets, 7 hours, 3 workouts a week.

## CFO
- **One currency, right rate?** All in DOP. A USD line uses the rate of the month of its own `date` (a refund uses the refund's month, not the purchase's). If a rate is missing, the total is shown as missing, never guessed.
- **Corrections, deleted lines, refunds?** Lines are grouped by the original line and only the last event counts. This covers a correction of a correction (one exists: P0005 > P0006 > P0168). A corrected refund stays a refund. Refunds are subtracted in their own month and category.
- **Current month not finished?** Marked everywhere. It is compared with the even share of the budget for the days so far, and with the same days of last month, never with a full month.
- **Missing budget?** One category has no budget at all. It is shown as "not set", kept out of the budget comparison, and its spending is shown separately.
- **Parts add up?** Categories must add up to the month, months to the whole period. I test this with a second, separate calculation.
- **Two or three numbers that matter most?** Spending in budgeted categories against their budget; the largest category overrun; what is left and where.

## CMO
- **The question, in ten seconds?** "Is my month going well?" The verdict is the first line, with the reason under it.
- **Measures defined and right?** Money: spent against budget share to date. Sleep: average hours per measured night against the goal. Workouts: count against goal per week x days / 7. Rules for on track / close / behind are written on the page.
- **Enough days?** In the first 6 days there is no pace verdict, and sleep needs 5 measured nights. Bad nights and training: compared over the whole period, since one month has few nights. It is called a link, not a cause.
- **Missing days?** The number of nights not measured is on the sleep card, and they are gaps in the chart.
- **Fair comparison, right chart?** Same days of last month. Bars with a budget mark for categories; one column per day for nights.
- **What can go?** No score out of 100, no pie, no list of purchases, no forecast of the month end (large irregular purchases make it unreliable). Earlier months are folded away.

## What I change because of this
- Add how often each category went over its budget in finished months: it shows whether spending or the budget itself is the problem.
- Add a notice when a finished month changed in the last 7 days through a late correction.
