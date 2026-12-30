# Answers about the draft

## CFO
- **One currency, right rate?** Yes, all DOP, rate of the line's month. Tested: a dollar line without a rate gives "not known" and no fact.
- **Corrections, deletions, refunds; nothing twice?** Yes. `check.py` replays the log in a different way with whole-number arithmetic: all 49 spent values and 30 budgets agree, grand total 355,000.87. The double correction in July is applied.
- **Current month?** December is marked "so far", kept out of averages, and compared with days 1 to 20 of earlier months. Its spending is set against a full-month budget, and the heading says that.
- **Missing budget?** "fun" shows "no budget set" and has no budget facts. A budget of 0 is treated as real (tested).
- **Parts and totals?** They agree in both directions; the check covers month, category and grand totals.
- **Numbers that matter most?** Spent so far 36,997.17; food already 10,038.13 over in December; home and car over budget in 5 of 5 finished months. The first two are at the top, the third in the category cards.

## CMO
- **Question answered in ten seconds?** Yes: three figures with a sentence each.
- **Measures defined and right?** Yes, in the notes. The budget position is per category only.
- **Enough days; link or cause?** Five finished months are named each time as the base. No cause or trend is claimed.
- **Missing days?** The first draft showed food as 0.00 and "6,000.00 under" in October, although no food line exists that month. That looked like a saving. Changed to "nothing recorded" with a warning at the top. The warning is limited to categories used in most months.
- **Fair comparison, right chart?** Yes. Same scale for all categories, budget marks, unfinished month pale.
- **Take away?** The long budget list is folded. Sleep, workouts and goals are left out, as they were not asked for.

## Not tested
No browser was available here, so the look of the page on a screen was not checked, only its structure and text.
