# Answers about the draft

## CFO
- **One currency, right rate?** Yes. Every USD line uses the rate of its own month. Tested: with a missing rate the total says "missing" and the line is named on the page.
- **Corrections, deletions, refunds?** Yes. A second calculation in SQL with different logic (`check.py`) gives the same value for all 137 facts. The chain P0005 > P0006 > P0168 counts once. A corrected refund still lowers spending (tested).
- **Month not finished?** Said in the header and in the tables. Compared only with the budget share for the days so far and with the same days of last month.
- **Missing budget?** "fun" shows "not set", not zero. Its 5,173.65 is shown separately on the money card.
- **Parts add up?** Yes: categories to months, months to the whole period.
- **What matters most?** 31,823.52 spent of 29,000.00 in budgeted categories; food 10,038.13 over; gym and pets still have room.
- **Doubt:** October has a food budget but no food purchase. The page asks him to check it instead of praising it.

## CMO
- **Answer in ten seconds?** Yes: "No, not so far", then one reason for each area.
- **Measures defined?** Yes, on the page, with the rules for on track / close / behind. The 5% margin is my own choice and is stated.
- **Enough days?** No pace verdict before day 7. Sleep is not judged when under half of the nights are measured. Bad nights: 47 against 115 nights, enough to compare; called a link, not a cause.
- **Missing days?** 1 of 20 nights this month: on the card and as "?" in the chart.
- **Fair, right chart?** Yes. The chart scrolls sideways on a phone so its text stays readable.
- **What can go?** Nothing more at the top. Monthly tables and rules are folded.

## What I changed because of this
- In the first 6 days, the top also says how last month ended.
- No sleep verdict with less than half of the nights.
- A line on how often the total budget was passed (5 of 5 finished months).
- A "please check" for a budgeted category without any purchase in a finished month.

## Not tested
- No browser was available, so I checked the page's text and structure, not how it looks on a screen.
