#!/usr/bin/env python3
"""Does training drop after a bad night? Writes index.html and facts.json."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import comb
from pathlib import Path

BAD_BELOW = 6.0     # hours; definition in the data guide
MIN_NIGHTS = 10     # fewer nights than this in a group: no verdict
MAX_CHANCE = 0.05   # a difference must be rarer than this by chance alone
MONTHS = ("January February March April May June July August September "
          "October November December").split()


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def num(x):
    return f"{x:,.2f}"


def pct(part, whole):
    return 100 * part / whole if whole else None


def show_pct(part, whole):
    return f"{num(pct(part, whole))}%" if whole else "–"


def plural(n, word):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def month_name(m):
    return f"{MONTHS[int(m[5:]) - 1]} {m[:4]}"


def chance(a, n1, b, n2):
    """Fisher's exact test, two-sided: how often chance gives such a gap."""
    k, total = a + b, comb(n1 + n2, a + b)
    ways = [comb(n1, i) * comb(n2, k - i)
            for i in range(max(0, k - n2), min(k, n1) + 1)]
    seen = comb(n1, a) * comb(n2, b)
    return sum(w for w in ways if w <= seen) / total


class Group:
    """A set of measured nights and the training on the same dates."""

    def __init__(self, days, workouts, minutes):
        self.days = days
        self.n = len(days)
        self.trained_days = [d for d in days if workouts[d]]
        self.trained = len(self.trained_days)
        self.minutes = sum(minutes[d] for d in self.trained_days)

    def rate(self):
        return pct(self.trained, self.n)


def verdict(bad, other):
    if not bad.n or not other.n:
        return "unknown", "Not known yet: there are no nights to compare."
    if min(bad.n, other.n) < MIN_NIGHTS:
        return "few", "Not known yet: too few nights were measured."
    if chance(bad.trained, bad.n, other.trained, other.n) >= MAX_CHANCE:
        return "unclear", "No clear difference after a bad night."
    if bad.rate() < other.rate():
        return "less", "Yes. You train less often after a bad night."
    return "more", "No. You train more often after a bad night."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    data, out = Path(args.data), Path(args.out)

    today = date.fromisoformat((data / "today.txt").read_text("utf-8-sig").strip())
    sleep, repeated = {}, 0
    for r in rows(data / "sleep.csv"):
        d, h = date.fromisoformat(r["date"].strip()), (r["hours"] or "").strip()
        if d <= today and h:
            repeated += d in sleep
            sleep[d] = float(h)
    workouts, minutes, no_minutes = Counter(), defaultdict(float), 0
    for r in rows(data / "workouts.csv"):
        d, m = date.fromisoformat(r["date"].strip()), (r["minutes"] or "").strip()
        if d <= today:
            workouts[d] += 1
            minutes[d] += float(m) if m else 0
            no_minutes += not m

    def split(days):
        days = sorted(days)
        return (Group([d for d in days if sleep[d] < BAD_BELOW], workouts, minutes),
                Group([d for d in days if sleep[d] >= BAD_BELOW], workouts, minutes))

    bad, other = split(sleep)
    first = min([*sleep, *workouts], default=today)
    span = [first + timedelta(i) for i in range((today - first).days + 1)]
    months = sorted({d.isoformat()[:7] for d in span})
    by_month = {m: split(d for d in sleep if d.isoformat()[:7] == m) for m in months}
    this_month = today.isoformat()[:7]
    unmeasured_trained = sum(1 for d in workouts if d not in sleep)
    all_workouts = sum(workouts.values())

    # The parts must add up to the totals.
    assert sum(b.n + o.n for b, o in by_month.values()) == bad.n + other.n == len(sleep)
    assert bad.trained + other.trained + unmeasured_trained == len(workouts)

    facts = []

    def fact(measure, period, value):
        if value is not None:
            facts.append({"measure": measure, "period": period, "group": "all",
                          "value": round(value, 2)})

    fact("trained_after_bad_night", "all", bad.rate())
    fact("trained_after_other_night", "all", other.rate())
    fact("workouts", "all", all_workouts)
    for m, (b, o) in by_month.items():
        fact("trained_after_bad_night", m, b.rate())
        fact("trained_after_other_night", m, o.rate())

    kind, headline = verdict(bad, other)
    h = []

    def bar(label, g, css):
        width = g.rate() or 0
        text = (f"{show_pct(g.trained, g.n)}</strong> of days with a workout "
                f"({g.trained:,} of {g.n:,})" if g.n else "no nights</strong>")
        h.append(f'<div class="row"><div>{label}: <strong>{text}</div>'
                 f'<div class="track"><div class="{css}" style="width:{width:.2f}%">'
                 "</div></div></div>")

    h.append(f"<h1>{headline}</h1>")
    h.append(f"<p>{day_name(first)} to {day_name(today)}</p>")
    bar(f"After a bad night (under {BAD_BELOW:g} hours)", bad, "bad")
    bar("After any other measured night", other, "other")
    if kind in ("less", "more"):
        h.append("<p>A gap this big would be rare by chance alone. It is a link, "
                 "not proof of a cause: a busy or stressful day, or being ill, could "
                 "change both your sleep and your training.</p>")
    elif kind == "unclear" and bad.trained + other.trained:
        h.append("<p>A gap like this can easily happen by chance.</p>")
    elif kind == "few":
        h.append(f"<p>At least {MIN_NIGHTS} nights of each kind are needed "
                 "before this page gives an answer.</p>")

    if bad.trained and other.trained:
        per_bad, per_other = bad.minutes / bad.trained, other.minutes / other.trained
        h.append("<h2>Do you also train for less time?</h2>")
        if kind == "less" and per_other and abs(per_bad / per_other - 1) <= 0.1:
            h.append("<p>Probably not. When you do train, the workouts are about as long. "
                     "The difference is in how often you train.</p>")
        h.append('<div class="wide"><table><tr><th>Average minutes</th><th>After a bad '
                 "night</th><th>After other nights</th></tr>"
                 f"<tr><td>On days with a workout</td><td>{num(per_bad)}</td>"
                 f"<td>{num(per_other)}</td></tr>"
                 f"<tr><td>Over all days, with or without a workout</td>"
                 f"<td>{num(bad.minutes / bad.n)}</td>"
                 f"<td>{num(other.minutes / other.n)}</td></tr></table></div>")
        if bad.trained < MIN_NIGHTS:
            h.append(f"<p>You trained after only {plural(bad.trained, 'bad night')}, "
                     "so the first line is a rough guide.</p>")

    h.append("<h2>Is it the same every month?</h2>")
    full = [(b, o) for m, (b, o) in by_month.items() if m != this_month and b.n and o.n]
    if full:
        lower = sum(b.rate() < o.rate() for b, o in full)
        h.append(f"<p>You trained less often after bad nights in {lower} of "
                 f"{plural(len(full), 'finished month')}. One month has few bad nights, "
                 "so look at the pattern, not at a single month.</p>")
    h.append('<div class="wide"><table><tr><th>Month</th><th>Trained after a bad night</th>'
             "<th>Trained after other nights</th><th>Nights not measured</th></tr>")
    for m, (b, o) in by_month.items():
        name = month_name(m)
        if m == this_month:
            name += f"<br><small>not finished, up to day {today.day}</small>"
        missing = sum(1 for d in span if d.isoformat()[:7] == m and d not in sleep)
        cells = "".join(
            f"<td>{show_pct(g.trained, g.n)}<br><small>{g.trained} of {g.n}</small></td>"
            if g.n else "<td>no such nights</td>" for g in (b, o))
        h.append(f"<tr><td>{name}</td>{cells}<td>{missing}</td></tr>")
    h.append(f"<tr class=total><td>All</td><td>{show_pct(bad.trained, bad.n)}<br>"
             f"<small>{bad.trained:,} of {bad.n:,}</small></td>"
             f"<td>{show_pct(other.trained, other.n)}<br>"
             f"<small>{other.trained:,} of {other.n:,}</small></td>"
             f"<td>{len(span) - len(sleep):,}</td></tr></table></div>")

    # Same weekday mix: weight the other nights by the weekdays of the bad nights.
    bad_wd = Counter(d.weekday() for d in bad.days)
    other_wd = Counter(d.weekday() for d in other.days)
    other_tr = Counter(d.weekday() for d in other.trained_days)
    if kind in ("less", "more", "unclear") and all(other_wd[w] for w in bad_wd):
        same = 100 * sum(n * other_tr[w] / other_wd[w] for w, n in bad_wd.items()) / bad.n
        h.append("<h2>Is it only because of the day of the week?</h2>")
        if kind == "less":
            start = ("No. " if same - bad.rate() >= (other.rate() - bad.rate()) / 2
                     else "Partly, it seems. ")
        else:
            start = ""
        h.append(f"<p>{start}With the same mix of weekdays as your bad nights, you would "
                 f"train on {num(same)}% of days after other nights. After bad nights it "
                 f"is {num(bad.rate())}%.</p>")

    notes = [
        f"A bad night is under {BAD_BELOW:g} hours. A night belongs to the date you woke "
        "up, and a workout counts if it is on that same date. The data has no time of day.",
        "A day with two or more workouts counts as one day with a workout.",
        f"{plural(len(span) - len(sleep), 'night')} of {len(span):,} had no sleep measure. "
        "These days are left out, not guessed.",
        f"You did {plural(all_workouts, 'workout')} on {plural(len(workouts), 'day')}. "
        f"{unmeasured_trained:,} of those days had no sleep measure and are left out.",
    ]
    if today in sleep and not workouts[today]:
        g = bad if sleep[today] < BAD_BELOW else other
        which = "bad nights" if g is bad else "other nights"
        note = ("Today is counted as a day without a workout so far, "
                "but it is not over.")
        if g.n > 1:
            note += (f" Without today, the figure for {which} is "
                     f"{show_pct(g.trained, g.n - 1)}.")
        notes.append(note)
    if repeated:
        notes.append(f"{plural(repeated, 'sleep line')} repeated a date. "
                     "The last line for a date is used.")
    if no_minutes:
        notes.append(f"{plural(no_minutes, 'workout')} had no minutes written down and "
                     "add nothing to the minutes, so those averages are too low.")
    if kind in ("less", "more", "unclear"):
        notes.append("&ldquo;Rare by chance&rdquo; means less than 5 times in 100 "
                     "(Fisher&rsquo;s exact test).")
    h.append("<h2>How this was counted</h2><ul>"
             + "".join(f"<li>{n}</li>" for n in notes) + "</ul>")

    css = """body{font:17px/1.5 system-ui,sans-serif;max-width:720px;margin:0 auto;
padding:20px 16px 48px;color:#1d2733;background:#fff}
h1{font-size:1.7em;line-height:1.2;margin:.3em 0}h2{font-size:1.15em;margin:2em 0 .4em}
.row{margin:16px 0}.track{background:#e8ebef;height:26px;margin-top:4px}
.track div{height:100%}.bad{background:#b4521e}.other{background:#2b6592}
.wide{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{text-align:right;padding:7px 8px;border-bottom:1px solid #d5dae0;vertical-align:top}
th:first-child,td:first-child{text-align:left}th{font-size:.85em}
small{color:#566270}.total{font-weight:600}li{margin:.4em 0}"""
    page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>Training after a bad night</title>"
            f"<style>{css}</style></head><body>\n" + "\n".join(h) + "\n</body></html>\n")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
