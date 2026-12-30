# Answers about the draft

## CFO
1. **One currency, right rate?** Yes. A separate SQL calculation gives the same 109 values (largest difference under 0.005, from rounding).
2. **Corrections, deleted lines, refunds, double counting?** Handled. Also tested: a corrected refund stays a refund, and a deleted correction does not bring back the old line.
3. **Current month?** December is separate, marked "so far", and not in the finished-month totals.
4. **Missing budget?** "fun" shows "no budget set" and "cannot say", with no budget or over_budget in facts.json. Its spending is listed separately.
5. **Parts add up?** Yes: 12,209.85 this month; 170,222.74 in finished months; 355,000.87 all spending. Rounding is at the end; the page says a cent can differ.
6. **Numbers that matter?** 12,209.85 over so far in December (food is 10,038.13 of it); 170,222.74 over from July to November; gym is the largest part, 50,520.96.

## CMO
1. **Ten seconds?** Yes: the first box names categories and amounts, the second gives the finished months.
2. **Measures defined?** Yes. "20 of 25 budgets were passed" could be read as good news. Changed to "Spending was above budget 20 of 25 times". The net result stands next to the total.
3. **Enough days, causes?** The page only counts. It gives no causes and no forecast.
4. **Missing days?** Food in October has a budget but no recorded line. The draft showed only 0.00. Added a note that it was either not bought or not recorded.
5. **Fair comparison, right chart?** Bars use finished months only, start at zero and have their amounts in text.
6. **Take away?** The full number tables are folded at the bottom. Nothing else removed.

## Not checked
No browser was available here, so the layout was checked only in the code and text, not by eye.
