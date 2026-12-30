#!/usr/bin/env python3
"""Builds index.html and facts.json from a data folder. Standard library only."""
import argparse
import calendar
import csv
import json
import math
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from pathlib import Path

HOME = "DOP"
BAD_NIGHT = Decimal(6)
MIN_DAYS = 7
SLEEP_GOAL = "hours_of_sleep_per_night"
WORKOUT_GOAL = "workouts_per_week"
MONTHS = ("January February March April May June July August September "
          "October November December").split()
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


# ---------- reading ----------
def rows(folder, name):
    path = folder / name
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in r.items() if isinstance(v, str) or v is None}
                for r in csv.DictReader(f)]


def dec(text):
    try:
        value = Decimal(text)
    except (InvalidOperation, TypeError):
        return None
    return value if value.is_finite() else None


# ---------- money ----------
def effective_lines(purchases):
    """The lines that count, each as (date, category, signed amount, currency).

    A chain is a purchase or refund and every correction or deletion that leads
    to it. The last entry of the chain decides. Refunds stay refunds when corrected.
    """
    purchases = sorted(purchases, key=lambda r: r["recorded"])  # stable: keeps file order
    by_id = {r["id"]: r for r in purchases}
    undone = {r["refers_to"] for r in purchases if r["type"] == "deleted"
              and by_id.get(r["refers_to"], {}).get("type") == "deleted"}
    chains = {}
    for r in purchases:
        if r["id"] in undone:
            continue
        root, seen = r, set()
        while root["type"] in ("correction", "deleted") and root["refers_to"] in by_id \
                and root["id"] not in seen:
            seen.add(root["id"])
            root = by_id[root["refers_to"]]
        if r["type"] == "deleted" and by_id.get(r["refers_to"], {}).get("type") == "deleted":
            continue  # this line only undoes a deletion
        chains.setdefault(root["id"], (root, []))[1].append(r)
    out = []
    for root, chain in chains.values():
        last = chain[-1]
        if last["type"] == "deleted":
            continue
        amount = dec(last["amount"])
        if amount is not None and root["type"] == "refund":
            amount = -amount
        out.append((last["date"], last["category"], amount, last["currency"]))
    return out


def to_home(lines, rates):
    """(date, category, DOP or None when it cannot be converted)"""
    out = []
    for day, cat, amount, currency in lines:
        if amount is not None and currency != HOME:
            rate = rates.get(day[:7]) if currency == "USD" else None
            amount = amount * rate if rate is not None else None
        out.append((day, cat, amount))
    return out


def total(money, start="", end="9999", cat=None):
    """Sum for start <= date <= end; None when any part is unknown."""
    result = Decimal(0)
    for day, c, amount in money:
        if start <= day <= end and (cat is None or c == cat):
            if amount is None:
                return None
            result += amount
    return result


# ---------- small helpers ----------
def r2(x):
    x = Decimal(x).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return x if x else Decimal("0.00")


def num(x, missing="missing"):
    return missing if x is None else f"{r2(x):,.2f}"


def plain(x):
    """A goal as he wrote it: 7, 7.5"""
    return f"{Decimal(x).normalize():f}"


def month_name(m):
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}"


def short_day(d):
    return f"{d.day} {MONTHS[d.month - 1][:3]}"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def month_length(m):
    return calendar.monthrange(int(m[:4]), int(m[5:7]))[1]


def signed(x, unit=""):
    return "the same" if r2(x) == 0 else f"{num(abs(x))}{unit} {'more' if x > 0 else 'less'}"


# ---------- all figures ----------
class Figures:
    def __init__(self, folder):
        self.today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
        t = self.t = self.today.isoformat()
        self.month = t[:7]
        self.day = self.today.day
        self.length = month_length(self.month)
        self.left = self.length - self.day
        self.rates = {r["month"]: dec(r["usd_to_dop"]) for r in rows(folder, "rates.csv")}

        raw = rows(folder, "purchases.csv")
        known = [r for r in raw if r["recorded"] <= t]
        self.ignored = len(raw) - len(known)
        lines = to_home(effective_lines(known), self.rates)
        self.money = [x for x in lines if x[0] <= t]
        self.ignored += len(lines) - len(self.money)
        self.unknown = sum(1 for x in self.money if x[2] is None)
        week_ago = (self.today - timedelta(days=7)).isoformat()
        self.money_before = to_home(effective_lines([r for r in known if r["recorded"] <= week_ago]), self.rates)

        self.budget = {}
        for r in rows(folder, "budget.csv"):
            value = dec(r["amount_dop"])
            if value is not None and r["month"] <= self.month:
                self.budget[r["month"], r["category"]] = value

        self.sleep = {}
        for r in rows(folder, "sleep.csv"):
            value = dec(r["hours"])
            if value is not None and r["date"] <= t:
                self.sleep[r["date"]] = value
        self.workouts = [r["date"] for r in rows(folder, "workouts.csv") if r["date"] <= t]
        self.trained = set(self.workouts)
        self.goals = {r["goal"]: dec(r["value"]) for r in rows(folder, "goals.csv")}

        days = [x[0] for x in self.money] + list(self.sleep) + self.workouts
        self.first = min(days + [t])
        self.months = sorted({d[:7] for d in days} | {m for m, _ in self.budget} | {self.month})
        self.cats = sorted({x[1] for x in self.money} | {c for _, c in self.budget})

    def hours(self, start, end):
        values = [h for d, h in self.sleep.items() if start <= d <= end]
        return (sum(values) / len(values) if values else None), len(values)

    def count(self, start, end):
        return sum(1 for d in self.workouts if start <= d <= end)

    def after(self, bad, start, end):
        nights = [d for d, h in self.sleep.items() if start <= d <= end and (h < BAD_NIGHT) == bad]
        hits = sum(1 for d in nights if d in self.trained)
        return (Decimal(100 * hits) / len(nights) if nights else None), hits, len(nights)


def span(period):
    return ("", "9999") if period == "all" else (period + "-01", period + "-31")


def build_facts(f):
    facts = []

    def add(measure, period, group, value):
        if value is not None:
            facts.append({"measure": measure, "period": period, "group": group, "value": float(r2(value))})

    for p in f.months + ["all"]:
        s = span(p)
        for c in f.cats:
            spent = total(f.money, *s, c)
            add("spent", p, c, spent)
            b = f.budget.get((p, c))
            if b is not None:
                add("budget", p, c, b)
                if spent is not None:
                    add("over_budget", p, c, max(spent - b, Decimal(0)))
        add("spent", p, "all", total(f.money, *s))
        add("hours_slept", p, "all", f.hours(*s)[0])
        add("workouts", p, "all", f.count(*s))
        add("trained_after_bad_night", p, "all", f.after(True, *s)[0])
        add("trained_after_other_night", p, "all", f.after(False, *s)[0])
    return facts


# ---------- verdicts ----------
GOOD, WATCH, OFF, UNKNOWN = "good", "watch", "off", "unknown"


def judge_money(f):
    s = span(f.month)
    f.now = [(c, total(f.money, *s, c), f.budget.get((f.month, c))) for c in f.cats]
    f.spent_all = total(f.money, *s)
    with_budget = [x for x in f.now if x[2] is not None]
    f.no_budget = [x for x in f.now if x[2] is None and x[1] != 0]
    f.b_total = sum((x[2] for x in with_budget), Decimal(0)) if with_budget else None
    f.over = sorted((x for x in with_budget if x[1] is not None and x[1] > x[2]),
                    key=lambda x: x[2] - x[1])
    if f.b_total is None:
        return UNKNOWN, "No budget set", f"{num(f.spent_all)} DOP spent. No budget to compare it with."
    if any(x[1] is None for x in with_budget):
        f.b_spent = None
        return UNKNOWN, "Cannot say", "An amount could not be changed into DOP, so the total is missing."
    f.b_spent = sum((x[1] for x in with_budget), Decimal(0))
    text = (f"<b>{num(f.b_spent)}</b> DOP spent of a <b>{num(f.b_total)}</b> DOP budget. "
            + (f"{len(f.over)} of {len(with_budget)} categories with a budget already over it."
               if f.over else "No category is over its budget."))
    if f.b_spent > f.b_total:
        return OFF, f"Over budget by {num(f.b_spent - f.b_total)} DOP", text
    left = f"{num(f.b_total - f.b_spent)} DOP left"
    if f.over:
        return WATCH, left + ", but not everywhere", text
    if f.b_spent * f.length > f.b_total * f.day:
        return WATCH, left + ", spending fast", text
    return GOOD, left, text


def judge_sleep(f):
    s = span(f.month)
    f.avg, f.nights = f.hours(*s)
    goal = f.goals.get(SLEEP_GOAL)
    f.bad_now = f.after(True, *s)[2]
    if f.avg is None:
        return UNKNOWN, "Not measured", "No night was measured this month."
    text = (f"<b>{num(f.avg)}</b> hours a night on average"
            + (f"; your goal is <b>{plain(goal)}</b>. " if goal is not None else ". ")
            + f"{f.nights} of {plural(f.day, 'night')} measured, {f.bad_now} under {BAD_NIGHT} hours.")
    if goal is None:
        return UNKNOWN, "No goal set", text
    if f.nights < MIN_DAYS:
        return UNKNOWN, "Too early to say", text
    if f.avg >= goal:
        return GOOD, "Goal reached so far", text
    short = goal - f.avg
    return OFF, f"Below goal by {num(short)} hours a night", text


def judge_workouts(f):
    f.done = f.count(*span(f.month))
    goal = f.goals.get(WORKOUT_GOAL)
    rate = Decimal(f.done * 7) / f.day
    if goal is None:
        return UNKNOWN, "No goal set", f"<b>{plural(f.done, 'workout')}</b> in {plural(f.day, 'day')}."
    text = (f"<b>{plural(f.done, 'workout')}</b> in {plural(f.day, 'day')}, or {num(rate)} a week; "
            f"your goal is <b>{plain(goal)}</b> a week.")
    if f.day < MIN_DAYS:
        return UNKNOWN, "Too early to say", text
    behind = goal * f.day / 7 - f.done
    if behind <= 0:
        return GOOD, "Goal reached so far", text
    if behind < 1:
        return WATCH, "Just behind: less than one workout", text
    return OFF, f"Behind by {num(behind)} workouts", text


def headline(f, cards):
    name = month_name(f.month)
    states = [c[1][0] for c in cards]
    off = states.count(OFF)
    known = [s for s in states if s != UNKNOWN]
    if not known:
        return UNKNOWN, f"It is too early or there is too little data to judge {name}."
    if off >= 2:
        return OFF, f"No. {name} is not going well so far."
    if off == 1:
        return WATCH, f"Partly. One part of {name} is off track so far."
    if WATCH in known:
        return WATCH, f"Mostly. {name} is going well so far, with something to watch."
    return GOOD, f"Yes. {name} is going well so far."


# ---------- page ----------
CSS = """
:root{--ink:#1d2733;--soft:#566270;--line:#d9dee4;--good:#1b7a43;--watch:#8a5a00;--off:#b3261e;--unknown:#566270;--bar:#4a78a8}
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:940px;margin:0 auto;padding:20px 16px 48px}h1{font-size:1.7rem;line-height:1.25;margin:.2em 0}
h2{font-size:1.15rem;margin:0 0 .5em}h3{font-size:1rem;margin:0}p{margin:.4em 0}.soft{color:var(--soft)}small,.small{font-size:.88rem}
section{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:16px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin-top:16px}
.card{background:#fff;border:1px solid var(--line);border-top:5px solid;border-radius:10px;padding:14px}.card strong{display:block;font-size:1.12rem;line-height:1.3;margin:.15em 0}
.good{border-top-color:var(--good)}.watch{border-top-color:var(--watch)}.off{border-top-color:var(--off)}.unknown{border-top-color:var(--unknown)}
.t-good{color:var(--good)}.t-watch{color:var(--watch)}.t-off{color:var(--off)}.t-unknown{color:var(--unknown)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{text-align:right;padding:7px 9px;border-bottom:1px solid var(--line);vertical-align:top;white-space:nowrap;font-variant-numeric:tabular-nums}
th:first-child,td:first-child{text-align:left}thead th{color:var(--soft);font-size:.88rem}tr.sum td,tr.sum th{font-weight:700}
.row{margin:10px 0}.row .top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px}
.track{position:relative;height:14px;background:#e9edf1;border-radius:3px;margin-top:3px}.fill{height:100%;border-radius:3px;background:var(--bar)}.fill.o{background:var(--off)}
.mark{position:absolute;top:-3px;bottom:-3px;width:3px;margin-left:-3px;background:var(--ink)}
ul{margin:.3em 0;padding-left:1.2em}li{margin:.3em 0}svg{width:100%;min-width:560px;height:auto;display:block}
"""


def category_rows(f):
    scale = max([x for _, s, b in f.now for x in (s, b) if x is not None] + [Decimal(1)])
    order = sorted(f.now, key=lambda x: (x[2] is None, -(x[1] - x[2]) if x[1] is not None and x[2] is not None else 0, x[0]))
    out = []
    for c, spent, b in order:
        over = spent is not None and b is not None and spent > b
        if spent is None:
            note = "amount missing"
        elif b is None:
            note = "No budget set"
        elif over:
            note = f'<b class="t-off">over by {num(spent - b)}</b>'
        else:
            note = f"{num(b - spent)} left"
        of = f" of {num(b)}" if b is not None else ""
        width = max(spent or Decimal(0), Decimal(0)) * 100 / scale
        mark = f'<div class="mark" style="left:{b * 100 / scale:.1f}%"></div>' if b is not None else ""
        out.append(f'<div class="row"><div class="top"><span><b>{escape(c)}</b> {num(spent)}{of}</span><span>{note}</span></div>'
                   f'<div class="track"><div class="fill{" o" if over else ""}" style="width:{width:.1f}%"></div>{mark}</div></div>')
    return "".join(out)


def sleep_chart(f):
    goal = f.goals.get(SLEEP_GOAL)
    days = [f"{f.month}-{d:02d}" for d in range(1, f.day + 1)]
    top = max([f.sleep.get(d, Decimal(0)) for d in days] + [goal or Decimal(0), Decimal(8)])
    w, h = 20, 110
    parts = []
    for i, d in enumerate(days):
        x, v = i * w, f.sleep.get(d)
        if v is None:
            parts.append(f'<text x="{x + 10}" y="{h - 4}" text-anchor="middle" font-size="11" fill="#566270">?</text>')
        else:
            size = float(v / top) * h
            color = "#b3261e" if v < BAD_NIGHT else "#4a78a8"
            parts.append(f'<rect x="{x + 3}" y="{h - size:.1f}" width="14" height="{size:.1f}" fill="{color}"/>')
        parts.append(f'<text x="{x + 10}" y="{h + 13}" text-anchor="middle" font-size="9" fill="#566270">{i + 1}</text>')
    full = f.length * w
    if goal is not None:
        y = h - float(goal / top) * h
        parts.append(f'<line x1="0" x2="{full}" y1="{y:.1f}" y2="{y:.1f}" stroke="#1d2733" stroke-dasharray="4 3"/>')
    return f'<svg viewBox="0 0 {full} {h + 18}" role="img" aria-label="Hours slept each night this month">{"".join(parts)}</svg>'


def actions(f):
    out = []
    if f.over:
        out.append("Stop or slow down: " + join(
            f"<b>{escape(c)}</b> (over by {num(s - b)} DOP)" for c, s, b in f.over) + ".")
    room = [(c, b - s) for c, s, b in f.now if s is not None and b is not None and s <= b]
    if room:
        out.append(f"Left until the end of the month: " + join(
            f"{escape(c)} {num(x)} DOP" for c, x in room) + ".")
    if f.no_budget:
        out.append("No budget is set for " + join(
            f"<b>{escape(c)}</b> ({num(s)} DOP so far)" for c, s, _ in f.no_budget)
            + ". Set one if you want it judged.")
    goal = f.goals.get(SLEEP_GOAL)
    if goal is not None and f.avg is not None and f.left and f.nights >= MIN_DAYS and f.avg < goal:
        need = (goal * (f.nights + f.left) - f.avg * f.nights) / f.left
        out.append(f"Sleep: to end the month at {plain(goal)} hours, the {plural(f.left, 'night')} left must average "
                   f"<b>{num(need)}</b> hours" + (", which is hard to reach." if need > 10 else "."))
    goal = f.goals.get(WORKOUT_GOAL)
    if goal is not None and f.left:
        need = max(math.ceil(goal * f.length / 7) - f.done, 0)
        out.append(f"Workouts: <b>{need}</b> more in the {plural(f.left, 'day')} left to reach {plain(goal)} a week for the whole month."
                   if need else "Workouts: you already have enough for the whole month.")
    return "".join(f"<li>{x}</li>" for x in out) or "<li>Nothing to act on.</li>"


def compare(f):
    """Two fair comparisons: same days last month, and the last 7 days with the 7 before."""
    def cells(a, b):
        s = [f"{num(total(f.money, *a))}", f"{num(total(f.money, *b))}"]
        (h1, n1), (h2, n2) = f.hours(*a), f.hours(*b)
        z = [f"{num(h, 'not measured')}<br><small class='soft'>{plural(n, 'night')} measured</small>" for h, n in ((h1, n1), (h2, n2))]
        return s, z, [str(f.count(*a)), str(f.count(*b))]

    blocks = []
    d = lambda n: self_day(f, n)
    if f.first <= d(13):
        blocks.append(("Last 7 days", "7 days before", (d(6), f.t), (d(13), d(7))))
    prev_end = f.today.replace(day=1) - timedelta(days=1)
    prev = prev_end.isoformat()[:7]
    if f.first[:7] <= prev:
        last = min(f.day, prev_end.day)
        blocks.append(("This month so far", "Same days last month" if last == f.day else "All of last month (shorter)", (f.month + "-01", f.t),
                       (prev + "-01", f"{prev}-{last:02d}")))
    if not blocks:
        return "<p>There is no earlier period to compare with yet.</p>"
    out = []
    for name_a, name_b, a, b in blocks:
        s, z, w = cells(a, b)
        dates = [f"{short_day(date.fromisoformat(x))} to {short_day(date.fromisoformat(y))}" for x, y in (a, b)]
        body = "".join(f"<tr><th>{n}</th><td>{v[0]}</td><td>{v[1]}</td></tr>" for n, v in
                       (("Spent, DOP", s), ("Hours a night", z), ("Workouts", w)))
        out.append(f'<div class="scroll"><table><thead><tr><th></th><th>{name_a}<br>{dates[0]}</th>'
                   f"<th>{name_b}<br>{dates[1]}</th></tr></thead><tbody>{body}</tbody></table></div>")
    return "<br>".join(out)


def self_day(f, back):
    return (f.today - timedelta(days=back)).isoformat()


def training(f):
    def cell(x):
        p, hits, n = x
        return f"{num(p)}%<br><small class='soft'>{hits} of {n}</small>" if p is not None else "no such night"
    body, start = "", span(f.month)
    for name, bad in ((f"After a bad night (under {BAD_NIGHT} hours)", True), ("After any other night", False)):
        body += f"<tr><th>{name}</th><td>{cell(f.after(bad, *start))}</td><td>{cell(f.after(bad, *span('all')))}</td></tr>"
    (b, _, nb), (o, _, no) = f.after(True, *span("all")), f.after(False, *span("all"))
    if b is None or o is None or min(nb, no) < 20:
        say = "There are too few nights to compare yet."
    elif r2(b) == r2(o):
        say = "You train as often after a bad night as after other nights."
    else:
        say = (f"Over all measured nights, you trained {'less' if b < o else 'more'} often after a bad night "
               f"({num(b)}%) than after other nights ({num(o)}%). This is a link, not proof that sleep is the cause.")
    return (f"<p>{say}</p>"
            f'<div class="scroll"><table><thead><tr><th>Days with a workout</th><th>{month_name(f.month)}, so far</th>'
            f"<th>All months</th></tr></thead><tbody>{body}</tbody></table></div>")


def history(f):
    periods = f.months + ["all"]
    head = "".join(f"<th>{'All months' if p == 'all' else month_name(p)}{'<br>so far' if p in (f.month, 'all') else ''}</th>" for p in periods)
    body = ""
    for c in f.cats:
        cells = ""
        for p in periods:
            spent, b = total(f.money, *span(p), c), f.budget.get((p, c))
            text = num(spent)
            if b is not None:
                over = "" if spent is None else f"over {num(max(spent - b, Decimal(0)))}"
                text += f"<br><small class='soft'>budget {num(b)}</small><br><small class='{'t-off' if spent is not None and spent > b else 'soft'}'>{over}</small>"
            elif p != "all":
                text += "<br><small class='soft'>no budget set</small>"
            cells += f"<td>{text}</td>"
        body += f"<tr><th>{escape(c)}</th>{cells}</tr>"

    def line(name, fn, cls=""):
        return f"<tr{cls}><th>{name}</th>" + "".join(f"<td>{fn(p)}</td>" for p in periods) + "</tr>"
    pct = lambda bad: lambda p: (lambda v: "none" if v is None else num(v) + "%")(f.after(bad, *span(p))[0])
    body += line("All spending", lambda p: num(total(f.money, *span(p))), ' class="sum"')
    body += line("Hours a night", lambda p: num(f.hours(*span(p))[0], "not measured"))
    body += line("Nights measured", lambda p: f"{f.hours(*span(p))[1]}")
    body += line("Workouts", lambda p: f"{f.count(*span(p))}")
    body += line("Trained after bad night", pct(True)) + line("Trained after other night", pct(False))
    return f'<div class="scroll"><table><thead><tr><th>Money in DOP</th>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def notes(f):
    out = []
    refunds = -sum((x[2] for x in f.money if x[0][:7] == f.month and x[2] is not None and x[2] < 0), Decimal(0))
    if refunds:
        out.append(f"This month's spending is already lower by {num(refunds)} DOP of refunds. A refund can be for something bought in an earlier month.")
    for m in f.months[:-1]:
        now, then = total(f.money, *span(m)), total(f.money_before, *span(m))
        if now is not None and then is not None and now != then:
            out.append(f"Spending for {month_name(m)} changed in the last 7 days because of a late entry: it is now {signed(now - then, ' DOP')}.")
    finished = judged = 0
    for m in f.months[:-1]:
        cats = [c for c in f.cats if (m, c) in f.budget]
        spent = [total(f.money, *span(m), c) for c in cats]
        if cats and None not in spent:
            judged += 1
            finished += sum(spent) > sum(f.budget[m, c] for c in cats)
        for c in cats:
            if not any(x[1] == c and x[0][:7] == m for x in f.money):
                out.append(f"There is no {escape(c)} purchase in {month_name(m)}, although a budget was set. It counts as 0.00, but check that nothing was forgotten.")
    if judged:
        out.append(f"Your budgets together were exceeded in {finished} of {plural(judged, 'finished month')}."
                   + (" Either the budgets are too low or they do not guide your spending." if judged > 2 and finished == judged else ""))
    if f.unknown:
        out.append(f"{plural(f.unknown, 'line')} could not be changed into DOP (no rate, amount or known currency). Totals with such a line are shown as missing.")
    if f.ignored:
        out.append(f"{plural(f.ignored, 'purchase line')} dated or recorded after today: not counted.")
    others = [g for g in f.goals if g not in (SLEEP_GOAL, WORKOUT_GOAL)]
    if others:
        out.append("Goals this page cannot measure: " + escape(join(g.replace("_", " ") for g in others)) + ".")
    return "".join(f"<li>{x}</li>" for x in out)


def page(f):
    cards = [("Money", judge_money(f)), ("Sleep", judge_sleep(f)), ("Workouts", judge_workouts(f))]
    state, title = headline(f, cards)
    not_judged = [name.lower() for name, c in cards if c[0] == UNKNOWN]
    if not_judged and state != UNKNOWN:
        title += f" This does not include {join(not_judged)}, which cannot be judged yet."
    label = {GOOD: "On track", WATCH: "Watch", OFF: "Off track", UNKNOWN: "Not judged"}
    card_html = "".join(
        f'<div class="card {s}"><h3>{name}: <span class="t-{s}">{label[s]}</span></h3><strong>{short}</strong><p>{text}</p></div>'
        for name, (s, short, text) in cards)
    missing = [short_day(date.fromisoformat(f"{f.month}-{d:02d}")) for d in range(1, f.day + 1)
               if f"{f.month}-{d:02d}" not in f.sleep]
    gap = f"Not measured: {join(missing)}." if missing else "Every night was measured."
    extra = notes(f)
    if f.no_budget:
        outside = "Categories without a budget are not in the money verdict. "
    else:
        outside = ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Is my month going well? {month_name(f.month)}</title><style>{CSS}</style></head><body><main>
<p class="soft">Is my month going well?</p>
<h1 class="t-{state}">{title}</h1>
<p class="soft">Data up to {DAYS[f.today.weekday()]}, {f.today.day} {month_name(f.month)}. Day {f.day} of {f.length}: the month is not finished.</p>
<div class="cards">{card_html}</div>
<section><h2>What you can still do this month</h2><ul>{actions(f)}</ul></section>
<section><h2>Money by category, {month_name(f.month)} so far</h2>
<p class="soft small">DOP. The bar is what you spent, the black mark is the budget for the whole month.</p>{category_rows(f)}
<p>All spending, with and without a budget: <b>{num(f.spent_all)}</b> DOP.</p></section>
<section><h2>Sleep, night by night</h2><div class="scroll">{sleep_chart(f)}</div>
<p class="soft small">Red is a bad night (under {BAD_NIGHT} hours). The dashed line is your goal. A question mark is a night not measured. {gap}</p></section>
<section><h2>Better or worse than before?</h2>{compare(f)}</section>
<section><h2>Do you train after a bad night?</h2>{training(f)}</section>
{f'<section><h2>Good to know</h2><ul>{extra}</ul></section>' if extra else ''}
<section><h2>All months</h2>{history(f)}</section>
<section class="small"><h2>How this is worked out</h2><ul>
<li>Verdict: "Yes" when nothing judged is off track or to watch, "Mostly" when something is to watch, "Partly" when one of the three is off track, "No" when two or more are.</li>
<li>Money is off track when spending in the categories with a budget is above their budgets together. It is "watch" when one category is over its budget, or when more of the budget is used than of the month. {outside}</li>
<li>Sleep is off track when the average of the measured nights is below your goal. Missing nights are left out, not counted as zero.</li>
<li>Workouts are compared with your weekly goal for the days passed, today included. Less than one workout behind is "watch". A day with two workouts counts as two. A day with no line counts as no workout.</li>
<li>Sleep needs {MIN_DAYS} measured nights and workouts need {MIN_DAYS} days before they are judged.</li>
<li>Dollars are changed into DOP with the rate of the month of each line. Only the latest version of a corrected line counts, deleted lines do not count, and refunds are taken off in the month the money came back.</li>
<li>Today counts as a day in all numbers, so a workout later today is not in yet.</li>
<li>Sums are made before rounding, so a total can differ by 0.01 from the rounded parts.</li>
</ul></section>
</main></body></html>
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    f = Figures(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page(f), encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(build_facts(f), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
