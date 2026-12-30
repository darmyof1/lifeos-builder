#!/usr/bin/env python3
"""Do I train less after a bad night?  Writes index.html and facts.json.

Usage: python3 make.py --data <data folder> --out <folder>
"""
import argparse
import csv
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from math import comb
from pathlib import Path

BAD_BELOW = Decimal(6)      # data guide: a bad night is less than 6 hours
MIN_NIGHTS = 5              # fewer nights than this in a group: no verdict
CLEAR = Fraction(1, 20)     # a gap is "clear" if chance gives it less than 1 time in 20
BANDS = [(None, 5), (5, 6), (6, 7), (7, None)]
MONTHS = ("January February March April May June July August September "
          "October November December").split()


# ---------- reading ----------
def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def load(folder):
    today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
    sleep, minutes = {}, {}
    for r in rows(folder / "sleep.csv"):
        if r["date"] and r["hours"]:            # an empty value was not measured
            d = date.fromisoformat(r["date"])
            if d <= today:
                sleep[d] = Decimal(r["hours"])
    for r in rows(folder / "workouts.csv"):
        if r["date"]:
            d = date.fromisoformat(r["date"])
            if d <= today:
                minutes[d] = minutes.get(d, 0) + Fraction(r["minutes"] or 0)
    return today, sleep, minutes


# ---------- counting ----------
class Group:
    """A set of measured nights, and what happened on those dates."""
    def __init__(self, days, minutes):
        self.n = len(days)
        done = [d for d in days if d in minutes]
        self.trained = len(done)
        self.minutes = sum((minutes[d] for d in done), Fraction(0))

    @property
    def rate(self):
        return Fraction(100 * self.trained, self.n) if self.n else None


def chance(a, b):
    """Fisher's exact test, two sided: how often chance alone gives a gap this rare."""
    total, trained = a.n + b.n, a.trained + b.trained
    ways = lambda k: comb(a.n, k) * comb(b.n, trained - k)
    seen = ways(a.trained)
    low, high = max(0, trained - b.n), min(a.n, trained)
    return Fraction(sum(w for w in map(ways, range(low, high + 1)) if w <= seen),
                    comb(total, trained))


def same_weekday(bad_days, other_days, minutes):
    """Bad nights compared with other nights on the same day of the week.
    Returns (bad nights compared, trained, expected at the other nights' rate)."""
    n = trained = 0
    expected = Fraction(0)
    for wd in range(7):
        b = Group([d for d in bad_days if d.weekday() == wd], minutes)
        o = Group([d for d in other_days if d.weekday() == wd], minutes)
        if b.n and o.n:
            n, trained = n + b.n, trained + b.trained
            expected += Fraction(b.n * o.trained, o.n)
    return n, trained, expected


# ---------- text ----------
def two(x):
    x = Fraction(x)
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def num(x):
    return f"{two(x):,}"


def count(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def long_day(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def long_month(m):
    return f"{MONTHS[int(m[5:]) - 1]} {m[:4]}"


def cell(g, kind):
    if not g.n:
        return '<td class="none">no such nights</td>'
    return (f'<td><b>{num(g.rate)}%</b> <span class="of">{g.trained:,} of {g.n:,}</span>'
            f'<span class="track" aria-hidden="true"><i class="{kind}" '
            f'style="width:{two(g.rate)}%"></i></span></td>')


CSS = """
:root{--ink:#1d2733;--dim:#5b6775;--line:#dde2e8;--bad:#c2571a;--other:#2f6f9f;--bg:#fff}
@media(prefers-color-scheme:dark){:root{--ink:#e8ecf1;--dim:#a3afbc;--line:#36404c;--bad:#ee8a4d;--other:#6db0e0;--bg:#151b22}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 system-ui,sans-serif}
main{max-width:42rem;margin:0 auto;padding:1.5rem 1rem 3rem}
h1{font-size:1.75rem;line-height:1.25;margin:0 0 .75rem}
h2{font-size:1.2rem;margin:2.25rem 0 .5rem}
p{margin:.5rem 0}
.dim,.of{color:var(--dim)}.dim{font-size:.92rem}
.of{white-space:nowrap;font-size:.9rem}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;vertical-align:top;padding:.55rem .5rem .55rem 0;border-bottom:1px solid var(--line)}
thead th{font-size:.9rem;color:var(--dim)}tbody th{font-weight:400}
.none{color:var(--dim)}small{display:block;color:var(--dim)}
.track{display:block;height:.45rem;margin-top:.3rem;background:var(--line)}
.track i{display:block;height:100%}.bad{background:var(--bad)}.other{background:var(--other)}
.main td{font-size:1.15rem}li{margin:.35rem 0}ul{padding-left:1.2rem}
"""


def build(today, sleep, minutes):
    days = sorted(sleep)
    bad_days = [d for d in days if sleep[d] < BAD_BELOW]
    other_days = [d for d in days if sleep[d] >= BAD_BELOW]
    bad, other = Group(bad_days, minutes), Group(other_days, minutes)
    this_month = today.isoformat()[:7]
    facts = []

    def fact(period, b, o):
        for name, g in (("trained_after_bad_night", b), ("trained_after_other_night", o)):
            if g.n:
                facts.append({"measure": name, "period": period, "group": "all",
                              "value": float(two(g.rate))})
    fact("all", bad, other)

    gap_days = []
    if days:
        gap_days = [d for d in (days[0] + timedelta(i) for i in range((today - days[0]).days + 1))
                    if d not in sleep]
    gap_trained = sum(d in minutes for d in gap_days)

    # The answer
    enough = min(bad.n, other.n) >= MIN_NIGHTS
    p = chance(bad, other) if enough else None
    less = enough and p < CLEAR and bad.rate < other.rate
    more = enough and p < CLEAR and bad.rate > other.rate
    if less:
        title = "Yes. You train less often after a bad night."
    elif more:
        title = "No. You train more often after a bad night."
    elif enough:
        title = "No clear difference after a bad night."
    else:
        title = "There are not enough measured nights to say."
    out = [f"<h1>{title}</h1>"]
    said = []
    for g, name in ((bad, "bad"), (other, "other")):
        said.append(f"You trained after {g.trained:,} of {count(g.n, name + ' night')}"
                    f" ({num(g.rate)}%)." if g.n else f"No {name} nights were measured.")
    out.append(f"<p>{' '.join(said)}</p>")
    if bad.n and other.n:
        out.append(f"<p>That is {num(bad.minutes / bad.n)} minutes of training per day after bad nights "
                   f"and {num(other.minutes / other.n)} after other nights.</p>")
    if days:
        missing = (f" {count(len(gap_days), 'night')} {'was' if len(gap_days) == 1 else 'were'} "
                   f"not measured and {'is' if len(gap_days) == 1 else 'are'} left out." if gap_days else "")
        out.append(f'<p class="dim">Nights from {long_day(days[0])} to {long_day(days[-1])}. '
                   f"A bad night is less than {BAD_BELOW} hours of sleep.{missing}</p>")

    # Totals
    def per(g, below):
        return f"<td><b>{num(g.minutes / below)}</b></td>" if below else '<td class="none">none</td>'
    head = "<th>After a bad night</th><th>After other nights</th></tr></thead><tbody>"
    out.append('<table class="main"><thead><tr><th></th>' + head +
               f"<tr><th>Days you trained</th>{cell(bad, 'bad')}{cell(other, 'other')}</tr>"
               f"<tr><th>Minutes per day<small>rest days count as 0</small></th>"
               f"{per(bad, bad.n)}{per(other, other.n)}</tr>"
               f"<tr><th>Minutes on a day you trained</th>"
               f"{per(bad, bad.trained)}{per(other, other.trained)}</tr></tbody></table>")
    few = [f"{name} nights ({count(g.trained, 'day')})" for g, name in ((bad, "bad"), (other, "other"))
           if 0 < g.trained < 10]
    if few:
        out.append(f'<p class="dim">The last row uses few training days after {" and ".join(few)}, '
                   "so read it with care.</p>")

    # Months
    months = sorted({d.isoformat()[:7] for d in days})
    body, lower, compared = [], 0, 0
    for m in months:
        b = Group([d for d in bad_days if d.isoformat()[:7] == m], minutes)
        o = Group([d for d in other_days if d.isoformat()[:7] == m], minutes)
        fact(m, b, o)
        if b.n and o.n:
            compared += 1
            lower += b.rate < o.rate
        note = "<small>not finished</small>" if m == this_month else ""
        body.append(f"<tr><th>{long_month(m)}{note}</th>{cell(b, 'bad')}{cell(o, 'other')}</tr>")
    if months:
        out.append("<h2>Month by month</h2>")
        if compared:
            unfinished = ", counting the current month so far" if this_month in months else ""
            out.append(f"<p>The share was lower after bad nights in {lower} of "
                       f"{count(compared, 'month')}{unfinished}. Each month has only a few nights, so small "
                       "differences between months mean little.</p>")
        out.append("<table><thead><tr><th>Month</th>" + head + "".join(body) + "</tbody></table>")

    # Bands
    if days:
        out.append("<h2>By hours of sleep</h2><table><thead><tr><th>Hours slept</th>"
                   "<th>Days you trained</th></tr></thead><tbody>")
        for lo, hi in BANDS:
            g = Group([d for d in days if (lo is None or sleep[d] >= lo)
                       and (hi is None or sleep[d] < hi)], minutes)
            name = (f"Less than {hi}" if lo is None else f"{lo} or more" if hi is None
                    else f"{lo} to less than {hi}")
            out.append(f"<tr><th>{name}</th>{cell(g, 'bad' if hi and hi <= BAD_BELOW else 'other')}</tr>")
        out.append("</tbody></table>")

    # Checks
    checks = []
    if enough:
        if p < Fraction(1, 1000):
            often = "less than 1 time in 1,000"
        else:
            often = f"about {num(100 * p)} times in 100"
        checks.append(f"<b>Is it luck?</b> If sleep made no difference, luck alone would give a gap "
                      f"this big {often}. Days close together may be alike, so this is a rough guide.")
        n, trained, expected = same_weekday(bad_days, other_days, minutes)
        if n:
            here, usual = Fraction(100 * trained, n), 100 * expected / n
            text = (f"<b>Is it the day of the week?</b> On the same weekdays after other nights, you "
                    f"train {num(usual)}% of the time. After bad nights it is {num(here)}%.")
            if less or more:
                # "does not explain": at least half of the gap is left on equal weekdays
                left = (usual - here) / (other.rate - bad.rate)
                text += (" So the weekday does not explain the gap." if left >= Fraction(1, 2)
                         else " So the weekday may explain part of the gap.")
            checks.append(text)
    if less and gap_days:
        # hardest case for the answer: missing nights with a workout were bad, the rest were not
        b, o = Group(bad_days, minutes), Group(other_days, minutes)
        b.n, b.trained = b.n + gap_trained, b.trained + gap_trained
        o.n += len(gap_days) - gap_trained
        checks.append(f"<b>Could the missing nights change it?</b> In the worst case for this answer, "
                      f"it would be {num(b.rate)}% after bad nights and {num(o.rate)}% after other "
                      "nights. " + ("The answer stays the same." if b.rate < o.rate and chance(b, o) < CLEAR
                                    else "So the missing nights could change the answer."))
    checks.append("<b>Is sleep the cause?</b> These numbers cannot show that. Other things, such as "
                  "illness, stress or a late night out, can change both sleep and training.")
    out.append("<h2>Can you trust this?</h2><ul>" + "".join(f"<li>{c}</li>" for c in checks) + "</ul>")

    # Assumptions
    notes = ["The sleep date is the morning you woke up. A workout counts if it is on that same date.",
             "A day with two or more workouts counts as one day trained. Its minutes are added up.",
             f"A night of exactly {BAD_BELOW} hours is not a bad night."]
    if gap_days:
        notes.append(f"Days without a sleep measurement: {len(gap_days):,}. "
                     f"Of these, days you trained: {gap_trained:,}.")
    if today in sleep:
        end = ("You already trained today." if today in minutes else
               "No workout is recorded yet, so today counts as a day without training for now.")
        notes.append(f"Today, {long_day(today)}, is included. {end}")
    out.append("<h2>How it is counted</h2><ul>" + "".join(f"<li>{n}</li>" for n in notes) + "</ul>")

    html = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Training after a bad night</title><style>{CSS}</style></head><body><main>\n"
            + "\n".join(out) + "\n</main></body></html>\n")
    return html, facts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    html, facts = build(*load(a.data))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(html, encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
