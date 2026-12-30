#!/usr/bin/env python3
"""Monday page: is the month going well?

python3 result/make.py --data <data folder> --out <folder>
Writes index.html and facts.json. Standard library only.
"""
import argparse
import calendar
import csv
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path

BAD_NIGHT = Decimal(6)      # definition in the data guide: less than 6 hours
EARLY_DAYS = 7              # before this day of the month, pace says little
WEEKS_SHOWN = 6
MONTHS = ("January February March April May June July August September "
          "October November December").split()
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
CENT = Decimal("0.01")
ZERO = Decimal(0)


# ---------- reading ----------

def rows(folder, name):
    path = folder / name
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in r.items()
                 if not isinstance(v, list)} for r in csv.DictReader(f)]


def ym(d):
    return f"{d.year:04d}-{d.month:02d}"


def month_range(first, last):
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def live_lines(lines):
    """Apply corrections and deletions. Returns the lines that count, each with
    'sign' (-1 for money back) and 'warnings' found on the way."""
    by_id, warnings = {}, []
    for ln in lines:
        if ln["id"] in by_id:
            warnings.append(f"Line {ln['id']} appears twice. The last one was used.")
        by_id[ln["id"]] = ln
    void = {ln["refers_to"] for ln in by_id.values() if ln["type"] == "deleted"}
    replaced = {}
    for ln in by_id.values():
        if ln["type"] not in ("correction", "deleted"):
            continue
        target = ln["refers_to"]
        if target not in by_id:
            warnings.append(f"Line {ln['id']} changes line {target or '(empty)'}, "
                            "which does not exist.")
        elif ln["type"] == "deleted" and ln["id"] in void:
            continue                       # the deletion itself was deleted
        elif target in replaced:
            old = by_id[replaced[target]]
            warnings.append(f"Line {target} was changed twice, by {old['id']} and "
                            f"{ln['id']}. The later one was used.")
            if (ln["recorded"], lines.index(ln)) > (old["recorded"], lines.index(old)):
                replaced[target] = ln["id"]
        else:
            replaced[target] = ln["id"]
    winners = set(replaced.values())
    out = []
    for ln in by_id.values():
        if ln["type"] == "deleted" or ln["id"] in replaced:
            continue
        if ln["type"] not in ("purchase", "refund", "correction"):
            warnings.append(f"Line {ln['id']} has an unknown type and was left out.")
            continue
        if (ln["type"] == "correction" and ln["id"] not in winners
                and ln["refers_to"] in by_id):
            continue
        # a corrected refund is still a refund
        root, seen = ln, set()
        while (root["type"] == "correction" and root["refers_to"] in by_id
               and root["id"] not in seen):
            seen.add(root["id"])
            root = by_id[root["refers_to"]]
        out.append(dict(ln, sign=-1 if root["type"] == "refund" else 1))
    return out, warnings


def add_up(lines, rates):
    """(month, category) -> DOP, or None when a line cannot be changed to pesos."""
    sums, warnings = defaultdict(lambda: ZERO), []
    for ln in lines:
        month = ln["date"][:7]
        rate = Decimal(1) if ln["currency"] == "DOP" else (
            rates.get(month) if ln["currency"] == "USD" else None)
        key = (month, ln["category"])
        if rate is None or not ln["amount"]:
            ln["dop"] = None
            sums[key] = None
            warnings.append(f"Line {ln['id']} has no usable amount or rate, so totals "
                            "that need it are not shown.")
            continue
        ln["dop"] = Decimal(ln["amount"]) * rate * ln["sign"]
        if sums[key] is not None:
            sums[key] += ln["dop"]
    return sums, warnings


def total(values):
    values = list(values)
    return None if any(v is None for v in values) else sum(values, ZERO)


# ---------- writing numbers and dates ----------

def r2(x):
    return Decimal(x).quantize(CENT, ROUND_HALF_UP) + ZERO


def num(x, none="not known"):
    return none if x is None else f"{r2(x):,.2f}"


def pct(x):
    return f"{r2(x):,.2f}%"


def count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def goal_num(x):
    return f"{x.normalize():f}"


def month_name(m):
    y, mm = m.split("-")
    return f"{MONTHS[int(mm) - 1]} {y}"


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1][:3]}"


def cap(s):
    return s[:1].upper() + s[1:]


def join_and(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ---------- the work ----------

def load(folder):
    today = date.fromisoformat((folder / "today.txt").read_text("utf-8-sig").strip())
    t, now = today.isoformat(), ym(today)
    warnings = []

    all_lines = rows(folder, "purchases.csv")
    lines = [r for r in all_lines
             if r["recorded"] <= t and (r["type"] == "deleted" or r["date"] <= t)]
    if len(lines) < len(all_lines):
        warnings.append(f"{count(len(all_lines) - len(lines), 'money line')} dated after "
                        "today: left out.")
    rates = {r["month"]: Decimal(r["usd_to_dop"])
             for r in rows(folder, "rates.csv") if r["usd_to_dop"]}
    live, w = live_lines(lines)
    warnings += w
    sums, w = add_up(live, rates)
    warnings += w

    # the same totals as they stood 7 days ago, to show late changes
    before = (today - timedelta(days=7)).isoformat()
    old_live, _ = live_lines([r for r in lines if r["recorded"] <= before])
    old_sums, _ = add_up(old_live, rates)

    budget = {(r["month"], r["category"]): Decimal(r["amount_dop"])
              for r in rows(folder, "budget.csv") if r["amount_dop"]}

    sleep = {}
    for r in rows(folder, "sleep.csv"):
        if not r["hours"] or r["date"] > t:
            continue
        h = Decimal(r["hours"])
        if not 0 <= h <= 24:
            warnings.append(f"Sleep on {r['date']} is not possible ({r['hours']} hours) "
                            "and was left out.")
            continue
        if r["date"] in sleep:
            warnings.append(f"Sleep on {r['date']} appears twice. The last one was used.")
        sleep[r["date"]] = h
    workouts = [r for r in rows(folder, "workouts.csv") if r["date"] <= t]
    goals = {r["goal"]: Decimal(r["value"]) for r in rows(folder, "goals.csv")
             if r["value"]}

    seen = ([k[0] for k in sums] + [k[0] for k in budget] + [d[:7] for d in sleep]
            + [w["date"][:7] for w in workouts] + [now])
    months = month_range(min(seen), now)
    cats = sorted({c for m, c in list(sums) + list(budget) if m in months})
    used = {(ln["date"][:7], ln["category"]) for ln in lines if ln["type"] != "deleted"}
    for c in cats:
        have = [m for m in months[:-1] if (m, c) in used]
        gaps = [m for m in months[:-1] if (m, c) not in used]
        if gaps and len(have) > len(gaps):
            warnings.append(f"No {c} line at all in {join_and([month_name(m) for m in gaps])}. "
                            "It counts as 0.00, but maybe something was not written down.")
    return dict(today=today, now=now, warnings=warnings, live=live, sums=sums,
                old_sums=old_sums, budget=budget, sleep=sleep, workouts=workouts,
                goals=goals, months=months, cats=cats)


def health(D, wanted):
    """Sleep and training for the days where wanted(day) is true."""
    nights = {d: h for d, h in D["sleep"].items() if wanted(d)}
    trained = {w["date"] for w in D["workouts"]}
    bad = [d for d, h in nights.items() if h < BAD_NIGHT]
    other = [d for d, h in nights.items() if h >= BAD_NIGHT]
    hit = [sum(d in trained for d in g) for g in (bad, other)]
    share = [Decimal(100 * n) / len(g) if g else None for n, g in zip(hit, (bad, other))]
    return dict(nights=len(nights), hours=sum(nights.values(), ZERO),
                avg=sum(nights.values(), ZERO) / len(nights) if nights else None,
                bad=len(bad), other=len(other), bad_hit=hit[0], other_hit=hit[1],
                bad_pct=share[0], other_pct=share[1],
                workouts=sum(wanted(w["date"]) for w in D["workouts"]))


def analyse(D):
    facts = []

    def fact(measure, period, group, value):
        if value is not None:
            facts.append(dict(measure=measure, period=period, group=group,
                              value=float(r2(value))))

    S, B = D["sums"], D["budget"]
    D["money"], D["health"] = {}, {}
    for m in D["months"]:
        table = []
        for c in D["cats"]:
            spent, b = S.get((m, c), ZERO), B.get((m, c))
            over = None if b is None or spent is None else max(ZERO, spent - b)
            table.append(dict(cat=c, spent=spent, budget=b, over=over))
            fact("spent", m, c, spent)
            fact("budget", m, c, b)
            fact("over_budget", m, c, over)
        D["money"][m] = dict(rows=table, total=total(r["spent"] for r in table))
        fact("spent", m, "all", D["money"][m]["total"])
    D["cat_total"] = {c: total(S.get((m, c), ZERO) for m in D["months"]) for c in D["cats"]}
    for c, v in D["cat_total"].items():
        fact("spent", "all", c, v)
    D["grand"] = total(D["cat_total"].values())
    fact("spent", "all", "all", D["grand"])

    for m in D["months"] + ["all"]:
        h = health(D, lambda d: m == "all" or d[:7] == m)
        D["health"][m] = h
        fact("hours_slept", m, "all", h["avg"])
        fact("workouts", m, "all", h["workouts"])
        fact("trained_after_bad_night", m, "all", h["bad_pct"])
        fact("trained_after_other_night", m, "all", h["other_pct"])
    return facts


# ---------- the page ----------

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f5f7;color:#1c2430;
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:20px 14px 50px}
h1{font-size:1.7rem;line-height:1.2;margin:.1em 0 .3em}h2{font-size:1.2rem;margin:0 0 .5em}
section{background:#fff;border:1px solid #dfe3e8;border-radius:10px;padding:16px;margin:14px 0}
p{margin:.4em 0}.soft{color:#5a6573;font-size:.92rem}ul{margin:.3em 0;padding-left:1.2em}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin:14px 0}
.card{background:#fff;border:1px solid #dfe3e8;border-top:5px solid #8a94a1;border-radius:10px;padding:14px}
.card h2{font-size:1rem;margin:0}.big{font-size:1.45rem;font-weight:700;line-height:1.25;margin:.2em 0}
.tag{font-weight:700}.good{border-top-color:#1b7f4b}.warn{border-top-color:#b36b00}.bad{border-top-color:#b3261e}
.tag.good{color:#1b7f4b}.tag.warn{color:#8f5600}.tag.bad{color:#b3261e}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:7px 8px;border-bottom:1px solid #e8ebef;text-align:right;white-space:nowrap}
th{font-size:.85rem;color:#5a6573}th:first-child,td:first-child{text-align:left}
tr.sum td{font-weight:700}td.l,th.l{text-align:left}
.bar{position:relative;height:12px;background:#e6e9ed;border-radius:6px;margin:2px 0 12px}
.bar i{display:block;height:100%;border-radius:6px;background:#1b7f4b}.bar i.warn{background:#d08000}
.bar i.bad{background:#b3261e}.bar b{position:absolute;top:-3px;width:2px;height:18px;background:#1c2430}
.row{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
details{border-top:1px solid #e8ebef;padding:8px 0}summary{cursor:pointer;font-weight:600}
svg{width:100%;height:auto;display:block}
"""


def tag(kind, text):
    return f'<span class="tag {kind}">{escape(text)}</span>'


def table(head, body, left=()):
    def cells(t, r):
        return "".join(f'<{t}{" class=l" if i in left else ""}>{c}</{t}>'
                       for i, c in enumerate(r))
    out = "".join(f'<tr{" class=sum" if r and r[0] == "Total" else ""}>{cells("td", r)}</tr>'
                  for r in body)
    return f'<div class="scroll"><table><tr>{cells("th", head)}</tr>{out}</table></div>'


def money_table(money):
    body = [[escape(cap(r["cat"])), num(r["spent"]), num(r["budget"], "no budget set"),
             num(r["over"], "–")] for r in money["rows"]]
    body.append(["Total", num(money["total"]), "", ""])
    return table(["Category", "Spent", "Budget", "Over budget"], body)


def sleep_chart(D, y, m, length):
    """One bar for each night, a dot for each day with a workout."""
    goal = D["goals"].get("hours_of_sleep_per_night")
    trained = {w["date"] for w in D["workouts"]}
    w, top, base = 20, 10, 130
    hours = [h for d, h in D["sleep"].items() if d[:7] == D["now"]]
    scale = (base - top) / float(max(hours + [goal or ZERO, Decimal(9)]))
    out = []
    for n in range(1, length + 1):
        d = date(y, m, n)
        x, h = 26 + (n - 1) * w, D["sleep"].get(d.isoformat())
        if h is not None:
            t = float(h) * scale
            colour = "#b3261e" if h < BAD_NIGHT else "#5b7fa6"
            out.append(f'<rect x="{x}" y="{base - t:.1f}" width="14" height="{t:.1f}" '
                       f'fill="{colour}"><title>{day_name(d)}: {h} hours</title></rect>')
        if d.isoformat() in trained:
            out.append(f'<circle cx="{x + 7}" cy="{base + 11}" r="4.5" fill="#1b7f4b"/>')
        if n == 1 or n % 5 == 0:
            out.append(f'<text x="{x + 7}" y="{base + 32}" font-size="12" '
                       f'text-anchor="middle" fill="#5a6573">{n}</text>')
    width = 26 + length * w + 4
    if goal:
        gy = base - float(goal) * scale
        out.append(f'<line x1="22" x2="{width}" y1="{gy:.1f}" y2="{gy:.1f}" '
                   f'stroke="#1c2430" stroke-dasharray="4 3"/><text x="2" y="{gy + 4:.1f}" '
                   f'font-size="12" fill="#1c2430">{goal_num(goal)}</text>')
    return (f'<svg viewBox="0 0 {width} 168" role="img" aria-label="Hours slept each '
            f'night and days with a workout">{"".join(out)}</svg>')


def page(D):
    today, now = D["today"], D["now"]
    y, m, day = today.year, today.month, today.day
    length = calendar.monthrange(y, m)[1]
    left = length - day
    short = MONTHS[m - 1]
    money, h = D["money"][now], D["health"][now]
    done = D["months"][:-1]
    passed = Decimal(day) / length
    todo, cards, states = [], [], []

    # --- money
    planned = [r for r in money["rows"] if r["budget"] is not None]
    known = [r for r in planned if r["spent"] is not None]
    unknown = len(known) < len(planned)
    over = sorted((r for r in known if r["over"] > 0), key=lambda r: -r["over"])
    fast = [r for r in known if not r["over"] and r["spent"] > r["budget"] * passed]
    free = [r for r in money["rows"] if r["budget"] is None and r["spent"] != 0]
    p_spent, p_budget = total(r["spent"] for r in planned), total(r["budget"] for r in planned)
    if not planned:
        kind, text = "", "No budget set"
    elif over:
        kind, text = "bad", f"Over budget in {len(over)} of {len(planned)} categories"
    elif unknown:
        kind, text = "", "Not known"
    elif day < EARLY_DAYS:
        kind, text = "", "Too early to judge"
    elif fast:
        kind, text = "warn", "Spending faster than the month"
    else:
        kind, text = "good", "On track"
    states.append(("money", kind))
    body = ""
    if planned and p_spent is not None:
        gap = p_budget - p_spent
        body = (f"<p>In the categories with a budget: {num(p_spent)} of {num(p_budget)}, so "
                f"{num(abs(gap))} {'left' if gap >= 0 else 'too much'}.</p>")
    cards.append((kind, "Money", f"{num(money['total'])} DOP spent", text, body))
    for r in over:
        name = escape(cap(r["cat"]))
        lines = [ln for ln in D["live"] if ln["date"][:7] == now
                 and ln["category"] == r["cat"] and ln["dop"] is not None]
        big = max(lines, key=lambda ln: (ln["dop"], ln["id"]))
        times = sum(1 for q in done for x in D["money"][q]["rows"]
                    if x["cat"] == r["cat"] and x["over"])
        had = sum(1 for q in done for x in D["money"][q]["rows"]
                  if x["cat"] == r["cat"] and x["over"] is not None)
        past = (f" It was also over budget in {times} of {count(had, 'finished month')}."
                if times else "")
        todo.append(f"<b>{name} is {num(r['over'])} DOP over budget.</b> Biggest line: "
                    f"{escape(big['item'])}, {num(big['dop'])}, on "
                    f"{day_name(date.fromisoformat(big['date']))}.{past}")
    if fast:
        todo.append("<b>Go slowly on " + join_and([escape(r["cat"]) for r in fast]) + ".</b> " +
                    " ".join(f"{escape(cap(r['cat']))} has {num(r['budget'] - r['spent'])} "
                             "DOP left." for r in fast) +
                    f" There {'is' if left == 1 else 'are'} {count(left, 'day')} to go.")

    # --- sleep
    goal = D["goals"].get("hours_of_sleep_per_night")
    if h["avg"] is None:
        kind, text = "", "No nights measured yet"
    elif goal is None:
        kind, text = "", "No goal set"
    elif h["avg"] >= goal:
        kind, text = "good", "On track"
    else:
        kind, text = "bad", "Below your goal"
        if left:
            need = (goal * (h["nights"] + left) - h["hours"]) / left
            if need <= goal + 2:
                todo.append(f"<b>Sleep about {num(need)} hours a night.</b> That average over "
                            f"the last {count(left, 'night')} brings {short} up to "
                            f"your goal of {goal_num(goal)}.")
            else:
                todo.append(f"<b>The sleep goal is out of reach for {short}.</b> Aim for "
                            f"{goal_num(goal)} hours each night from now on.")
    states.append(("sleep", kind))
    cards.append((kind, "Sleep", f"{num(h['avg'])} hours a night" if h["nights"] else "–", text,
                  (f"<p>Goal: {goal_num(goal)}. " if goal is not None else "<p>") +
                  f"Bad nights (less than 6 hours): {h['bad']} of {h['nights']} measured.</p>"))

    # --- training
    goal = D["goals"].get("workouts_per_week")
    body = ""
    if goal is None:
        kind, text = "", "No goal set"
    else:
        by_now, needed = goal * day / 7, math.ceil(goal * length / 7)
        ok = h["workouts"] >= by_now
        kind, text = ("good", "On track") if ok else (
            ("", "Too early to judge") if day < EARLY_DAYS else ("bad", "Behind your goal"))
        body = (f"<p>Goal: {goal_num(goal)} a week. That is {num(by_now)} by today and "
                f"{needed} for the whole month.</p>")
        more = needed - h["workouts"]
        if kind == "bad" and left:
            todo.append(f"<b>Do {count(more, 'more workout')} in the next "
                        f"{count(left, 'day')}.</b> Then {short} ends on your goal.")
    states.append(("training", kind))
    cards.append((kind, "Training", count(h["workouts"], "workout"), text, body))

    # --- headline
    judged = [s for s in states if s[1]]
    good = [s for s in judged if s[1] == "good"]
    if day < EARLY_DAYS:
        head = f"{short} has just started: too early to judge"
    elif not judged:
        head = f"{short}: not enough data to judge"
    elif len(good) == len(judged):
        head = f"Yes, {short} is going well"
    elif not good:
        head = (f"No, {short} is not going well" if any(s[1] == "bad" for s in judged)
                else f"{short} needs care")
    else:
        head = (f"{short} is going partly well: "
                f"{join_and([s[0] for s in good])} on track")
    P = [f"<p class=soft>{DAYS[today.weekday()]} {day} {month_name(now)} · day {day} of "
         f"{length} · all money in Dominican pesos (DOP)</p><h1>{escape(head)}</h1>"]
    if day < EARLY_DAYS and done:
        P.append(f"<p>Look at how {month_name(done[-1])} ended in “Every month” below.</p>")
    P.append('<div class="cards">' + "".join(
        f'<div class="card {k}"><h2>{t}</h2><p class=big>{b}</p><p>{tag(k, s)}</p>{x}</div>'
        for k, t, b, s, x in cards) + "</div>")
    if todo:
        P.append("<section><h2>What to act on</h2><ul>" +
                 "".join(f"<li>{t}</li>" for t in todo) + "</ul></section>")

    # --- budget detail
    bars = []
    for r in sorted(planned, key=lambda r: (-(r["spent"] or 0) / r["budget"]
                                            if r["budget"] else 0, r["cat"])):
        if r["spent"] is None:
            continue
        k = ("bad", "over budget") if r in over else (
            ("warn", "faster than the month") if r in fast else ("good", "on track"))
        used = r["spent"] / r["budget"] * 100 if r["budget"] else Decimal(100 if r["over"] else 0)
        gap = (f"{num(r['over'])} over" if r["over"] else f"{num(r['budget'] - r['spent'])} left")
        bars.append(f'<div class=row><span><b>{escape(cap(r["cat"]))}</b> {tag(*k)}</span>'
                    f'<span>{num(r["spent"])} of {num(r["budget"])} · {gap}</span></div>'
                    f'<div class=bar><i class={k[0]} style="width:{min(100, max(0, used)):.1f}%">'
                    f'</i><b style="left:{passed * 100:.1f}%"></b></div>')
    P.append(f"<section><h2>{short} budget</h2>" + "".join(bars))
    if bars:
        P.append(f"<p class=soft>The black line shows how much of the month has passed: "
                 f"{pct(passed * 100)}.</p>")
    for r in free:
        P.append(f"<p><b>{escape(cap(r['cat']))}</b> has no budget. Spent so far: "
                 f"{num(r['spent'])}.</p>")
    same = [total([ln["dop"] for ln in D["live"]
                   if ln["date"][:7] == q and int(ln["date"][8:]) <= day]) for q in done]
    if done and None not in same and money["total"] is not None:
        avg = sum(same, ZERO) / len(same)
        gap = money["total"] - avg
        P.append(f"<p>Everything together: {num(money['total'])} up to day {day}. "
                 f"The {'month' if len(done) == 1 else f'average of the {len(done)} months'} before, "
                 f"up to the same day, is "
                 f"{num(avg)}. So {short} is {num(abs(gap))} "
                 f"{'higher' if gap > 0 else 'lower'}.</p>")
    P.append("</section>")

    # --- sleep and training
    P.append(f"<section><h2>Sleep and training in {short}</h2>" + sleep_chart(D, y, m, length) +
             "<p class=soft>Bars: hours slept. Red: a bad night. No bar: not measured. "
             "Green dot: a day with a workout. Dashed line: your sleep goal.</p>")
    a, body = D["health"]["all"], []
    for label, x in ((f"{short} so far", h), ("All months", a)):
        body.append([label] + [f"{pct(x[k + '_pct'])} ({x[k + '_hit']} of {x[k]})"
                               if x[k] else "no such nights" for k in ("bad", "other")])
    P.append("<p><b>Do you still train after a bad night?</b> Part of days with a workout:</p>" +
             table(["", "After a bad night", "After another night"], body))
    if a["bad"] and a["other"]:
        diff = a["other_pct"] - a["bad_pct"]
        P.append("<p>Over all months you trained " +
                 ("just as often after a bad night." if diff == 0 else
                  f"{'less' if diff > 0 else 'more'} often after a bad night.") +
                 " This shows that they happen together, not that one causes the other.</p>")
    P.append("</section>")

    # --- weeks
    monday, body = today - timedelta(days=today.weekday()), []
    first = min([ln["date"] for ln in D["live"]] + list(D["sleep"]) +
                [w["date"] for w in D["workouts"]] + [today.isoformat()])
    for i in range(WEEKS_SHOWN):
        a0 = monday - timedelta(days=7 * i)
        lo, hi = a0.isoformat(), min(a0 + timedelta(days=6), today).isoformat()
        if hi < first:
            break
        x = health(D, lambda d: lo <= d <= hi)
        spent = total(ln["dop"] for ln in D["live"] if lo <= ln["date"] <= hi)
        end = a0 + timedelta(days=6)
        body.append([f"{day_name(a0)} – {day_name(end)}" + (" (so far)" if end > today else ""),
                     num(spent), num(x["avg"], "not measured"), str(x["bad"]),
                     str(x["workouts"])])
    P.append("<section><h2>Week by week</h2>" +
             table(["Monday to Sunday", "Spent", "Hours a night", "Bad nights", "Workouts"], body) +
             "</section>")

    # --- late changes to finished months
    changed = []
    for q in done:
        for c in D["cats"]:
            old, new = D["old_sums"].get((q, c), ZERO), D["sums"].get((q, c), ZERO)
            if None not in (old, new) and r2(old) != r2(new):
                changed.append(f"<li>{month_name(q)}, {escape(c)}: was {num(old)}, now "
                               f"{num(new)}.</li>")
    if changed:
        P.append("<section><h2>Finished months that changed in the last 7 days</h2><ul>" +
                 "".join(changed) + "</ul><p class=soft>A line was added or corrected "
                 "later.</p></section>")

    # --- every month
    P.append("<section><h2>Every month</h2>")
    body = []
    for q in D["months"][::-1] + ["all"]:
        x = D["health"][q]
        body.append(["Total" if q == "all" else month_name(q) + (" (so far)" if q == now else ""),
                     num(D["grand"] if q == "all" else D["money"][q]["total"]),
                     num(x["avg"], "not measured"), str(x["workouts"]),
                     pct(x["bad_pct"]) if x["bad"] else "–",
                     pct(x["other_pct"]) if x["other"] else "–"])
    P.append(table(["Month", "Spent", "Hours a night", "Workouts", "Trained after a bad night",
                    "Trained after another night"], body))
    P.append("<p class=soft>In the Total line, hours and percentages count all nights "
             "together.</p>")
    for q in D["months"][::-1]:
        P.append(f"<details><summary>{month_name(q)}: spending by category</summary>"
                 f"{money_table(D['money'][q])}</details>")
    P.append("<details><summary>All months: spending by category</summary>" +
             table(["Category", "Spent"], [[escape(cap(c)), num(v)] for c, v in
                                           D["cat_total"].items()] +
                   [["Total", num(D["grand"])]]) + "</details>")
    body = [[day_name(date.fromisoformat(ln["date"])), escape(ln["item"]) +
             (" (money back)" if ln["sign"] < 0 else ""), escape(cap(ln["category"])),
             num(ln["dop"])]
            for ln in sorted(D["live"], key=lambda ln: (ln["date"], ln["id"]))
            if ln["date"][:7] == now]
    P.append(f"<details><summary>{short}: every line that was counted</summary>" +
             table(["Day", "Item", "Category", "DOP"], body, left=(1, 2)) + "</details></section>")

    # --- notes
    notes = [
        "Today counts as a full day.",
        "Corrected lines replace the old ones. Deleted lines do not count. Money that came back "
        "is taken off in the month it came back.",
        "Dollars are changed to pesos with the rate of the month of the line.",
        "A category without a budget is never called over budget, and it is not part of the "
        "budget comparison.",
        "“Faster than the month” means: the part of the budget used is larger than the part of "
        "the month that has passed. One big purchase early in the month can cause this.",
        "The workout goal is for a week. For a month it is spread evenly over the days. Two "
        "workouts on one day count as two.",
        "Nights that were not measured are left out of the averages. They are not counted as zero.",
        "“After a bad night” means a workout on the same date you woke up.",
    ]
    known_goals = ("hours_of_sleep_per_night", "workouts_per_week")
    for g, v in D["goals"].items():
        if g not in known_goals:
            notes.append(f"Goal not followed on this page: {escape(g.replace('_', ' '))}, "
                         f"{goal_num(v)}.")
    P.append("<section><h2>How this is counted</h2><ul class=soft>" +
             "".join(f"<li>{n}</li>" for n in notes) + "</ul>")
    if D["warnings"]:
        P.append("<p><b>Please check in the data:</b></p><ul>" +
                 "".join(f"<li>{escape(w)}</li>" for w in dict.fromkeys(D["warnings"])) + "</ul>")
    P.append("</section>")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{escape(head)}</title>'
            f"<style>{CSS}</style></head><body><main>{chr(10).join(P)}</main></body></html>\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    D = load(args.data)
    facts = analyse(D)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(page(D), encoding="utf-8")
    (args.out / "facts.json").write_text(
        "[\n" + ",\n".join(json.dumps(f, ensure_ascii=False) for f in facts) + "\n]\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
