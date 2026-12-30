#!/usr/bin/env python3
"""Do I train less after a bad night?  Writes index.html and facts.json.

python3 result/make.py --data <data folder> --out <folder>
"""
import argparse
import csv
import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction
from math import comb
from pathlib import Path

BAD_BELOW = Decimal(6)   # the data guide: a bad night is less than 6 hours
CLEAR = Fraction(5, 100)  # a gap luck gives less often than this is called clear
MONTHS = ("January February March April May June July August September "
          "October November December").split()


# ---------- reading ----------
def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def number(text):
    try:
        n = Decimal(text)
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def load(folder):
    today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
    sleep, workouts, notes = {}, [], []
    later = unread = repeated = 0
    for r in rows(folder / "sleep.csv"):
        day, hours = date.fromisoformat(r["date"]), number(r["hours"])
        if day > today:
            later += 1
        elif hours is None:
            unread += 1
        else:
            repeated += day in sleep
            sleep[day] = hours
    for r in rows(folder / "workouts.csv"):
        day = date.fromisoformat(r["date"])
        if day > today:
            later += 1
        else:
            workouts.append((day, number(r["minutes"])))
    if later:
        notes.append(f"Left out because they are dated after today: {count(later, 'line')}.")
    if unread:
        notes.append(f"Sleep lines without a usable number, treated as not measured: {unread}.")
    if repeated:
        notes.append(f"Sleep lines that repeat a date: {repeated}. The last line for the date is used.")
    return today, sleep, workouts, notes


# ---------- numbers and words ----------
def two(x):
    x = Fraction(x)
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def show(x):
    return f"{two(x):,.2f}"


def count(n, word):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def pct(part, whole):
    return Fraction(100 * part, whole) if whole else None


def rate(part, whole):
    return f"{part:,} of {whole:,} ({show(pct(part, whole))}%)" if whole else "no such nights"


def month_name(key):
    y, m = key.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def luck(a, n, b, m):
    """Fisher's exact test, two sided: a of n against b of m."""
    k, total = a + b, comb(n + m, a + b)
    ways = [comb(n, i) * comb(m, k - i) for i in range(max(0, k - m), min(n, k) + 1)]
    here = comb(n, a) * comb(m, b)
    return Fraction(sum(w for w in ways if w <= here), total)


# ---------- the work ----------
def split(nights, sleep, hit):
    """(hits, nights) for bad nights, then for other nights."""
    out = []
    for bad in (True, False):
        chosen = [d for d in nights if (sleep[d] < BAD_BELOW) == bad]
        out += [sum(hit(d) for d in chosen), len(chosen)]
    return out


def bar(label, part, whole, colour):
    p = pct(part, whole)
    width = show(p) if p is not None else "0"
    return (f'<div class="bar"><div class="lab"><span>{label}</span><b>{rate(part, whole)}</b></div>'
            f'<div class="track"><i class="{colour}" style="width:{width}%"></i></div></div>')


def build(folder):
    today, sleep, workouts, notes = load(folder)
    nights = sorted(sleep)
    trained = {d for d, _ in workouts}
    months = sorted({d.isoformat()[:7] for d in list(sleep) + list(trained)})
    facts = []

    def fact(measure, period, value):
        if value is not None:
            facts.append({"measure": measure, "period": period, "group": "all",
                          "value": float(two(value))})

    def summary(period):
        inside = lambda d: period == "all" or d.isoformat()[:7] == period
        ns = [d for d in nights if inside(d)]
        a, n, b, m = split(ns, sleep, trained.__contains__)
        hours = Fraction(sum(sleep[d] for d in ns)) / len(ns) if ns else None
        made = sum(inside(d) for d, _ in workouts)
        fact("trained_after_bad_night", period, pct(a, n))
        fact("trained_after_other_night", period, pct(b, m))
        fact("hours_slept", period, hours)
        fact("workouts", period, made)
        return a, n, b, m, hours, made

    a, n, b, m, hours, made = summary("all")
    by_month = [(k, summary(k)) for k in months]

    # The answer in words
    detail = ""
    if not n or not m:
        kind = "bad nights" if not n else "other nights"
        verdict = "There is not enough data to say."
        detail = f"There are no measured {kind}, so there is nothing to compare."
        p = None
    else:
        p = luck(a, n, b, m)
        gap = pct(a, n) - pct(b, m)
        if p < CLEAR:
            verdict = "Yes, you train less after a bad night." if gap < 0 else \
                      "No, you train more after a bad night."
        else:
            verdict = "It is not clear. The difference could be luck."
        detail = (f"You trained on {show(pct(a, n))}% of the days after a bad night, "
                  f"and on {show(pct(b, m))}% of the days after other nights.")

    h = [f"<h1>{verdict}</h1>", f'<p class="lead">{detail}</p>']
    if nights:
        h.append(f'<p class="quiet">{count(len(nights), "measured night")}, {day_name(nights[0])} to '
                 f"{day_name(nights[-1])}. A bad night is less than {BAD_BELOW} hours.</p>")
    h.append('<section><h2>Days with a workout</h2>'
             + bar("After a bad night", a, n, "bad") + bar("After other nights", b, m, "ok") + "</section>")

    # Can it be trusted?
    if p is not None:
        checks = []
        if p < Fraction(1, 1000):
            chance = "less than 1 time in 1,000"
        elif p < Fraction(1, 100):
            chance = "less than 1 time in 100"
        else:
            chance = f"about {int(p * 100 + Fraction(1, 2))} times in 100"
        checks.append(f"<b>Luck:</b> if sleep made no difference, a gap this big would come up {chance}.")
        both = [(pct(s[0], s[1]), pct(s[2], s[3])) for _, s in by_month if s[1] and s[3]]
        if len(both) > 1:
            low = sum(x < y for x, y in both)
            checks.append(f"<b>Month by month:</b> you trained less often after bad nights in {low} of "
                          f"{len(both)} months that had both kinds of night.")
        # The same weekdays: what other nights would lead us to expect
        week = {w: split([d for d in nights if d.weekday() == w], sleep, trained.__contains__)
                for w in range(7)}
        usable = [v for v in week.values() if v[1] and v[3]]
        if usable:
            expected = sum(Fraction(v[1] * v[2], v[3]) for v in usable)
            checks.append(f"<b>Day of the week:</b> at your usual rate for the same weekdays, "
                          f"{count(sum(v[1] for v in usable), 'bad night')} would give about "
                          f"{int(expected + Fraction(1, 2))} training days. "
                          f"You had {sum(v[0] for v in usable)}.")
        if all(x is not None for _, x in workouts):
            total = {d: Fraction(0) for d in nights}
            for d, x in workouts:
                if d in total:
                    total[d] += Fraction(x)
            t = [sum(total[d] for d in nights if (sleep[d] < BAD_BELOW) == bad) for bad in (True, False)]
            checks.append(f"<b>Minutes:</b> you trained {show(t[0] / n)} minutes a day on average after a "
                          f"bad night, and {show(t[1] / m)} after other nights. Days without a workout "
                          f"count as 0.")
        limit = ("This shows that the two go together. It does not prove that the bad night is the "
                 "cause. A busy or sick day could lead to both." if p < CLEAR else
                 "More measured nights are needed before you rely on this.")
        h.append("<section><h2>Can you trust this?</h2><ul>" + "".join(f"<li>{c}</li>" for c in checks)
                 + f"</ul><p>{limit}</p></section>")

    # Hours of sleep in steps of one hour around the limit
    if nights:
        L = BAD_BELOW
        steps = [(None, L - 1), (L - 1, L), (L, L + 1), (L + 1, L + 2), (L + 2, None)]
        out = []
        for lo, hi in steps:
            inside = [d for d in nights if (lo is None or sleep[d] >= lo) and (hi is None or sleep[d] < hi)]
            label = (f"Less than {hi} hours" if lo is None else f"{lo} hours or more" if hi is None
                     else f"{lo} to under {hi} hours")
            out.append(bar(label, sum(d in trained for d in inside), len(inside),
                           "bad" if hi is not None and hi <= L else "ok"))
        h.append("<section><h2>By hours of sleep</h2><p>How often you trained on the day after "
                 "each length of night.</p>" + "".join(out) + "</section>")

    # The day after that
    one = timedelta(days=1)
    na, nn, nb, nm = split([d for d in nights if d + one < today], sleep, lambda d: d + one in trained)
    if nn and nm:
        q = luck(na, nn, nb, nm)
        less = pct(na, nn) < pct(nb, nm)
        if q >= CLEAR:
            say = "There is no clear difference one day later."
        elif less:
            say = "You still train less one day later."
        else:
            say = "You train more one day later."
        h.append(f"<section><h2>One day later</h2><p>{say} This looks at workouts on the next date, "
                 "for days that are finished.</p>" + bar("After a bad night", na, nn, "bad")
                 + bar("After other nights", nb, nm, "ok") + "</section>")

    # Months
    this_month = today.isoformat()[:7]

    def cells(name, s):
        cell = lambda x, y: f"{show(pct(x, y))}%<small>{x:,} of {y:,}</small>" if y else "–"
        slept = show(s[4]) if s[4] is not None else "–"
        return (f'<tr><th scope="row">{name}</th><td>{cell(s[0], s[1])}</td><td>{cell(s[2], s[3])}</td>'
                f"<td>{slept}</td><td>{s[5]:,}</td></tr>")
    body = "".join(cells(month_name(k) + ("<small>not finished</small>" if k == this_month else ""), s)
                   for k, s in by_month)
    h.append('<section><h2>Month by month</h2><table><thead><tr><th scope="col">Month</th>'
             '<th scope="col">Trained after bad night</th><th scope="col">Trained after other night</th>'
             '<th scope="col">Hours slept per night</th><th scope="col">Workouts</th></tr></thead><tbody>'
             + body + "</tbody><tfoot>" + cells("All", (a, n, b, m, hours, made)) + "</tfoot></table>"
             "<p class=\"quiet\">One month has few bad nights, so one workout more or less changes its "
             "percent a lot.</p></section>")

    # Assumptions
    unmeasured = len(trained - set(sleep))
    span = (nights[-1] - nights[0]).days + 1 - len(nights) if nights else 0
    say = ["The day after a night is the day you woke up. A workout counts when it has that same date.",
           "A day with two workouts counts as one training day. The workout totals count both.",
           "The time of a workout is not recorded. A workout before you slept, just after midnight, "
           "would look the same.",
           f"Nights that were not measured are left out of the comparison: {count(span, 'night')} between the first and "
           f"last measured night. {count(unmeasured, 'training day')} had no measured night before "
           "and appear only in the workout totals."]
    if today in sleep and today not in trained:
        bad = sleep[today] < BAD_BELOW
        x, y = (a, n - 1) if bad else (b, m - 1)
        text = (f"Today, {day_name(today)}, is counted as a day without a workout so far.")
        if y:
            text += (f" Without today, the number for {'bad' if bad else 'other'} nights "
                     f"would be {show(pct(x, y))}%.")
        say.append(text)
    h.append("<section><h2>How this was counted</h2><ul>" + "".join(f"<li>{x}</li>" for x in say + notes)
             + "</ul></section>")
    return PAGE.replace("@@BODY@@", "\n".join(h)), facts


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Do I train less after a bad night?</title>
<style>
body{margin:0;background:#fff;color:#1c2430;font:17px/1.5 system-ui,sans-serif}
main{max-width:680px;margin:0 auto;padding:28px 16px 48px}
h1{font-size:1.9rem;line-height:1.2;margin:0 0 12px}
h2{font-size:1.2rem;margin:0 0 10px}
.lead{font-size:1.15rem;margin:0 0 8px}
.quiet{color:#566072;font-size:.92rem}
section{margin-top:34px}
ul{padding-left:20px;margin:0}li{margin-bottom:8px}
.bar{margin:0 0 14px}
.lab{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px}
.track{background:#e9ecf1;height:16px;margin-top:4px}
.track i{display:block;height:100%}
.bad{background:#b4481e}.ok{background:#2b6a8f}
table{border-collapse:collapse;width:100%;font-size:.88rem;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:7px 4px;border-bottom:1px solid #dde1e8;vertical-align:top}
th:first-child{text-align:left}
thead th{vertical-align:bottom;font-size:.8rem;line-height:1.25}
tbody th{font-weight:400}tfoot td,tfoot th{font-weight:700}
small{display:block;color:#566072;font-weight:400}
</style></head><body><main>
@@BODY@@
</main></body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    page, facts = build(args.data)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(page, encoding="utf-8")
    (args.out / "facts.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
