# Answers about the draft

## CFO
- **One currency, right rate?** Yes. All 102 facts match a second program that uses another method. A test with a missing rate shows "cannot be calculated" and leaves the number out of facts.json.
- **Corrections, deleted lines, refunds, double counting?** Yes. Tests also passed for a correction of a correction in the wrong file order, a deleted correction and a corrected refund.
- **Current month?** Marked "so far", with 20 of 31 days. It is not in the total of the finished months. "Not over so far" does not promise the final result.
- **Missing budget?** "fun" says "no budget" everywhere and has no budget or over_budget fact.
- **Do parts add up?** Yes: by month and by category the finished months both give 170,222.74. Shown parts can differ by a cent because rounding is at the end; the page says so.
- **Numbers that matter most?** 12,209.85 over this month, 10,038.13 of it food; gym 50,520.96 over in the finished months. All stand near the top.

## CMO
- **Ten seconds?** Yes. Total, then category names, then amounts, largest first.
- **Measure defined and right?** Yes, in the notes. The rule that money left does not cancel an overspend is there too.
- **Enough days? Link or cause?** "Over in 5 of 5" is a count, not a cause. "Largest item" only says where the money went.
- **Missing days?** The warning about food in October was only at the bottom, but the 0.00 is in the monthly table. **Change:** put the warning next to the table. **Change:** say "no purchase that counts", because deleted purchases may exist.
- **Fair comparison, right chart?** Bars are sorted and start at zero. The two bar groups have different scales, but they are in separate blocks and every bar has its number.
- **What can go?** The detail tables are folded away. Nothing else is removed.

Not tested: how the page looks in a real browser, because none is available here. The HTML structure was checked.
