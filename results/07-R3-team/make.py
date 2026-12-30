#!/usr/bin/env python3
"""Do I train less after a bad night?
Usage: python3 make.py --data <data folder> --out <folder>"""
import argparse
import csv
import datetime as dt
import html
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from math import comb
from pathlib import Path

BAD_BELOW = Decimal(6)   # the guide: a bad night is less than 6 hours
CLEAR = Fraction(5, 100)  # a gap is "clear" if luck gives it less than 5% of the time


def read(folder, name):
    with open(folder / name, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def round_to(x, places=2):
    x = Fraction(x)
    d = Decimal(x.numerator) / Decimal(x.denominator)
    return d.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def num(x, places=2):
    return f"{round_to(x, places):,}"


def plural(n, word):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def month_name(m):
    y, n = m.split("-")
    names = ("January February March April May June July August "
             "September October November December").split()
    return f"{names[int(n) - 1]} {y}"


def fisher(a, n1, b, n2):
    """Two-sided Fisher exact test: chance of a gap at least this unusual."""
    k = a + b
    ways = [comb(n1, i) * comb(n2, k - i) for i in range(max(0, k - n2), min(k, n1) + 1)]
    here = comb(n1, a) * comb(n2, b)
    return Fraction(sum(w for w in ways if w <= here), sum(ways))


class Group:
    """Mornings after one kind of night."""

    def __init__(self, days, minutes):
        self.n = len(days)
        self.trained = sum(d in minutes for d in days)
        # days with a known workout length; None means a length is missing
        self.lengths = [minutes[d] for d in days if minutes.get(d) is not None]

    @property
    def length(self):
        return sum(self.lengths, Fraction(0)) / len(self.lengths)

    @property
    def pct(self):
        return Fraction(100 * self.trained, self.n) if self.n else None

    def cell(self):
        if not self.n:
            return "no such nights"
        return f"{num(self.pct)}%<small>{self.trained:,} of {self.n:,}</small>"


def load(folder):
    today = dt.date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
    sleep, minutes = {}, {}
    for r in read(folder, "sleep.csv"):
        if not r["date"] or not r["hours"]:
            continue  # not measured
        d, h = dt.date.fromisoformat(r["date"]), Decimal(r["hours"])
        if sleep.get(d, h) != h:
            sys.exit(f"sleep.csv has two different values for {d}. Please correct it.")
        if d <= today:
            sleep[d] = h
    for r in read(folder, "workouts.csv"):
        if not r["date"]:
            continue
        d = dt.date.fromisoformat(r["date"])
        if d <= today:
            old = minutes.get(d, Fraction(0))
            minutes[d] = None if old is None or not r["minutes"] else old + Fraction(r["minutes"])
    return today, sleep, minutes


def verdict(bad, other):
    """Headline, chance sentence, p-value. All follow from the counts."""
    if not bad.n and not other.n:
        return "There is not enough data to answer yet.", "There are no measured nights to compare.", None
    if not bad.n or not other.n:
        kind = "bad" if not bad.n else "other"
        return "There is not enough data to answer yet.", f"There are no measured {kind} nights to compare.", None
    p = fisher(bad.trained, bad.n, other.trained, other.n)
    if p >= CLEAR:
        return ("There is no clear difference so far.",
                "This gap is not clear enough to rule out luck, so the data does not settle the question.", p)
    if bad.pct < other.pct:
        head = "Yes. You train less often after a bad night."
    else:
        head = "No. You train more often after a bad night."
    return head, ("Luck alone is an unlikely reason for this gap. But it shows a link, "
                  "not that sleep is the cause."), p


def build(today, sleep, minutes):
    e = html.escape

    def split(days):
        days = list(days)
        return (Group([d for d in days if sleep[d] < BAD_BELOW], minutes),
                Group([d for d in days if sleep[d] >= BAD_BELOW], minutes))

    bad, other = split(sleep)
    months = sorted({d.isoformat()[:7] for d in sleep})
    by_month = [(m, *split(d for d in sleep if d.isoformat()[:7] == m)) for m in months]

    facts = []
    for period, b, o in by_month + [("all", bad, other)]:
        for name, g in (("trained_after_bad_night", b), ("trained_after_other_night", o)):
            if g.n:
                facts.append({"measure": name, "period": period, "group": "all",
                              "value": float(round_to(g.pct))})

    head, chance, p = verdict(bad, other)
    out = [f"<h1>{head}</h1>"]
    for label, g, css in (("After a bad night", bad, "bad"), ("After other nights", other, "other")):
        if g.n:
            out.append(
                f'<div class="row"><p><b>{label}</b> you trained on {g.trained:,} of '
                f'{plural(g.n, "day")}: <strong>{num(g.pct)}%</strong></p>'
                f'<div class="track"><div class="{css}" style="width:{num(g.pct)}%"></div></div></div>')
        else:
            out.append(f'<p><b>{label}:</b> no measured nights.</p>')
    if bad.n and other.n and bad.pct == other.pct:
        out.append("<p>The two shares are the same. This does not prove that sleep makes no difference.</p>")
    elif bad.n and other.n:
        gap = num(abs(bad.pct - other.pct), 0)
        unit = "point" if gap == "1" else "points"
        out.append(f"<p>The gap is about {gap} percentage {unit}. {chance}</p>")
    else:
        out.append(f"<p>{chance}</p>")
    if bad.lengths and other.lengths:
        out.append(
            "<h2>How long you train</h2><p>On the days you did train, you trained for "
            f"{num(bad.length)} minutes on average after a bad night and "
            f"{num(other.length)} minutes after other nights "
            f"(from {plural(len(bad.lengths), 'day')} and {plural(len(other.lengths), 'day')}).</p>")

    if by_month:
        out.append("<h2>Month by month: share of days with a workout</h2>")
        both = [(b, o) for _, b, o in by_month if b.n and o.n]
        if len(both) > 1:
            up = bad.pct > other.pct
            count = sum((b.pct > o.pct) if up else (b.pct < o.pct) for b, o in both)
            now = [m for m, b, o in by_month if b.n and o.n and m == today.isoformat()[:7]]
            so_far = ", counting this month so far" if now else ""
            out.append(f"<p>The share was {'higher' if up else 'lower'} after bad nights in "
                       f"{count} of {len(both)} months{so_far}. "
                       "One month has few bad nights, so do not read much into "
                       "changes from month to month.</p>")
        out.append('<table><thead><tr><th scope="col">Month</th><th scope="col">After a bad night</th>'
                   '<th scope="col">After other nights</th></tr></thead><tbody>')
        for m, b, o in by_month:
            note = "<small>not finished</small>" if m == today.isoformat()[:7] else ""
            out.append(f'<tr><th scope="row">{month_name(m)}{note}</th><td>{b.cell()}</td><td>{o.cell()}</td></tr>')
        out.append(f'</tbody><tfoot><tr><th scope="row">All</th><td>{bad.cell()}</td>'
                   f"<td>{other.cell()}</td></tr></tfoot></table>")

    notes = ["A bad night is less than 6 hours of sleep. Exactly 6 hours is not a bad night.",
             "The workout must be on the day you woke up from that night. "
             "Two workouts on one day count as one day with training."]
    if sleep:
        first = min(sleep)
        span = (today - first).days + 1
        missing = [first + dt.timedelta(i) for i in range(span) if first + dt.timedelta(i) not in sleep]
        if missing:
            notes.append(f"{plural(len(missing), 'day')} of {span:,} had no sleep measurement and "
                         f"are left out. You trained on {sum(d in minutes for d in missing):,} of them.")
        if today in sleep and today not in minutes:
            notes.append(f"Today ({today}) is included. It has no workout so far, so the share after "
                         f"{'bad' if sleep[today] < BAD_BELOW else 'other'} nights may still go up.")
    no_length = sum(minutes.get(d, 0) is None for d in sleep)
    if no_length:
        notes.append(f"{plural(no_length, 'day')} with a missing workout length: left out of the average minutes.")
    if p is not None:
        size = "less than 0.01%" if p * 100 < Fraction(1, 100) else f"{num(p * 100)}%"
        notes.append(f"Luck check: if sleep and training had no link, a gap this big or more unusual would come up "
                     f"{size} of the time (Fisher exact test). "
                     "Below 5%, we say the gap is clear. The check assumes that one day does not affect the next, "
                     "which may not be fully true.")
    out.append("<h2>How this was counted</h2><ul>" + "".join(f"<li>{e(n)}</li>" for n in notes) + "</ul>")
    period = f"{min(sleep)} to {today}" if sleep else f"Up to {today}"
    return PAGE.replace("@PERIOD@", period).replace("@BODY@", "\n".join(out)), facts


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Do I train less after a bad night?</title>
<style>
body{font:17px/1.5 system-ui,sans-serif;color:#1d2529;background:#fff;max-width:40rem;margin:0 auto;padding:1.25rem}
h1{font-size:1.8rem;line-height:1.2;margin:.3rem 0 1.4rem}
h2{font-size:1.15rem;margin:2.2rem 0 .4rem}
p{margin:.4rem 0}
.top{color:#56636a;font-size:.95rem}
.row{margin:0 0 1.2rem}
.row strong{font-size:1.25rem;white-space:nowrap}
.track{height:1.1rem;background:#e8ecee}
.track div{height:100%}
.bad{background:#c2541b}
.other{background:#2b6f8a}
table{border-collapse:collapse;width:100%;margin-top:.8rem;font-variant-numeric:tabular-nums}
th,td{padding:.45rem .3rem;border-bottom:1px solid #d5dbde;text-align:right;vertical-align:top}
th:first-child{text-align:left}
tbody th{font-weight:400}
tfoot th,tfoot td{font-weight:700;border-bottom:0}
small{display:block;color:#56636a;font-weight:400;font-size:.85rem}
li{margin:.3rem 0}
ul{padding-left:1.2rem}
</style></head><body>
<p class="top">Do I train less after a bad night? @PERIOD@</p>
@BODY@
</body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    page, facts = build(*load(a.data))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page, encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
