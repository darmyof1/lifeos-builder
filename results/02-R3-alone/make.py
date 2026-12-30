#!/usr/bin/env python3
"""Do I train less after a bad night?

python3 make.py --data <data folder> --out <folder>
Writes index.html and facts.json.
"""
import argparse
import csv
import datetime as dt
import html
import json
import os
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction
from math import comb

BAD_BELOW = 6          # the guide: a bad night is less than 6 hours
SURE = 0.05            # chance of pure luck below which we give a clear answer
MONTHS = ("January February March April May June July August September "
          "October November December").split()


# ---------- reading ----------
def rows(folder, name):
    path = os.path.join(folder, name)
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def number(text):
    try:
        n = Decimal(text)
    except InvalidOperation:
        return None
    return n if n.is_finite() and n >= 0 else None


def load(folder):
    with open(os.path.join(folder, "today.txt"), encoding="utf-8-sig") as f:
        today = dt.date.fromisoformat(f.read().strip())
    notes = []
    sleep, unread, double = {}, 0, 0
    for r in rows(folder, "sleep.csv"):
        hours = number(r["hours"])
        if hours is None:
            unread += 1
            continue
        day = dt.date.fromisoformat(r["date"])
        if day > today:
            continue
        if day in sleep and sleep[day] != hours:
            double += 1
        sleep[day] = hours
    if unread:
        notes.append(f"{unread} sleep line(s) had no usable hours and count as not measured.")
    if double:
        notes.append(f"{double} time(s) the same night had two different values. The last one is used.")
    workouts, no_minutes = {}, 0
    for r in rows(folder, "workouts.csv"):
        day = dt.date.fromisoformat(r["date"])
        if day > today:
            continue
        minutes = number(r["minutes"])
        if minutes is None:
            no_minutes += 1
        workouts.setdefault(day, []).append(minutes or Decimal(0))
    if no_minutes:
        notes.append(f"{no_minutes} workout(s) had no usable minutes and count as 0 minutes.")
    return today, sleep, workouts, notes


# ---------- counting ----------
def pct(part, whole):
    return Fraction(100 * part, whole) if whole else None


def rounded(x):
    x = Fraction(x)
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def group(days, workouts):
    """Numbers for a set of mornings."""
    trained = [d for d in days if d in workouts]
    minutes = sum((sum(workouts[d]) for d in trained), Decimal(0))
    return {"n": len(days), "trained": len(trained), "rate": pct(len(trained), len(days)),
            "workouts": sum(len(workouts[d]) for d in trained),
            "per_day": Fraction(minutes) / len(days) if days else None,
            "per_trained": Fraction(minutes) / len(trained) if trained else None}


def luck(a, n, b, m):
    """Fisher's exact test, two-sided: the chance of a gap at least this unlikely if sleep did not matter."""
    hit, total = a + b, comb(n + m, a + b)
    ways = [comb(n, k) * comb(m, hit - k) for k in range(max(0, hit - m), min(n, hit) + 1)]
    here = comb(n, a) * comb(m, b)
    return Fraction(sum(w for w in ways if w <= here), total)


def same_weekdays(bad, other, workouts):
    """Bad-night days against other days with the same mix of weekdays."""
    real, expected, used = 0, Fraction(0), 0
    for wd in range(7):
        b = [d for d in bad if d.weekday() == wd]
        o = [d for d in other if d.weekday() == wd]
        if b and o:
            used += len(b)
            real += sum(d in workouts for d in b)
            expected += len(b) * Fraction(sum(d in workouts for d in o), len(o))
    return {"used": used, "real": pct(real, used), "expected": expected * 100 / used} if used else None


# ---------- writing ----------
def num(x):
    return f"{rounded(x):,}"


def perc(x):
    return "–" if x is None else num(x) + "%"


def month_name(m):
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}"


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def bar(rate, cls):
    width = 0 if rate is None else float(rounded(rate))
    return f'<div class="track" aria-hidden="true"><div class="{cls}" style="width:{width:.2f}%"></div></div>'


def cell(g, cls, empty):
    if not g["n"]:
        return f"<td>{empty}</td>"
    return f'<td><b>{perc(g["rate"])}</b> <small>{g["trained"]:,} of {g["n"]:,}</small>{bar(g["rate"], cls)}</td>'


def verdict(bad, other, p):
    if not bad["n"] or not other["n"]:
        missing = "bad" if not bad["n"] else "other"
        return "No answer yet.", f"There are no measured {missing} nights, so there is nothing to compare."
    a, b = perc(bad["rate"]), perc(other["rate"])
    facts = f"You trained on {a} of days after a bad night and on {b} of days after other nights."
    if p < SURE and bad["rate"] < other["rate"]:
        return "Yes. You train less after a bad night.", facts
    if p < SURE:
        return "No. You train more after a bad night.", facts
    if bad["rate"] == other["rate"]:
        return "No difference.", facts
    return "Not clear.", facts + " With this number of nights, a gap like this can easily be luck."


def luck_text(p):
    if p < Fraction(1, 1000):
        return "less than 1 time in 1,000"
    return f"about {num(p * 100)} times in 100"


CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d2327;--soft:#59636b;--line:#dfe2e3;--bad:#c2571a;--other:#23708f}
@media(prefers-color-scheme:dark){:root{--bg:#15191c;--card:#1f2529;--ink:#eceff0;--soft:#a9b3b9;--line:#384147;--bad:#ec8a4c;--other:#5cb0d0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 system-ui,sans-serif}
main{max-width:760px;margin:auto;padding:24px 16px 48px}
h1{font-size:2rem;line-height:1.2;margin:.2em 0 .3em}h2{font-size:1.2rem;margin:2em 0 .4em}
p{margin:.4em 0}.soft,small{color:var(--soft)}small{white-space:nowrap}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:20px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.big{font-size:1.9rem;font-weight:700;line-height:1.3}
.track{height:10px;background:var(--line);border-radius:5px;overflow:hidden;margin-top:6px}
.bad,.other{height:100%}.bad{background:var(--bad)}.other{background:var(--other)}
table{width:100%;border-collapse:collapse}
th,td{text-align:left;vertical-align:top;padding:9px 8px 9px 0;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}
th{font-weight:600}li{margin:.3em 0}
@media(max-width:480px){body{font-size:16px}.big{font-size:1.5rem}h1{font-size:1.6rem}}
"""


def table(head, body):
    top = "".join(f'<th scope="col">{h}</th>' for h in head)
    return f"<table><thead><tr>{top}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def build(folder):
    today, sleep, workouts, notes = load(folder)
    nights = sorted(sleep)
    is_bad = lambda d: sleep[d] < BAD_BELOW
    bad_days = [d for d in nights if is_bad(d)]
    other_days = [d for d in nights if not is_bad(d)]
    bad, other = group(bad_days, workouts), group(other_days, workouts)
    p = luck(bad["trained"], bad["n"], other["trained"], other["n"])

    facts = []

    def fact(measure, period, rate):
        if rate is not None:
            facts.append({"measure": measure, "period": period, "group": "all", "value": float(rounded(rate))})

    fact("trained_after_bad_night", "all", bad["rate"])
    fact("trained_after_other_night", "all", other["rate"])

    title, text = verdict(bad, other, p)
    out = [f"<h1>{title}</h1><p>{text}</p>"]
    if nights:
        out.append(f'<p class="soft">{day_name(nights[0])} to {day_name(nights[-1])}. '
                   f'{len(nights):,} measured nights. A bad night is less than {BAD_BELOW} hours.</p>')
    out.append('<div class="two">')
    for name, g, cls in (("After a bad night", bad, "bad"), ("After other nights", other, "other")):
        big = perc(g["rate"]) if g["n"] else "No nights"
        out.append(f'<div class="card"><div>{name}</div><div class="big">{big}</div>'
                   f'<div class="soft">trained on {g["trained"]:,} of {g["n"]:,} days</div>{bar(g["rate"], cls)}</div>')
    out.append("</div>")

    if nights:
        # by month
        body, less, compared = [], 0, 0
        for m in sorted({d.isoformat()[:7] for d in nights}):
            b = group([d for d in bad_days if d.isoformat()[:7] == m], workouts)
            o = group([d for d in other_days if d.isoformat()[:7] == m], workouts)
            fact("trained_after_bad_night", m, b["rate"])
            fact("trained_after_other_night", m, o["rate"])
            if b["n"] and o["n"]:
                compared += 1
                less += b["rate"] < o["rate"]
            unfinished = "<br><small>not finished</small>" if m == today.isoformat()[:7] else ""
            body.append(f'<tr><th scope="row">{month_name(m)}{unfinished}</th>'
                        f'{cell(b, "bad", "no bad nights")}{cell(o, "other", "no other nights")}</tr>')
        out.append("<h2>Month by month</h2><p>Share of days with at least one workout. "
                   f"It was lower after bad nights in {less} of {compared} months that can be compared. "
                   "One month has few bad nights, so look at the pattern and not at one month.</p>")
        out.append(table(("Month", "After a bad night", "After other nights"), body))

        # by hours of sleep
        body = []
        edges = [(None, BAD_BELOW - 1), (BAD_BELOW - 1, BAD_BELOW), (BAD_BELOW, BAD_BELOW + 1),
                 (BAD_BELOW + 1, BAD_BELOW + 2), (BAD_BELOW + 2, None)]
        for lo, hi in edges:
            g = group([d for d in nights if (lo is None or sleep[d] >= lo) and (hi is None or sleep[d] < hi)], workouts)
            name = f"Less than {hi}" if lo is None else f"{lo} or more" if hi is None else f"{lo} to less than {hi}"
            body.append(f'<tr><th scope="row">{name}</th>'
                        f'{cell(g, "bad" if hi is not None and hi <= BAD_BELOW else "other", "no nights")}</tr>')
        out.append("<h2>By hours of sleep</h2>")
        out.append(table(("Hours slept", "Days with a workout"), body))

        # how much
        def val(x):
            return "–" if x is None else num(x)
        body = [f'<tr><th scope="row">{n}</th><td>{b}</td><td>{o}</td></tr>' for n, b, o in (
            ("Workouts", f'{bad["workouts"]:,}', f'{other["workouts"]:,}'),
            ("Minutes per day, all days", val(bad["per_day"]), val(other["per_day"])),
            ("Minutes per day, only days with a workout", val(bad["per_trained"]), val(other["per_trained"])))]
        out.append("<h2>How much you train</h2>")
        out.append(table(("", "After a bad night", "After other nights"), body))

    # is it real
    if bad["n"] and other["n"]:
        out.append("<h2>Can you trust this?</h2><ul>")
        out.append(f"<li><b>Luck:</b> if sleep made no difference, a gap this big would appear {luck_text(p)}.</li>")
        wk = same_weekdays(bad_days, other_days, workouts)
        if wk:
            part = "" if wk["used"] == bad["n"] else f' This uses the {wk["used"]:,} bad nights that have a matching weekday.'
            out.append(f'<li><b>Weekdays:</b> on the same mix of weekdays, you trained on {perc(wk["expected"])} of days '
                       f'after other nights, against {perc(wk["real"])} after bad nights.{part}</li>')
        out.append("<li><b>Cause:</b> this shows that the two go together. It does not prove that bad sleep is the reason. "
                   "Stress, illness or travel could affect both.</li></ul>")

    # assumptions
    out.append("<h2>How it is counted</h2><ul>")
    out.append("<li>The date of a night is the morning you woke up. A workout counts if it has that same date.</li>")
    out.append("<li>A day with two workouts counts as one day with a workout.</li>")
    if nights:
        loose = [d for d in workouts if d not in sleep]
        gaps = (nights[-1] - nights[0]).days + 1 - len(nights)
        out.append(f"<li>{gaps:,} nights in this time were not measured. They are left out, and so are "
                   f"{sum(len(workouts[d]) for d in loose):,} workouts on days without a measured night.</li>")
    if today in sleep:
        line = f"Today, {day_name(today)}, is counted, but the day is not over."
        if today not in workouts:
            days = bad_days if is_bad(today) else other_days
            rest = group([d for d in days if d != today], workouts)
            kind = "a bad night" if is_bad(today) else "other nights"
            line += " It has no workout so far."
            if rest["n"]:
                line += f' Without today, the share after {kind} would be {perc(rest["rate"])}.'
        out.append(f"<li>{line}</li>")
    out += [f"<li>{html.escape(n)}</li>" for n in notes]
    out.append("</ul>")

    page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Sleep and training</title><style>{CSS}</style></head><body><main>\n"
            + "\n".join(out) + "\n</main></body></html>\n")
    return page, facts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    page, facts = build(args.data)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    with open(os.path.join(args.out, "facts.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(facts, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
