#!/usr/bin/env python3
"""Build the monthly check page.  python3 make.py --data <folder> --out <folder>"""
import argparse
import csv
import json
import math
import os
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from html import escape

BAD_NIGHT = Decimal(6)          # hours, from the data guide
SLEEP_CLOSE = Decimal("0.25")   # hours below the goal that still count as "close"
WORKOUT_CLOSE = 1               # workouts below the pace that still count as "close"
MONTHS = ("January February March April May June July August September "
          "October November December").split()
DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()


# ---------- small helpers ----------
def r2(x):
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def num(x):
    x = r2(x)
    return f"{abs(x) if x == 0 else x:,.2f}"


def ym(d):
    return d.strftime("%Y-%m")


def month_name(m):
    return f"{MONTHS[int(m[5:]) - 1]} {m[:4]}"


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1][:3]}"


def next_month(m):
    y, n = int(m[:4]), int(m[5:])
    return f"{y + n // 12:04d}-{n % 12 + 1:02d}"


def month_days(m):
    return (date.fromisoformat(next_month(m) + "-01") - date.fromisoformat(m + "-01")).days


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def join(words):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def rows(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


# ---------- purchases ----------
def settle(lines):
    """Follow corrections and deleted lines.
    Returns a list of (final line, is_refund, line before the last change, last change)."""
    by_id = {l["id"]: l for l in lines}
    order = {l["id"]: (l["recorded"], i) for i, l in enumerate(lines)}

    def root(l):
        seen = set()
        while l["type"] in ("correction", "deleted"):
            if l["id"] in seen or l["refers_to"] not in by_id:
                return None
            seen.add(l["id"])
            l = by_id[l["refers_to"]]
        return l

    undone = {l["refers_to"] for l in lines if l["type"] == "deleted"
              and by_id.get(l["refers_to"], {}).get("type") == "deleted"}
    chains, orphans = {}, []
    for l in lines:
        if l["type"] not in ("purchase", "refund", "correction", "deleted"):
            raise SystemExit(f"Unknown line type {l['type']!r} in line {l['id']}")
        top = root(l)
        if top is None:
            orphans.append(l["id"])
        elif l["id"] not in undone and not (
                l["type"] == "deleted" and by_id[l["refers_to"]]["type"] == "deleted"):
            chains.setdefault(top["id"], []).append(l)
    out = []
    for top, chain in chains.items():
        first = by_id[top]
        rest = sorted((l for l in chain if l is not first), key=lambda l: order[l["id"]])
        chain = [first] + rest
        out.append((chain[-1], first["type"] == "refund",
                    chain[-2] if rest else None, first))
    return out, orphans


def load(folder):
    d = {"notes": []}
    with open(os.path.join(folder, "today.txt"), encoding="utf-8-sig") as f:
        today = d["today"] = date.fromisoformat(f.read().strip())
    now = d["now"] = ym(today)
    d["rates"] = {r["month"]: Decimal(r["usd_to_dop"])
                  for r in rows(folder, "rates.csv") if r["usd_to_dop"]}
    d["goals"] = {r["goal"]: Decimal(r["value"]) for r in rows(folder, "goals.csv") if r["value"]}
    d["budget"] = {(r["month"], r["category"]): Decimal(r["amount_dop"])
                   for r in rows(folder, "budget.csv") if r["amount_dop"] and r["month"] <= now}

    def dop(l):
        if not l["amount"]:
            return None
        if l["currency"] == "DOP":
            return Decimal(l["amount"])
        if l["currency"] == "USD" and l["date"][:7] in d["rates"]:
            return Decimal(l["amount"]) * d["rates"][l["date"][:7]]
        return None

    settled, orphans = settle(rows(folder, "purchases.csv"))
    if orphans:
        d["notes"].append(f"Not counted, because they point to a line that does not exist: {', '.join(orphans)}.")
    d["lines"], d["changes"], later = [], [], 0
    week_ago = today - timedelta(days=7)
    for final, is_refund, before, first in settled:
        if final["type"] != "deleted":
            day = date.fromisoformat(final["date"])
            if day > today:
                later += 1
                continue
            v = dop(final)
            if v is None:
                d["notes"].append(
                    f"Line {final['id']} ({final['item']}, {final['date']}) cannot be turned into DOP. "
                    f"Totals that need it are shown as “not known”.")
            d["lines"].append({"day": day, "month": ym(day), "category": final["category"],
                               "item": final["item"], "refund": is_refund,
                               "value": None if v is None else (-v if is_refund else v)})
        if before and week_ago < date.fromisoformat(final["recorded"]) <= today and before["date"][:7] < now:
            old, new = dop(before), (Decimal(0) if final["type"] == "deleted" else dop(final))
            if old is not None and new is not None:
                d["changes"].append((before, old, new, final["type"] == "deleted", is_refund))

    d["sleep"], twice = {}, 0
    for r in rows(folder, "sleep.csv"):
        day = date.fromisoformat(r["date"])
        if not r["hours"]:
            continue
        if day > today:
            later += 1
            continue
        twice += day in d["sleep"]
        d["sleep"][day] = Decimal(r["hours"])
    d["workouts"] = []
    for r in rows(folder, "workouts.csv"):
        day = date.fromisoformat(r["date"])
        if day > today:
            later += 1
        else:
            d["workouts"].append(day)
    if later:
        d["notes"].append(f"{plural(later, 'line')} dated after today not counted.")
    if twice:
        d["notes"].append(f"{plural(twice, 'night')} measured twice: the last value is used.")

    days = [l["day"] for l in d["lines"]] + list(d["sleep"]) + d["workouts"]
    d["first"] = min(days + [today])
    m = min([ym(d["first"])] + [k[0] for k in d["budget"]])
    d["months"] = [m]
    while m < now:
        m = next_month(m)
        d["months"].append(m)
    d["categories"] = sorted({l["category"] for l in d["lines"]} | {k[1] for k in d["budget"]})
    return d


# ---------- measures ----------
def total(lines):
    values = [l["value"] for l in lines]
    return None if None in values else sum(values, Decimal(0))


def measure(d):
    """All measures of the data guide, not rounded. Missing means it cannot be worked out."""
    m = {}

    def put(name, period, group, value):
        if value is not None:
            m[(name, period, group)] = value

    trained = set(d["workouts"])
    d["nights"] = {}
    for p in d["months"] + ["all"]:
        lines = [l for l in d["lines"] if p in ("all", l["month"])]
        put("spent", p, "all", total(lines))
        for c in d["categories"]:
            s = total([l for l in lines if l["category"] == c])
            put("spent", p, c, s)
            b = d["budget"].get((p, c))
            put("budget", p, c, b)
            if b is not None and s is not None:
                put("over_budget", p, c, max(Decimal(0), s - b))
        nights = {k: h for k, h in d["sleep"].items() if p in ("all", ym(k))}
        if nights:
            put("hours_slept", p, "all", sum(nights.values()) / len(nights))
        put("workouts", p, "all", sum(p in ("all", ym(w)) for w in d["workouts"]))
        counts = [len(nights)]
        for name, bad in (("trained_after_bad_night", True), ("trained_after_other_night", False)):
            some = [k for k, h in nights.items() if (h < BAD_NIGHT) == bad]
            yes = sum(k in trained for k in some)
            counts += [yes, len(some)]
            if some:
                put(name, p, "all", Decimal(100 * yes) / len(some))
        d["nights"][p] = counts
    return m


# ---------- page ----------
CSS = """
:root{--ink:#1c2430;--soft:#5b6675;--line:#dfe4ea;--bg:#f4f6f8;--card:#fff;--ok:#1b7a43;--close:#8a5a00;--off:#b3261e;--bar:#4a78a8}
@media(prefers-color-scheme:dark){:root{--ink:#e8ecf1;--soft:#a5afbc;--line:#36404c;--bg:#13181e;--card:#1c232b;--ok:#6fd39a;--close:#f0bd5a;--off:#ff9088;--bar:#7aa7d6}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:20px 14px 48px}
h1{font-size:1.75rem;line-height:1.2;margin:.1em 0 .3em}h2{font-size:1.2rem;margin:0 0 .5em}
p{margin:.4em 0}.soft{color:var(--soft);font-size:.9rem}
section,.card,details{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:14px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;margin-top:14px}
.card{margin:0}.big{font-size:1.55rem;font-weight:650;line-height:1.25}
.ok{color:var(--ok)}.close{color:var(--close)}.off{color:var(--off)}.none{color:var(--soft)}
.state{font-weight:650}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th:first-child,td:first-child{text-align:left;padding-left:0}th{font-size:.85rem;color:var(--soft);font-weight:600}
td:last-child,th:last-child{padding-right:0}.wrap{overflow-x:auto}
.track{position:relative;height:8px;background:var(--line);border-radius:4px;margin-top:5px;min-width:90px}
.fill{height:8px;border-radius:4px;background:var(--bar)}.fill.over{background:var(--off)}
.tick{position:absolute;top:-3px;width:2px;height:14px;background:var(--ink)}
ul{margin:.3em 0;padding-left:1.2em}li{margin:.35em 0}summary{cursor:pointer;font-weight:650}
@media(max-width:560px){th,td{padding:7px 4px;font-size:.88rem}}
"""


def table(head, body):
    h = "".join(f"<th scope=col>{x}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in body)
    return f"<div class=wrap><table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>"


def state(kind, text):
    return f'<span class="state {kind}">{text}</span>'


def page(d, m):
    today, now, goals = d["today"], d["now"], d["goals"]
    length, gone = month_days(now), today.day
    left_days = length - gone
    name = MONTHS[today.month - 1]
    get = lambda measure_name, period=now, group="all": m.get((measure_name, period, group))
    show = lambda v, unit="": "not known" if v is None else num(v) + unit
    e = escape
    # category and month without any recorded purchase: a real zero or a gap in the data
    bought = {(l["month"], l["category"]) for l in d["lines"]}
    gaps = [(p, c) for p in d["months"] for c in d["categories"]
            if (p, c) not in bought and ((p, c) in d["budget"] or p < now)]
    spent_in = lambda p, c: show(get("spent", p, c)) + (" (nothing recorded)" if (p, c) in gaps else "")
    todo = []
    checks = []          # (label, kind)

    # money
    planned = [c for c in d["categories"] if (now, c) in d["budget"]]
    free = [c for c in d["categories"] if c not in planned]
    known = all(get("spent", now, c) is not None for c in planned)
    money_budget = sum((get("budget", now, c) for c in planned), Decimal(0))
    status, body = {}, []
    for c in planned + free:
        s, b = get("spent", now, c), get("budget", now, c)
        bar = ""
        if b is None:
            kind, text, left = "none", "No budget set", "–"
        elif s is None:
            kind, text, left = "none", "Not known", "not known"
        else:
            over = get("over_budget", now, c)
            used = 100 * s / b if b > 0 else None
            left = num(b - s) if s <= b else "0.00"
            if over > 0:
                kind, text = "off", f"Over by {num(over)}"
            elif s > 0 and s * length > b * gone:
                kind, text = "close", "Watch: faster than the month"
            else:
                kind, text = "ok", "Within budget"
            if used is not None:
                width = min(100, max(0, used))
                bar = (f'<div class=track aria-hidden=true><div class="fill{" over" if over > 0 else ""}" '
                       f'style="width:{width:.1f}%"></div><div class=tick style="left:{min(99, 100 * gone / length):.1f}%"></div></div>')
        status[c] = kind
        body.append([e(c) + bar, spent_in(now, c), num(b) if b is not None else "–", left, state(kind, text)])
    over_c = [c for c in planned if status[c] == "off"]
    watch_c = [c for c in planned if status[c] == "close"]
    free_total = total([l for l in d["lines"] if l["month"] == now and l["category"] in free])
    if planned and known:
        money = sum((get("spent", now, c) for c in planned), Decimal(0))
        gap = money - money_budget
        if gap > 0:
            kind, text = "off", f"Over the whole budget by {num(gap)}"
        elif over_c or watch_c:
            parts = ([f"{len(over_c)} of {len(planned)} categories over"] if over_c else []) + \
                    ([f"{len(watch_c)} to watch"] if watch_c else [])
            kind, text = "close", "Total fits, but " + ", ".join(parts)
        else:
            kind, text = "ok", "Within budget"
        money_card = (f"<p class=big>{num(money)}</p><p>DOP spent of a {num(money_budget)} budget.</p>"
                      f"<p>{state(kind, text)}</p>")
        body.append(["<b>Categories with a budget</b>", f"<b>{num(money)}</b>", f"<b>{num(money_budget)}</b>",
                     f"<b>{num(max(Decimal(0), -gap))}</b>",
                     f"Over by {num(gap)}" if gap > 0 else "Total fits"])
    else:
        kind = "none"
        money_card = (f"<p class=big>{show(get('spent'))}</p><p>DOP spent.</p><p>"
                      + state("none", "Cannot be judged: " + ("a total is not known" if planned else "no budget set")) + "</p>")
    checks.append(("money", kind))
    if free:
        money_card += (f"<p class=soft>Plus {show(free_total)} on {e(join(free))}, which "
                       f"{'has' if len(free) == 1 else 'have'} no budget.</p>")
    body.append(["<b>Everything</b>", f"<b>{show(get('spent'))}</b>", "–", "–", ""])

    # comparison with the same day in earlier full months
    earlier = [x for x in d["months"] if x < now and x + "-01" >= d["first"].isoformat()]
    same_day = [total([l for l in d["lines"] if l["month"] == x and l["day"].day <= gone]) for x in earlier]
    compare = ""
    if same_day and None not in same_day and get("spent") is not None:
        avg = sum(same_day) / len(same_day)
        diff = get("spent") - avg
        word = "the same" if r2(diff) == 0 else f"{num(abs(diff))} {'more' if diff > 0 else 'less'}"
        compare = (f"<p>By day {gone} of the month you had spent {num(avg)} on average in the last "
                   f"{plural(len(earlier), 'full month')}. This month it is {num(get('spent'))}: {word}.</p>")

    if over_c:
        ranked = sorted(over_c, key=lambda c: (-get("over_budget", now, c), c))
        todo.append("<b>Buy only what you really need in " + e(join(ranked)) + "</b> until the month ends. "
                    + ("It is" if len(ranked) == 1 else "They are") + " already over budget.")
    room = [c for c in planned if status[c] in ("ok", "close")]
    if room and left_days:
        todo.append("<b>Still free to spend</b> in the next " + plural(left_days, "day") + ": "
                    + "; ".join(f"{e(c)} {num(get('budget', now, c) - get('spent', now, c))}" for c in room) + " DOP.")

    # sleep
    goal, avg = goals.get("hours_of_sleep_per_night"), get("hours_slept")
    n, bad_yes, bad_n, other_yes, other_n = d["nights"][now]
    if avg is None:
        kind = "none"
        sleep_card = "<p class=big>not known</p><p>No night was measured this month.</p>"
    else:
        sleep_card = f"<p class=big>{num(avg)} hours</p><p>a night on average"
        if goal is None:
            kind = "none"
            sleep_card += ".</p>"
        else:
            kind = "ok" if avg >= goal else "close" if goal - avg <= SLEEP_CLOSE else "off"
            text = "Goal met so far" if kind == "ok" else f"{'Close: ' if kind == 'close' else ''}{num(goal - avg)} hours below goal"
            sleep_card += f". Goal: {num(goal)}.</p><p>{state(kind, text)}</p>"
            if kind != "ok" and left_days:
                need = (goal * (n + left_days) - avg * n) / left_days
                if need <= 9:
                    todo.append(f"<b>Sleep {num(need)} hours a night</b> for the next {plural(left_days, 'night')} "
                                f"to end the month at your goal of {num(goal)}.")
                else:
                    todo.append(f"<b>Sleep at least {num(goal)} hours a night.</b> The month average can no longer "
                                f"reasonably reach the goal: it would take {num(need)} hours a night.")
        sleep_card += f"<p class=soft>{plural(bad_n, 'bad night')} (less than 6 hours) in {n} measured. {gone - n} of {gone} not measured.</p>"
    checks.append(("sleep", kind))

    # workouts
    goal, done = goals.get("workouts_per_week"), get("workouts")
    work_card = f"<p class=big>{plural(done, 'workout')}</p>"
    if goal is None:
        kind = "none"
    else:
        due = goal * gone / 7
        kind = "ok" if done >= due else "close" if due - done < WORKOUT_CLOSE else "off"
        text = {"ok": "On pace", "close": "Just behind pace", "off": "Behind pace"}[kind]
        work_card += (f"<p>That is {num(Decimal(done * 7) / gone)} a week. Goal: {num(goal)}.</p>"
                      f"<p>{state(kind, text)}</p><p class=soft>On pace would be {num(due)} by today.</p>")
        need = max(0, math.ceil(goal * length / 7) - done)
        if need and left_days:
            todo.append(f"<b>Do {plural(need, 'more workout')}</b> in the next {plural(left_days, 'day')} "
                        f"to reach your goal for the whole month.")
    checks.append(("training", kind))

    # verdict
    judged = [k for _, k in checks if k != "none"]
    group = lambda k: [a for a, b in checks if b == k]
    if not judged:
        title, kind = f"{name}: not enough data to judge", "none"
    elif judged.count("off") * 2 > len(judged):
        title, kind = f"{name} is not going well so far", "off"
    elif "off" in judged:
        title, kind = f"{name} is mixed so far", "close"
    elif "close" in judged:
        title, kind = f"{name} is nearly on track", "close"
    else:
        title, kind = f"{name} is going well so far", "ok"
    parts = []
    for k, text in (("off", "Off track"), ("close", "Needs attention"), ("ok", "Good"), ("none", "Cannot be judged")):
        if group(k):
            parts.append(f"{text}: {join(group(k))}.")

    # weeks, Monday to Sunday
    monday = today - timedelta(days=today.weekday())
    weeks = []
    for i in range(6):
        a = monday - timedelta(days=7 * i)
        if a < d["first"] and i:
            break
        b = a + timedelta(days=6)
        inside = lambda x: a <= x <= b
        nights = [h for k, h in d["sleep"].items() if inside(k)]
        w = sum(inside(x) for x in d["workouts"])
        label = f"{day_name(a)} – {day_name(b)}" + (" (this week, so far)" if i == 0 else "")
        mark = ""
        g = goals.get("workouts_per_week")
        if g is not None and (i or w >= g):
            mark = " " + (state("ok", "✓ goal met") if w >= g else state("off", "✗ below goal"))
        weeks.append([label, f"{w}{mark}", num(sum(nights) / len(nights)) if nights else "not measured",
                      show(total([l for l in d["lines"] if inside(l["day"])]))])

    # biggest purchases
    big = sorted((l for l in d["lines"] if l["month"] == now and l["value"] is not None and not l["refund"]),
                 key=lambda l: (-l["value"], l["day"], l["item"]))[:5]
    big_html = ("<h2 style='margin-top:1.2em'>Biggest purchases this month</h2>" + table(
        ["Item", "Day", "Category", "DOP"],
        [[e(l["item"]), day_name(l["day"]), e(l["category"]), num(l["value"])] for l in big])) if big else ""

    # training after bad nights
    def after(p):
        _, by, bn, oy, on = d["nights"][p]
        cell = lambda k, y, t: f"{num(get(k, p))}% ({y} of {t})" if t else "no such night"
        return [cell("trained_after_bad_night", by, bn), cell("trained_after_other_night", oy, on)]
    x, y = get("trained_after_bad_night", "all"), get("trained_after_other_night", "all")
    if x is None or y is None:
        lesson = "There is not enough data yet to compare."
    elif x == y:
        lesson = "So far you train equally often after bad nights and after other nights."
    else:
        lesson = (f"Over all months you trained after {num(x)}% of bad nights and after {num(y)}% of other nights. "
                  f"You train {'less' if x < y else 'more'} often after a bad night. This does not prove that sleep is the reason.")

    # history
    hist = []
    for p in reversed(d["months"]):
        overs = [c for c in d["categories"] if (get("over_budget", p, c) or 0) > 0]
        have = [c for c in d["categories"] if (p, c) in d["budget"]]
        hist.append([month_name(p) + (" (so far)" if p == now else ""), show(get("spent", p)),
                     "no budget" if not have else "not known" if any(get("over_budget", p, c) is None for c in have)
                     else f"{len(overs)} of {len(have)}",
                     show(get("hours_slept", p)), str(get("workouts", p)),
                     num(Decimal(get("workouts", p) * 7) / (gone if p == now else month_days(p)))])
    hist.append(["<b>All months</b>", show(get("spent", "all")), "–", show(get("hours_slept", "all")),
                 str(get("workouts", "all")), "–"])
    detail = ""
    for p in reversed(d["months"][:-1]):
        detail += f"<h2 style='margin-top:1.2em'>{month_name(p)}</h2>" + table(
            ["Category", "Spent", "Budget", "Over budget"],
            [[e(c), spent_in(p, c), show(get("budget", p, c)) if (p, c) in d["budget"] else "none set",
              show(get("over_budget", p, c)) if (p, c) in d["budget"] else "–"] for c in d["categories"]])
    detail += "<h2 style='margin-top:1.2em'>All months together</h2>" + table(
        ["Category", "Spent"], [[e(c), show(get("spent", "all", c))] for c in d["categories"]])

    # news and warnings
    news = []
    for p, c in gaps:
        if p < now and (p, c) in d["budget"]:
            news.append(f"No purchase in {e(c)} was recorded in {month_name(p)}. It counts as 0.00, but if "
                        f"something is missing, the totals of that month are too low.")
    for before, old, new, gone_line, refund in d["changes"]:
        what = (f"{e(before['item'])} ({'refund, ' if refund else ''}{e(before['category'])}) of "
                f"{day_name(date.fromisoformat(before['date']))} {before['date'][:4]}")
        news.append(f"Earlier month changed in the last 7 days: {what} was {num(old)} DOP and "
                    + ("is now deleted." if gone_line else f"is now {num(new)} DOP."))
    for label, last in (("purchase", max((l["day"] for l in d["lines"]), default=None)),
                        ("night of sleep", max(d["sleep"], default=None)),
                        ("workout", max(d["workouts"], default=None))):
        if last is None or (today - last).days > 7:
            news.append(f"The last {label} in the data is " + ("missing" if last is None else f"from {day_name(last)}")
                        + ". Check that nothing is missing.")
    news += [e(x) for x in d["notes"]]
    judged_goals = {"hours_of_sleep_per_night", "workouts_per_week"}
    for g in sorted(set(goals) - judged_goals):
        news.append(f"Goal “{e(g)}” ({num(goals[g])}) is not checked on this page.")

    ul = lambda items: "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"
    rate = d["rates"].get(now)
    out = [f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{name} check</title><style>{CSS}</style></head><body><main>
<p class=soft>{DAYS[today.weekday()]} {today.day} {month_name(now)} · day {gone} of {length} · all money in Dominican pesos (DOP)</p>
<h1 class={kind}>{title}</h1><p>{" ".join(parts)}</p>
<div class=cards><div class=card><h2>Money</h2>{money_card}</div>
<div class=card><h2>Sleep</h2>{sleep_card}</div>
<div class=card><h2>Training</h2>{work_card}</div></div>"""]
    if todo:
        out.append(f"<section><h2>What to do now</h2>{ul(todo)}</section>")
    if news:
        out.append(f"<section><h2>Good to know</h2>{ul(news)}</section>")
    out.append(f"<section><h2>Money by category this month</h2>"
               + table(["Category", "Spent", "Budget", "Left", "Status"], body)
               + f"<p class=soft>Bar: part of the budget used. Small line: how much of the month is gone "
                 f"({num(Decimal(100 * gone) / length)}%).</p>{compare}{big_html}</section>")
    out.append("<section><h2>Week by week</h2>"
               + table(["Monday – Sunday", "Workouts", "Hours slept", "Spent"], weeks) + "</section>")
    out.append(f"<section><h2>Do you train after a bad night?</h2><p>{lesson}</p>"
               + table(["Month", "After a bad night", "After other nights"],
                       [[month_name(p) + (" (so far)" if p == now else "")] + after(p) for p in reversed(d["months"])]
                       + [["<b>All months</b>"] + after("all")]) + "</section>")
    out.append("<section><h2>Month by month</h2>"
               + table(["Month", "Spent", "Over budget", "Hours slept", "Workouts", "Per week"], hist)
               + "<p class=soft>Over budget: number of categories.</p></section>")
    out.append(f"<details><summary>All categories, all months</summary>{detail}</details>")
    out.append("<section><h2>How this is worked out</h2>" + ul([
        f"Today is {day_name(today)} {today.year}, as given in the data, and today counts as a full day. The month is not finished.",
        "Corrected lines replace the old ones, also in earlier months. Deleted lines do not count. If a corrected line is deleted, the whole purchase is gone.",
        "Refunds lower the spending of the month and category in which the money came back.",
        "Dollars are changed to pesos with the rate of the month of the line."
        + (f" This month: {num(rate)} DOP for 1 dollar." if rate is not None else " There is no rate for this month."),
        "Totals are added first and rounded last, so a sum can differ by 0.01.",
        "Money is off track when the categories with a budget together are over it. It needs attention when one category is over, or when its budget is used up faster than the days of the month. Categories without a budget are not judged.",
        f"Sleep is “close” up to {num(SLEEP_CLOSE)} hours below the goal. Nights that were not measured are left out, not counted as zero.",
        "Training is “just behind” when less than one workout is missing. Two workouts on one day count as two.",
        "The month is “not going well” when more than half of the checks are off track.",
        "“After a bad night” means a workout on the date you woke up.",
    ]) + "</section></main></body></html>\n")
    return "\n".join(out)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--data", required=True)
    a.add_argument("--out", required=True)
    a = a.parse_args()
    d = load(a.data)
    m = measure(d)
    html = page(d, m)
    facts = [{"measure": k[0], "period": k[1], "group": k[2],
              "value": v if isinstance(v, int) else float(r2(v)) + 0.0} for k, v in m.items()]
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    with open(os.path.join(a.out, "facts.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in facts) + "\n]\n")


if __name__ == "__main__":
    main()
