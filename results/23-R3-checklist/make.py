#!/usr/bin/env python3
"""Does the CEO train less after a bad night? Writes index.html and facts.json."""
import argparse
import csv
import html
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

BAD_BELOW = 6.0      # definition in the data guide
MIN_NIGHTS = 10      # fewer nights than this in a group: no verdict
CHANCE_LIMIT = 0.05  # a gap more likely than this by chance: no verdict
BANDS = [(None, 5, "Under 5 hours"), (5, 6, "5 to under 6 hours"),
         (6, 7, "6 to under 7 hours"), (7, None, "7 hours or more")]
MONTHS = ("January February March April May June July August September "
          "October November December").split()


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load(folder):
    today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
    seen = defaultdict(set)
    for r in rows(folder / "sleep.csv"):
        d = date.fromisoformat(r["date"].strip())
        try:
            h = float(r["hours"])
        except (TypeError, ValueError):
            continue                      # no usable number: not measured
        if d <= today and 0 <= h <= 24:
            seen[d].add(h)
    sleep = {d: min(h) for d, h in seen.items() if len(h) == 1}
    conflicts = sorted(d for d, h in seen.items() if len(h) > 1)
    minutes = defaultdict(float)          # one entry per day with a workout
    for r in rows(folder / "workouts.csv"):
        d = date.fromisoformat(r["date"].strip())
        if d <= today:
            minutes[d] += float(r["minutes"] or 0)
    return today, sleep, conflicts, dict(minutes)


def pct(k, n):
    return round(100 * k / n, 2) if n else None


def num(x):
    return f"{x:,.2f}"


def count(n, one, many=None):
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def month_name(m):
    return f"{MONTHS[int(m[5:]) - 1]} {m[:4]}"


def chance(k1, n1, k2, n2):
    """Fisher's exact test, two-sided, in whole numbers."""
    k = k1 + k2
    ways = [math.comb(n1, i) * math.comb(n2, k - i)
            for i in range(max(0, k - n2), min(k, n1) + 1)]
    seen = math.comb(n1, k1) * math.comb(n2, k2)
    return sum(w for w in ways if w <= seen) / math.comb(n1 + n2, k)


def tally(days, trained):
    return sum(d in trained for d in days), len(days)


def analyse(today, sleep, trained, conflicts=()):
    bad = sorted(d for d in sleep if sleep[d] < BAD_BELOW)
    other = sorted(d for d in sleep if sleep[d] >= BAD_BELOW)
    every = list(sleep) + list(trained) + list(conflicts)
    first = min(every) if every else today
    days = [first + timedelta(i) for i in range((today - first).days + 1)]
    missing = [d for d in days if d not in sleep]
    months = []
    for m in sorted({d.isoformat()[:7] for d in days}):
        in_m = lambda ds: [d for d in ds if d.isoformat()[:7] == m]
        months.append((m, tally(in_m(bad), trained), tally(in_m(other), trained)))
    # Other nights, weighted to the weekdays on which the bad nights fell.
    weighted, matched = 0.0, 0
    for w in range(7):
        b = [d for d in bad if d.weekday() == w]
        k, n = tally([d for d in other if d.weekday() == w], trained)
        if b and n:
            weighted += len(b) * k / n
            matched += len(b)
    same_week = round(100 * weighted / matched, 2) if bad and matched == len(bad) else None
    bands = []
    for lo, hi, label in BANDS:
        ds = [d for d in sleep if (lo is None or sleep[d] >= lo) and (hi is None or sleep[d] < hi)]
        bands.append((label, tally(ds, trained)))
    a = dict(first=first, days=days, missing=missing, months=months, bands=bands,
             same_week=same_week, bad=tally(bad, trained), other=tally(other, trained),
             min_bad=sum(trained.get(d, 0) for d in bad) / len(bad) if bad else None,
             min_other=sum(trained.get(d, 0) for d in other) / len(other) if other else None)
    # The parts must add up to the totals.
    assert len(bad) + len(other) + len(missing) == len(days)
    for i, whole in ((1, a["bad"]), (2, a["other"])):
        assert tuple(sum(m[i][j] for m in months) for j in (0, 1)) == whole
    assert tuple(sum(b[1][j] for b in bands) for j in (0, 1)) == \
        tuple(a["bad"][j] + a["other"][j] for j in (0, 1))
    return a


def verdict(a):
    """Returns (state, headline, odds)."""
    (kb, nb), (ko, no) = a["bad"], a["other"]
    if min(nb, no) < MIN_NIGHTS:
        return "few", "There are too few nights to say.", None
    p = chance(kb, nb, ko, no)
    if p >= CHANCE_LIMIT:
        return "unclear", "The data does not show a clear difference.", p
    if kb * no < ko * nb:
        return "less", "Yes. You train less often after a bad night.", p
    return "more", "No. You train more often after a bad night.", p


def bar(label, kn, cls):
    k, n = kn
    if not n:
        return f'<div class="row"><div class="lab">{label}</div><div class="val">No nights measured</div></div>'
    p = pct(k, n)
    return (f'<div class="row"><div class="lab">{label}</div>'
            f'<div class="val"><b>{num(p)}%</b> <span>({k:,} of {count(n, "night")})</span></div>'
            f'<div class="track"><div class="fill {cls}" style="width:{p}%"></div></div></div>')


def cell(kn, empty):
    k, n = kn
    return f"<b>{num(pct(k, n))}%</b><br><span>{k:,} of {n:,}</span>" if n else f"<span>{empty}</span>"


def odds_text(p):
    if p < 0.001:
        return "less than 1 time in 1,000"
    if p < 0.01:
        return "less than 1 time in 100"
    return f"about {max(1, round(100 * p))} times in 100".replace("about 1 times", "about 1 time")


def page(a, today, sleep, conflicts, trained):
    state, headline, p = verdict(a)
    (kb, nb), (ko, no) = a["bad"], a["other"]
    now = today.isoformat()[:7]
    out = [f"<h1>{headline}</h1>"]
    if nb and no:
        out.append(f"<p class='lead'>You trained after <b>{num(pct(kb, nb))}%</b> of bad nights "
                   f"and after <b>{num(pct(ko, no))}%</b> of other nights.</p>")
    out.append(f"<p class='dim'>A bad night is less than {BAD_BELOW:g} hours of sleep. "
               f"{day_name(a['first'])} to {day_name(today)}.</p>")
    out.append("<section><h2>Nights followed by a workout the same day</h2><p class='dim'>Bars run from 0 to 100%.</p>"
               + bar("After a bad night", a["bad"], "bad") + bar("After another night", a["other"], "ok"))
    if nb and no:
        out.append(f"<p>In minutes: <b>{num(a['min_bad'])}</b> minutes of training per day after a bad night, "
                   f"<b>{num(a['min_other'])}</b> after another night. Days without training count as 0.</p>")
    out.append("</section>")

    take = {
        "less": "After a bad night you are less likely to train that day. "
                "This is a link, not proof of a cause: a busy or sick day could spoil both the sleep and the training.",
        "more": "Bad nights and training go together here. This is a link, not proof of a cause: "
                "something else could be behind both.",
        "unclear": "A gap of this size can easily be chance. Do not change your plans because of it.",
        "few": f"At least {MIN_NIGHTS} bad nights and {MIN_NIGHTS} other nights are needed. "
               "Keep measuring and look again later.",
    }[state]
    out.append(f"<section><h2>What this means</h2><p>{take}</p></section>")

    if sleep:
        out.append("<section><h2>By length of the night</h2>"
                   + "".join(bar(l, t, "bad" if hi is not None and hi <= BAD_BELOW else "ok")
                             for (l, t), (_, hi, _) in zip(a["bands"], BANDS)) + "</section>")
    out.append("<section><h2>By month</h2>")
    both = [(b, o) for _, b, o in a["months"] if b[1] and o[1]]
    if both:
        lower = sum(b[0] * o[1] < o[0] * b[1] for b, o in both)
        small = [b[1] for b, _ in both]
        size = f"{min(small)}" if min(small) == max(small) else f"{min(small)} to {max(small)}"
        nights = "night" if max(small) == 1 else "nights"
        out.append(f"<p>You trained less often after bad nights in {lower} of {count(len(both), 'month')}. "
                   f"A month has only {size} bad {nights}, so one month alone proves little.</p>")
    out.append("<table><thead><tr><th>Month</th><th>After a bad night</th><th>After another night</th></tr></thead><tbody>")
    for m, b, o in a["months"]:
        note = f"<br><span>not finished, up to day {today.day}</span>" if m == now else ""
        out.append(f"<tr><th>{month_name(m)}{note}</th><td>{cell(b, 'no bad nights measured')}</td>"
                   f"<td>{cell(o, 'no other nights measured')}</td></tr>")
    out.append("</tbody></table></section>")

    out.append("<section><h2>How sure is this?</h2><ul>")
    if p is not None:
        out.append(f"<li><b>Chance.</b> If sleep and training had no link, a gap at least this large would appear "
                   f"{odds_text(p)}.</li>")
    if a["same_week"] is not None and no:
        out.append(f"<li><b>Weekdays.</b> Some weekdays may have more bad nights and less training. With the same mix of weekdays, "
                   f"the figure for other nights is {num(a['same_week'])}% instead of {num(pct(ko, no))}%.</li>")
    miss = a["missing"]
    if miss:
        km = sum(d in trained for d in miss)
        t = (f"<li><b>Missing nights.</b> Sleep was not measured on {len(miss):,} of {count(len(a['days']), 'day')}. "
             f"These days are left out. You trained on {km:,} of them.")
        if nb:
            t += (f" If all of them had followed bad nights, the figure for bad nights would be "
                  f"{num(pct(kb + km, nb + len(miss)))}%.")
        out.append(t + "</li>")
    else:
        out.append("<li><b>Missing nights.</b> None. Sleep was measured every day.</li>")
    out.append("</ul></section><section><h2>Assumptions</h2><ul>"
               "<li>A night belongs to the day you wake up. A workout counts if it was on that same date.</li>"
               "<li>Two workouts on one day count as one day with training.</li>"
               "<li>A day without a workout line is a day without training.</li>")
    if today in sleep:
        out.append(f"<li>Today, {day_name(today)}, is included and is not over. "
                   + ("It already has a workout.</li>" if today in trained
                      else "It has no workout yet, so it counts as a day without training for now.</li>"))
    if conflicts:
        out.append(f"<li>{count(len(conflicts), 'night has', 'nights have')} two different sleep values in the data "
                   f"and {'is' if len(conflicts) == 1 else 'are'} treated as not measured: "
                   + html.escape(", ".join(map(day_name, conflicts))) + ".</li>")
    out.append("</ul></section>")
    return TEMPLATE.replace("@@BODY@@", "\n".join(out))


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sleep and training</title>
<style>
body{font:17px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1c2430;background:#fff;margin:0}
main{max-width:680px;margin:0 auto;padding:28px 18px 48px}
h1{font-size:1.9rem;line-height:1.2;margin:0 0 12px}
h2{font-size:1.15rem;margin:0 0 10px}
section{margin-top:34px}
p{margin:0 0 10px}
.lead{font-size:1.2rem}
.dim,td span,th span,.val span{color:#586374;font-weight:400}
.row{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px;margin:0 0 14px}
.track{flex:0 0 100%;height:16px;background:#e9edf2;margin-top:4px}
.fill{height:100%}
.bad{background:#c2541b}.ok{background:#2b6ea6}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;vertical-align:top;padding:8px 10px 8px 0;border-bottom:1px solid #dde2e9}
td span,th span{font-size:.88rem}
ul{padding-left:20px;margin:0}li{margin-bottom:8px}
</style></head><body><main>
@@BODY@@
</main></body></html>
"""


def facts(a):
    out = []
    for period, b, o in a["months"] + [("all", a["bad"], a["other"])]:
        for name, kn in (("trained_after_bad_night", b), ("trained_after_other_night", o)):
            if kn[1]:                     # no nights: missing, not zero
                out.append({"measure": name, "period": period, "group": "all", "value": pct(*kn)})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    today, sleep, conflicts, trained = load(args.data)
    a = analyse(today, sleep, trained, conflicts)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(page(a, today, sleep, conflicts, trained), encoding="utf-8")
    (args.out / "facts.json").write_text(json.dumps(facts(a), indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
