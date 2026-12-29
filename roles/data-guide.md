# Guide to the data (all of it is invented)
The folder has these files. Months are written YYYY-MM, days YYYY-MM-DD.

- `today.txt`: the day to treat as today. Never use the clock of the computer. The current month is not finished.
- `purchases.csv`: id, date, recorded, type, refers_to, item, category, amount, currency. Lines are never changed, only added:
  - `purchase`: something was bought on `date`.
  - `correction`: the whole corrected line. It replaces the line in `refers_to`, which can itself be a correction.
  - `deleted`: the line in `refers_to` does not count.
  - `refund`: money that came back on `date`. It counts in the month and category of the refund line.
- `rates.csv`: pesos (DOP) for one US dollar, for each month. All totals are in DOP, with the rate of the month of the line.
- `budget.csv`: the budget for a month and category in DOP. No line means no budget was set.
- `sleep.csv`: date is the morning of waking up; hours is that night. A missing day was not measured.
- `workouts.csv`: one line for each workout. A day can have more than one.
- `goals.csv`: the CEO's goals.

A bad night is a night of less than 6 hours.

## Names for facts.json
| measure | meaning | period | group |
|---|---|---|---|
| spent | money spent after corrections, deleted lines and refunds, in DOP | month or all | category or all |
| budget | budget in DOP | month | category |
| over_budget | how much spent is above the budget in DOP, 0 when it is not | month | category |
| hours_slept | average hours per measured night | month or all | all |
| workouts | number of workouts | month or all | all |
| trained_after_bad_night | percent of measured bad nights followed by at least one workout on that same date | month or all | all |
| trained_after_other_night | the same for the other measured nights | month or all | all |

You may show other numbers and give them your own names.
