# REPORT 60: the Builder pilot
2026-12-30. 24 builds, invented data, one model (`claude-opus-5-6`, medium effort), Claude Code 2.1.358.

## The answer
- **Does the CEO get a finished, correct result from one sentence, without helping? Yes, in this test.** All 24 builds were right, on the data they saw and on data they never saw. No build asked a question.
- **Does a team do it better than one agent? No sign of it here.** The team was not more often right, took about twice as long, cost about three times as much, and none of its pages was picked as best.

## The decision, by the rules set before the test
| Rule | Result |
|---|---|
| The Builder idea passes: at least 20 of 24 right, and the chosen version is usable for at least 3 of 4 requests | **Passed**: 24 of 24, and 4 of 4 |
| The chosen version: most right builds; if within one build, the simpler one | **alone** (all three have 8 of 8) |
| The team stays: at least 2 more right builds than the checklist, or best for at least 3 of 4 requests | **No**: 0 more, best for 0 of 4 |

## The numbers
| | alone | checklist | team |
|---|---|---|---|
| Right builds, of 8 | 8 | 8 | 8 |
| Questions asked | 0 | 0 | 0 |
| Middle time, minutes | 1.8 | 2.2 | 4.1 |
| Slowest time, minutes | 2.9 | 4.1 | 6.5 |
| Tokens, all 8 builds | 1.15 million | 1.50 million | 3.68 million |
| of these, written by the model | 122,000 | 149,000 | 330,000 |
| Estimated cost, all 8 builds | $4.53 | $5.47 | $13.63 |

The cost is the estimate Claude Code prints, not a bill. Everything ran on the subscription, with paid extra usage off. All 24 builds together took 71 minutes. During them the five-hour limit went from 5% to 82% used, and the weekly limit from 33% to 40%.

## The ratings of the CEO (round 1)
| Request | alone | checklist | team |
|---|---|---|---|
| R1 spending by month and category | small changes (Y) | **as it is, best** (X) | no (Z) |
| R2 over budget | small changes (X) | **as it is, best** (Z) | no (Y) |
| R3 training after a bad night | **as it is, best** (Y) | small changes (X) | small changes (Z) |
| R4 the Monday page | **as it is, best** (X) | small changes (Z) | small changes (Y) |

His comments: "R1 Y is clear, i like the graphs. R4 graphs is a winner." R1 Y was made by alone.

Alone and checklist have the same ratings: two best, two with small changes. Only the rule "take the simpler one" separates them. The checklist won both money requests; alone won the other two. That is only four choices, so it may be chance.

## Failures
None. No build was wrong, too late, or repeated. There were no usage-limit stops and no network errors.

Because a perfect score is unusual, I checked the scoring itself:
- I worked out the right answers again from the raw data with separate code. They agree with the sealed answers. The only difference is three cases with no spending, which the sealed answers write as 0.
- I changed one number in each of the 24 results. The scorer caught all 24.

## What did not go as planned
- **The checklist version was weaker than intended.** All 8 builds answered the questions before building, but wrote those answers in the same step as the program. The answers came first in the text, but nothing shows that they changed the plan. The answers on the draft were a separate step.
- **The team worked as intended.** Both advisers were asked and answered before the build and on the draft, in all 8 builds.

## What this test cannot show
- **Small differences prove nothing.** There are only 8 builds per version. With all at 8 of 8, the test was too easy to show which version makes fewer mistakes. A team could still help on harder work.
- **Real data is messier.** This data was invented, small and clean, with an exact guide that explains each file and rule. A real case may have no such guide.
- **Correct means the numbers on our list.** Other numbers, the wording and the advice on the pages were not scored. In 4 builds, `facts.json` had 7 to 16 lines per data set that the scorer could not check.
- **Asking questions was not tested.** No build asked, so the part with the fixed answers was only tried in the runner's own test.
- **The ratings are from one person, on one page per version and request.** He did not say why two team pages were a "no", so I give no cause. He was not told whether any page had wrong numbers.
- **Nothing was tested about later changes**, such as "make the graph bigger", or about using a page for weeks.

## My advice for the planning chat
Go on with one agent. Two cheap things are worth a look, but this test does not prove them: ask for graphs in the house rules, because both of his comments are about graphs, and try the money questions of the CFO list for requests about money.

## Where to check
- `results/`: for each build the record, program, pages, facts and a readable transcript, plus the key and the scripts. The raw transcripts stay on the VM.
- `sealed-60/`: the sealed data, requests and right answers. `review/ratings.txt`: his ratings.
- `python3 results/analyse.py` prints the numbers again. `python3 results/verify.py` repeats the check of the scoring.
