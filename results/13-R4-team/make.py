#!/usr/bin/env python3
"""Monday check: turns the data folder into index.html and facts.json.

Usage: python3 make.py --data <data folder> --out <folder>
Only the standard library is used. "Today" comes from today.txt, never the clock.
"""
import argparse
import calendar
import csv
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from pathlib import Path

BAD_NIGHT = Decimal(6)      # from the data guide: less than 6 hours
EARLY_DAYS = 7              # before this day of the month, pace is not judged
MIN_NIGHTS = 5              # fewer measured nights than this are not judged
MIN_GROUP = 20              # nights needed in each group to compare in words
MIN_GAP = 15                # percentage points that count as a clear difference
EARLY = "too early to say"
MONTHS = list(calendar.month_name)
CENT = Decimal("0.01")


# ---------- small helpers ----------

def q(x):
    r = Decimal(x).quantize(CENT, ROUND_HALF_UP)
    return r if r else Decimal("0.00")      # no "-0.00"


def num(x):
    return "not known" if x is None else f"{q(x):,.2f}"


def dop(x):
    return "not known" if x is None else f"{num(x)} DOP"


def e(x):
    return escape(str(x))


def cap(s):
    return s[:1].upper() + s[1:]


def dshort(d):
    return f"{d.day} {MONTHS[d.month][:3]}"


def drange(a, b):
    return f"{dshort(a)} to {dshort(b)}"


def mname(m):
    y, n = m.split("-")
    return f"{MONTHS[int(n)]} {y}"


def mkey(d):
    return f"{d.year:04d}-{d.month:02d}"


def mbounds(m):
    y, n = map(int, m.split("-"))
    return date(y, n, 1), date(y, n, calendar.monthrange(y, n)[1])


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def join(words):
    words = list(words)
    if len(words) < 2:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def to_dec(s):
    try:
        d = Decimal((s or "").strip())
        return d if d.is_finite() else None
    except InvalidOperation:
        return None


def to_date(s):
    try:
        return date.fromisoformat((s or "").strip())
    except ValueError:
        return None


# ---------- reading ----------

class Data:
    def __init__(self, folder):
        self.dir = Path(folder)
        self.warn = []
        self.future = defaultdict(int)
        self.today = date.fromisoformat(
            (self.dir / "today.txt").read_text(encoding="utf-8-sig").strip())
        self.month = mkey(self.today)
        self.read_rates()
        self.read_budget()
        self.read_goals()
        self.read_sleep()
        self.read_workouts()
        self.read_purchases()
        if self.future:
            self.warn.append("Lines dated after today are not counted yet: "
                             + join(plural(n, k) for k, n in sorted(self.future.items())) + ".")
        found = {mkey(l["date"]) for l in self.lines} | {m for m, _ in self.budget}
        found |= {mkey(d) for d in self.sleep} | {mkey(d) for d in self.workouts}
        self.months = sorted({m for m in found if m <= self.month} | {self.month})
        self.cats = sorted({l["category"] for l in self.lines}
                           | {c for m, c in self.budget if m <= self.month})

    def rows(self, name):
        with open(self.dir / name, encoding="utf-8-sig", newline="") as f:
            return [{(k or "").strip(): (v or "").strip()
                     for k, v in r.items() if not isinstance(v, list)}
                    for r in csv.DictReader(f)]

    def read_rates(self):
        self.rates = {}
        for r in self.rows("rates.csv"):
            v = to_dec(r["usd_to_dop"])
            if v is not None and v > 0:
                self.rates[r["month"]] = v

    def read_budget(self):
        self.budget = {}
        for r in self.rows("budget.csv"):
            k, v = (r["month"], r["category"]), to_dec(r["amount_dop"])
            if v is None:
                self.warn.append(f"The budget for {k[1]} in {k[0]} cannot be read. It is treated as not set.")
                continue
            if k in self.budget:
                self.warn.append(f"The budget for {k[1]} in {k[0]} is there more than once. The last line is used.")
            self.budget[k] = v

    def read_goals(self):
        self.goals = {r["goal"]: r["value"] for r in self.rows("goals.csv")}
        self.sleep_goal = to_dec(self.goals.get("hours_of_sleep_per_night"))
        self.train_goal = to_dec(self.goals.get("workouts_per_week"))
        for g in self.goals:
            if g not in ("hours_of_sleep_per_night", "workouts_per_week"):
                self.warn.append(f"The goal \"{g.replace('_', ' ')}\" ({self.goals[g]}) is not checked on this page.")

    def read_sleep(self):
        self.sleep = {}
        for r in self.rows("sleep.csv"):
            d, h = to_date(r["date"]), to_dec(r["hours"])
            if d is None or h is None:
                if r["hours"] or d is None:
                    self.warn.append(f"A sleep line cannot be read ({r['date']}, {r['hours']}). It is not counted.")
                continue
            if d > self.today:
                self.future["night"] += 1
                continue
            if d in self.sleep:
                self.warn.append(f"The night of {d} is there more than once. The last line is used.")
            self.sleep[d] = h

    def read_workouts(self):
        self.workouts = []
        for r in self.rows("workouts.csv"):
            d = to_date(r["date"])
            if d is None:
                self.warn.append(f"A workout line has no clear date ({r['date']}). It is not counted.")
            elif d > self.today:
                self.future["workout"] += 1
            else:
                self.workouts.append(d)
        self.train_days = set(self.workouts)

    def read_purchases(self):
        rows = {}
        for i, r in enumerate(self.rows("purchases.csv")):
            r["pos"] = i
            if r["id"] in rows:
                self.warn.append(f"The purchase id {r['id']} is there more than once. Only the first line is used.")
                continue
            rows[r["id"]] = r

        deletes = defaultdict(list)
        for r in rows.values():
            if r["type"] == "deleted":
                deletes[r["refers_to"]].append(r["id"])

        def gone(i):        # a deletion can itself be deleted
            return any(not gone(k) for k in deletes.get(i, []) if k != i)

        def root(i):        # first line of a chain of corrections
            seen = set()
            while rows[i]["type"] == "correction" and rows[i]["refers_to"] in rows:
                if i in seen:
                    return min(seen)
                seen.add(i)
                i = rows[i]["refers_to"]
            return i

        groups = defaultdict(list)
        for r in rows.values():
            if r["type"] in ("purchase", "refund", "correction"):
                groups[root(r["id"])].append(r)
            elif r["type"] != "deleted":
                self.warn.append(f"Purchase line {r['id']} has an unknown type. It is not counted.")
            if r["type"] in ("correction", "deleted") and r["refers_to"] not in rows:
                self.warn.append(f"Line {r['id']} changes a line that is not there ({r['refers_to']}). Please check it.")

        self.lines, self.moved = [], []
        for first, chain in groups.items():
            replaced = {r["refers_to"] for r in chain if r["type"] == "correction"}
            ends = [r for r in chain if r["id"] not in replaced] or chain
            last = max(ends, key=lambda r: (r["recorded"], r["pos"]))
            dead = [r["id"] for r in chain if gone(r["id"])]
            changes = [r for r in chain if r["type"] == "correction"] + [rows[k] for i in dead for k in deletes[i]]
            if any((to_date(r["recorded"]) or date.min).strftime("%Y-%m") == self.month for r in changes):
                old = {mkey(x) for r in chain for x in [to_date(r["date"])] if x and mkey(x) < self.month}
                self.moved += [(m, last["item"], last["category"]) for m in sorted(old)]
            if dead:
                if last["id"] not in dead:
                    self.warn.append(f"Line {first} was both corrected and deleted. It is treated as deleted.")
                continue
            if len(ends) > 1:
                self.warn.append(f"Line {first} was corrected more than once in different ways. The latest correction ({last['id']}) is used.")
            self.add_line(last, rows[first]["type"] == "refund")

    def add_line(self, r, refund):
        d, amount = to_date(r["date"]), to_dec(r["amount"])
        if d is None:
            self.warn.append(f"Purchase line {r['id']} has no clear date. It is not in any total.")
            return
        if d > self.today:
            self.future["purchase"] += 1
            return
        m, dop = mkey(d), None
        if amount is None:
            self.warn.append(f"Line {r['id']} has no clear amount. Totals that need it are shown as \"not known\".")
        elif r["currency"] == "DOP":
            dop = amount
        elif r["currency"] == "USD" and m in self.rates:
            dop = amount * self.rates[m]
        elif r["currency"] == "USD":
            self.warn.append(f"There is no dollar rate for {mname(m)}, so line {r['id']} ({r['amount']} USD, {r['category']}) cannot be changed into DOP. Totals that need it are shown as \"not known\".")
        else:
            self.warn.append(f"Line {r['id']} has the unknown currency \"{r['currency']}\". Totals that need it are shown as \"not known\".")
        if dop is not None and refund:
            dop = -dop
        self.lines.append(dict(id=r["id"], date=d, item=r["item"], category=r["category"], dop=dop, refund=refund))

    # ---------- measures ----------

    def pick(self, a, b, cats=None):
        return [l for l in self.lines if a <= l["date"] <= b and (cats is None or l["category"] in cats)]

    def spent(self, a, b, cats=None):
        """Exact total in DOP, or None when one line cannot be valued."""
        vals = [l["dop"] for l in self.pick(a, b, cats)]
        return None if None in vals else sum(vals, Decimal(0))

    def nights(self, a, b):
        return {d: h for d, h in sorted(self.sleep.items()) if a <= d <= b}

    def avg_sleep(self, a, b):
        n = self.nights(a, b)
        return sum(n.values()) / len(n) if n else None

    def trained(self, a, b):
        return sum(a <= d <= b for d in self.workouts)

    def after(self, a, b, bad):
        """(nights followed by a workout on the same date, nights)"""
        n = [d for d, h in self.nights(a, b).items() if (h < BAD_NIGHT) == bad]
        return sum(d in self.train_days for d in n), len(n)


# ---------- page ----------

class Page:
    def __init__(self, data):
        self.d = data
        self.facts = {}
        self.first, self.last = mbounds(data.month)
        self.day, self.days = data.today.day, self.last.day
        self.left = self.days - self.day
        self.early = self.day < EARLY_DAYS

    # Named numbers go through these, so the page and facts.json cannot differ.
    def fact(self, measure, period, group, value):
        if value is not None:
            self.facts[(measure, period, group)] = q(value)
        return value

    def span(self, period):
        if period == "all":
            return date.min, self.d.today
        a, b = mbounds(period)
        return a, min(b, self.d.today)

    def spent(self, period, cat="all"):
        a, b = self.span(period)
        return self.fact("spent", period, cat, self.d.spent(a, b, None if cat == "all" else {cat}))

    def budget(self, m, cat):
        """(budget, over) - both None when no budget is set"""
        b = self.d.budget.get((m, cat))
        if b is None:
            return None, None
        s = self.spent(m, cat)
        self.fact("budget", m, cat, b)
        return b, self.fact("over_budget", m, cat, None if s is None else max(Decimal(0), s - b))

    def sleep(self, period):
        return self.fact("hours_slept", period, "all", self.d.avg_sleep(*self.span(period)))

    def workouts(self, period):
        return self.fact("workouts", period, "all", self.d.trained(*self.span(period)))

    def after(self, period, bad):
        k, n = self.d.after(*self.span(period), bad)
        if not n:
            return "no such nights", None, 0
        name = "trained_after_bad_night" if bad else "trained_after_other_night"
        p = self.fact(name, period, "all", Decimal(100 * k) / n)
        return f"{num(p)}% ({k} of {n})", p, n

    def budgeted(self, m):
        """Categories with a budget in month m, their total budget and total spent."""
        cats = sorted(c for mm, c in self.d.budget if mm == m)
        a, b = self.span(m)
        return cats, sum((self.d.budget[(m, c)] for c in cats), Decimal(0)), self.d.spent(a, b, set(cats))

    @staticmethod
    def result(spent, budget):
        if spent is None:
            return "not known"
        gap = q(spent - budget)
        return f"{num(gap)} over" if gap > 0 else f"{num(-gap)} left"

    def gap(self, m, c):
        """A finished month with a budget but no purchase line, for a category used in other months."""
        return (m < self.d.month and (m, c) in self.d.budget and not self.d.pick(*self.span(m), {c})
                and any(l["category"] == c for l in self.d.lines))

    def record(self, c):
        """Over budget in k of n finished months that have records."""
        o = [self.budget(x, c)[1] for x in self.d.months if x < self.d.month and not self.gap(x, c)]
        o = [x for x in o if x is not None]
        return sum(q(x) > 0 for x in o), len(o)

    # ---------- the three areas: (state, status words, html) ----------
    # state: good, warn (watch it), bad, or none (not judged)

    def money(self):
        m = self.d.month
        cats, total, spent = self.budgeted(m)
        everything = self.spent(m)
        tail = f"<p>All spending: <b>{dop(everything)}</b>.</p>"
        if not cats:
            return "none", "no budget set", tail
        free = sorted({l["category"] for l in self.d.pick(self.first, self.d.today)} - set(cats))
        if free:
            tail = f"<p>Spent with no budget set ({e(join(free))}): <b>{dop(self.d.spent(self.first, self.d.today, set(free)))}</b>.</p>" + tail
        over = [(o, c) for c in cats for o in [self.budget(m, c)[1]] if o is not None and q(o) > 0]
        over.sort(key=lambda t: (-t[0], t[1]))
        full = spent is not None and q(spent - total) > 0
        worst = f"{e(over[0][1])}, {num(over[0][0])} over" if over else ""
        line = f"<p><b>{dop(spent)}</b> spent of <b>{dop(total)}</b> budget, in the categories with a budget.</p>"
        if over and not full:
            body = f"<p class=big>{worst}</p>{line}<p>In total: <b>{self.result(spent, total)}</b>.</p>"
        else:
            body = f"<p class=big>{self.result(spent, total)}</p>{line}" + (f"<p>Most over: <b>{worst}</b>.</p>" if over else "")
        body += tail
        if full:
            return "bad", "over budget", body
        if over:
            return "warn", f"over budget in {len(over)} of {len(cats)} categories", body
        if spent is None:
            return "none", "not known", body
        if self.early:
            return "none", EARLY, body
        if spent * self.days > total * self.day:
            return "warn", "within budget, but spending fast", body
        return "good", "within budget so far", body

    def few_nights(self):
        n = len(self.d.nights(self.first, self.d.today))
        return n < MIN_NIGHTS or 2 * n < self.day

    def rest(self):
        d, avg, goal = self.d, self.sleep(self.d.month), self.d.sleep_goal
        n = len(d.nights(self.first, d.today))
        if avg is None:
            return "none", "no nights measured", "<p>No night was measured this month.</p>"
        body = f"<p class=big>{num(avg)} hours</p><p>Average of the measured nights ({n} of {self.day})."
        body += f" Goal: <b>{num(goal)} hours</b>.</p>" if goal is not None else " No goal set.</p>"
        a = d.today - timedelta(days=6)
        week = d.nights(a, d.today)
        if week:
            body += f"<p>Last 7 days ({drange(a, d.today)}): <b>{num(d.avg_sleep(a, d.today))} hours</b>, {plural(len(week), 'night')} measured.</p>"
        if goal is None:
            return "none", "no goal set", body
        if self.early:
            return "none", EARLY, body
        if self.few_nights():
            return "none", "too few nights measured", body
        if q(avg) >= goal:
            return "good", "goal reached so far", body
        better = len(week) >= MIN_NIGHTS and q(d.avg_sleep(a, d.today)) >= goal
        return "bad", "below your goal" + (", but better in the last 7 days" if better else ""), body

    def training(self):
        n, goal = self.workouts(self.d.month), self.d.train_goal
        body = f"<p class=big>{plural(n, 'workout')}</p>"
        if goal is None:
            return "none", "no goal set", body
        due = goal * self.day / 7
        body += f"<p>At your goal of {goal.normalize():f} a week, the plan is <b>{num(due)}</b> by today.</p>"
        wk = d_monday(self.d.today) - timedelta(days=7)
        end = wk + timedelta(days=6)
        body += f"<p>Last full week ({drange(wk, end)}): <b>{self.d.trained(wk, end)}</b>.</p>"
        if self.early:
            return "none", EARLY, body
        if n >= due:
            return "good", "on plan", body
        return ("good", "close to plan", body) if n > due - 1 else ("bad", "behind your goal", body)

    def top(self):
        areas = [("Money", self.money()), ("Sleep", self.rest()), ("Workouts", self.training())]
        states = [s for _, (s, _, _) in areas if s != "none"]
        bad = [n for n, (s, _, _) in areas if s == "bad"]
        warn = [n for n, (s, _, _) in areas if s == "warn"]
        open_ = [(n, w) for n, (s, w, _) in areas if s == "none"]
        if not states:
            head = ("It is too early to say how your month is going." if any(w == EARLY for _, w in open_)
                    else "Your month cannot be judged yet: information is missing.")
        elif 2 * len(bad) >= len(states) and bad:
            head = f"No, your month is not going well so far. Look at {join(x.lower() for x in bad + warn)}."
        elif bad or warn:
            head = f"Mostly yes, but look at {join(x.lower() for x in bad + warn)}."
        else:
            head = "Yes, your month is going well so far."
        if states and open_:
            head += f" Not judged: {join(x.lower() for x, _ in open_)}."
        tiles = "".join(
            f"<section class='tile {s}'><h2>{n}: {e(w)}</h2>{b}</section>" for n, (s, w, b) in areas)
        extra = ""
        prev = [m for m in self.d.months if m < self.d.month]
        if self.early and prev:
            m = prev[-1]
            cats, total, spent = self.budgeted(m)
            extra = f"<p>The last finished month was {mname(m)}: "
            extra += f"{self.result(spent, total)} (DOP, categories with a budget), " if cats else ""
            s = self.sleep(m)
            extra += (f"{num(s)} hours of sleep a night, " if s is not None else "") + f"{plural(self.workouts(m), 'workout')}.</p>"
        left = "This is the last day of the month" if not self.left else f"{plural(self.left, 'day')} left after today"
        t = self.d.today
        seen = " ".join(f"{k}: {dshort(max(v))}." for k, v in (
            ("Last purchase in the data", [l["date"] for l in self.d.lines]),
            ("Last workout", self.d.workouts), ("Last night measured", list(self.d.sleep))) if v)
        return (f"<header><p>{calendar.day_name[t.weekday()]} {t.day} {mname(self.d.month)}, day {self.day} of {self.days}. {left}.</p>"
                f"<h1>{e(head)}</h1>{extra}<p class=small>{seen}</p></header><div class=tiles>{tiles}</div>")

    def todo(self):
        d, m, out = self.d, self.d.month, []
        rows = [(c, self.d.budget[(m, c)], self.spent(m, c)) for c in self.budgeted(m)[0]]
        rows = [(c, b, s) for c, b, s in rows if s is not None]
        over = [c for c, b, s in rows if q(s - b) > 0]
        room = sorted(((b - s, c) for c, b, s in rows if q(b - s) > 0), key=lambda t: (-t[0], t[1]))
        if self.left:
            _, total, spent = self.budgeted(m)
            if spent is not None and q(spent - total) > 0:
                t = f"The total budget is already used up. Every new purchase in a category with a budget adds to the <b>{dop(spent - total)}</b> over."
                if room:
                    t += f" Only {e(join(c for _, c in room))} {'is' if len(room) == 1 else 'are'} still under budget."
                out.append(t)
            else:
                if over:
                    out.append(f"No budget is left for {e(join(over))}. Try not to buy more there this month.")
                if room and spent is not None:
                    out.append(f"Still left in total: <b>{dop(total - spent)}</b>. By category: "
                               + join(f"{e(c)} {num(x)}" for x, c in room) + ".")
            goal, n = d.sleep_goal, d.nights(self.first, d.today)
            if goal is not None and not self.early and not self.few_nights() and q(d.avg_sleep(self.first, d.today)) < goal:
                need = (goal * (len(n) + self.left) - sum(n.values())) / self.left
                after = "night" if self.left == 1 else f"{self.left} nights"
                if need <= 10:
                    out.append(f"To end the month at your sleep goal, you need about <b>{num(need)} hours</b> a night for the last {after}.")
                else:
                    out.append("The sleep goal is hard to reach this month now. Each night at your goal still helps.")
            if d.train_goal is not None:
                full = math.ceil(d.train_goal * self.days / 7) - d.trained(self.first, d.today)
                out.append(f"To meet your workout goal for the whole month, you need <b>{plural(full, 'more workout')}</b> in {plural(self.left, 'day')}."
                           if full > 0 else "You already have enough workouts for the whole month.")
        if not out:
            return ""
        return "<h2>What you can still do</h2><ul>" + "".join(f"<li>{x}</li>" for x in out) + "</ul>"

    def categories(self):
        d, m = self.d, self.d.month
        past = [x for x in d.months if x < m]
        rows = []
        for c in d.cats:
            s, (b, o) = self.spent(m, c), self.budget(m, c)
            lines = d.pick(self.first, d.today, {c})
            if b is None and not lines:
                continue
            rows.append((c, s, b, o, lines))
        rows.sort(key=lambda r: (r[2] is None, -(r[3] or 0), -((r[1] or 0) / r[2] if r[2] else 0), r[0]))
        if not rows:
            return "<h2>Spending by category</h2><p>No spending and no budget this month.</p>"
        top = max([x for r in rows for x in (r[1], r[2]) if x is not None] + [Decimal(1)])
        out = [f"<h2>Spending by category, {mname(m)} so far</h2><p>All amounts are in DOP. The bar is what you spent. The black line is the budget."]
        if not self.early:
            out.append(f" {num(Decimal(100 * self.day) / self.days)}% of the month has passed.")
        out.append("</p>")
        for c, s, b, o, lines in rows:
            if s is None:
                state, word = "none", "not known"
            elif b is None:
                state, word = "none", "no budget set"
            elif q(o) > 0:
                state, word = "bad", f"{num(o)} over"
            else:
                word = self.result(s, b)
                fast = not self.early and s * self.days > b * self.day
                state = "warn" if fast else "good"
                word += ", spending faster than the month" if fast else ""
            text = f"<b>{num(s)}</b> spent"
            if b is not None:
                text += f" of <b>{num(b)}</b> budget"
                if s is not None and b > 0 and s >= 0:
                    text += f" ({num(100 * s / b)}% used)"
            text += "." if lines else ". No purchases recorded."
            w = max(Decimal(0), (s or 0) / top * 100)
            mark = f"<i style='left:{min(b / top * 100, Decimal('99.5')):.2f}%'></i>" if b is not None else ""
            more = []
            back = [l for l in lines if l["refund"] and l["dop"] is not None]
            if back:
                more.append(f"Money that came back is already taken off: {num(-sum(l['dop'] for l in back))}.")
            if o is not None and q(o) > 0:
                big = sorted((l for l in lines if not l["refund"]), key=lambda l: (-l["dop"], l["date"], l["id"]))[:3]
                more.append("Biggest purchases: " + ", ".join(f"{e(l['item'])} {num(l['dop'])} ({dshort(l['date'])})" for l in big) + ".")
            k, n = self.record(c)
            if b is not None and n:
                more.append(f"Over budget in {k} of {plural(n, 'finished month')} with records.")
            if b is not None and s is not None and n >= 3 and q(o) > 0:
                before = [self.spent(x, c) for x in past if d.pick(*self.span(x), {c})]
                if None not in before and s > max(before):
                    more.append("Already more than in any finished month.")
            out.append(f"<div class='cat {state}'><h3>{e(cap(c))} <span>{e(word)}</span></h3><p>{text}</p>"
                       f"<div class=bar aria-hidden=true><div style='width:{w:.2f}%'></div>{mark}</div>"
                       f"<p class=small>{' '.join(more)}</p></div>")
        # same day of the month before
        if past:
            pm = mkey(self.first - timedelta(days=1))
            if pm in past:
                a, b = mbounds(pm)
                same = min(b, a + timedelta(days=self.day - 1))
                out.append(f"<p>All spending up to {dshort(d.today)}: <b>{num(self.spent(m))}</b>. "
                           f"Up to {dshort(same)}, one month before: <b>{num(d.spent(a, same))}</b>.</p>")
        return "".join(out)

    def nights_chart(self):
        d = self.d
        n = d.nights(self.first, d.today)
        if not n:
            return ""
        top = max(max(n.values()), d.sleep_goal or 0, Decimal(1))
        w, h = 10, 100
        svg = []
        for i in range(self.day):
            day = self.first + timedelta(days=i)
            if day in n:
                y = n[day] / top * h
                svg.append(f"<rect x='{i * w + 1}' y='{h - y:.1f}' width='8' height='{y:.1f}' class='{'b' if n[day] < BAD_NIGHT else 'o'}'/>")
        if d.sleep_goal is not None:
            y = h - d.sleep_goal / top * h
            svg.append(f"<line x1='0' x2='{self.day * w}' y1='{y:.1f}' y2='{y:.1f}'/>")
        bad = [x for x, hrs in n.items() if hrs < BAD_NIGHT]
        miss = [self.first + timedelta(days=i) for i in range(self.day) if self.first + timedelta(days=i) not in n]
        goal = f", the line is your goal of {num(d.sleep_goal)} hours" if d.sleep_goal is not None else ""
        text = f"Bad nights (less than 6 hours): <b>{len(bad)} of {len(n)}</b>"
        text += f", on {join(str(x.day) for x in bad)} {MONTHS[self.first.month]}." if bad else "."
        if miss:
            text += f" Not measured: {join(str(x.day) for x in miss)} {MONTHS[self.first.month]}."
        return (f"<h2>Sleep, night by night</h2><svg viewBox='0 0 {self.day * w} {h}' preserveAspectRatio='none' aria-hidden='true'>{''.join(svg)}</svg>"
                f"<p class=small>One bar for each night, from the 1st to the {ordinal(self.day)}. Red is a bad night, a gap is a night not measured{goal}.</p><p>{text}</p>")

    def weeks(self):
        d = self.d
        starts = [min(x) for x in ([l["date"] for l in d.lines], list(d.sleep), d.workouts) if x]
        if not starts:
            return ""
        rows, mon = [], d_monday(d.today)
        for i in range(5):
            a = mon - timedelta(days=7 * i)
            if a < min(starts):
                break
            b = a + timedelta(days=6)
            n = d.nights(a, b)
            slept = f"{num(d.avg_sleep(a, b))} ({len(n)})" if n else "not measured"
            tag = " <em>not finished</em>" if b >= d.today else ""
            rows.append(f"<tr><th>{drange(a, b)}{tag}</th><td>{num(d.spent(a, min(b, d.today)))}</td><td>{slept}</td><td>{d.trained(a, b)}</td></tr>")
        if not rows:
            return ""
        g = [f"{num(d.sleep_goal)} hours of sleep a night"] if d.sleep_goal is not None else []
        g += [f"{d.train_goal.normalize():f} workouts a week"] if d.train_goal is not None else []
        return ("<h2>Week by week</h2><p>Weeks go from Monday to Sunday and can include days of the month before."
                + (f" Your goals: {join(g)}." if g else "") + "</p>"
                + table(["Week", "Spent, DOP", "Hours a night (nights measured)", "Workouts"], rows))

    def link(self):
        bad, pb, nb = self.after("all", True)
        oth, po, no = self.after("all", False)
        if min(nb, no) < MIN_GROUP:
            say = "There are too few nights to compare."
        elif abs(pb - po) < MIN_GAP:
            say = "There is no clear difference."
        else:
            say = (f"You trained after {num(pb)}% of bad nights and after {num(po)}% of other nights. "
                   "This is a link. It does not show the cause.")
        (mb, _, b), (mo, _, o) = self.after(self.d.month, True), self.after(self.d.month, False)
        few = ", few nights" if min(b, o) < MIN_GROUP else ""
        return ("<h2>Do you train after a bad night?</h2><p>" + say + "</p>"
                + table(["Days with a workout", "After a bad night", "After other nights (6 hours or more)"],
                        [f"<tr><th>All months</th><td>{bad}</td><td>{oth}</td></tr>",
                         f"<tr><th>{mname(self.d.month)} so far{few}</th><td>{mb}</td><td>{mo}</td></tr>"]))

    def history(self):
        d, rows, more, gaps = self.d, [], [], []
        for m in reversed(d.months):
            now = m == d.month
            cats, total, spent = self.budgeted(m)
            s, w = self.sleep(m), self.workouts(m)
            a, b = self.span(m)
            per = Decimal(7 * w) / ((b - a).days + 1)
            label = mname(m) + (" <em>so far</em>" if now else "")
            rows.append(f"<tr class='{'now' if now else ''}'><th>{label}</th><td>{num(self.spent(m))}</td>"
                        f"<td>{self.result(spent, total) if cats else 'no budget set'}</td>"
                        f"<td>{num(s) if s is not None else 'not measured'}</td><td>{w}</td><td>{num(per)}</td></tr>")
            sub = []
            for c in d.cats:
                bud, _ = self.budget(m, c)
                lines = d.pick(a, b, {c})
                if bud is None and not lines:
                    continue
                x = self.spent(m, c)
                res = "" if bud is None else self.result(x, bud)
                if self.gap(m, c):
                    gaps.append(f"No {e(c)} purchases are recorded in {mname(m)}. The records may be missing, so the totals for that month and for all months may be too low.")
                    res = "<em>no purchases recorded, may be missing</em>"
                sub.append(f"<tr><th>{e(cap(c))}</th><td>{num(x)}</td><td>{num(bud) if bud is not None else 'not set'}</td><td>{res}</td></tr>")
            if cats:
                sub.append(f"<tr class=now><th>With a budget</th><td>{num(spent)}</td><td>{num(total)}</td><td>{self.result(spent, total)}</td></tr>")
            sub.append(f"<tr class=now><th>All spending</th><td>{num(self.spent(m))}</td><td></td><td></td></tr>")
            train = (f"<p class=small>Days with a workout after a bad night: {self.after(m, True)[0]}. "
                     f"After other nights: {self.after(m, False)[0]}.</p>")
            more.append(f"<details><summary>{mname(m)}{' so far' if now else ''}</summary>"
                        + table(["Category", "Spent, DOP", "Budget, DOP", "Result, DOP"], sub) + train + "</details>")
        s = self.sleep("all")
        rows.append(f"<tr class=now><th>All months</th><td>{num(self.spent('all'))}</td><td></td>"
                    f"<td>{num(s) if s is not None else 'not measured'}</td><td>{self.workouts('all')}</td><td></td></tr>")
        allc = [f"<tr><th>{e(cap(c))}</th><td>{num(self.spent('all', c))}</td></tr>" for c in d.cats]
        more.append("<details><summary>All months together</summary>" + table(["Category", "Spent, DOP"], allc) + "</details>")
        return ("<h2>Month by month</h2>"
                + table(["Month", "All spending, DOP", "Over or under budget, DOP", "Hours a night", "Workouts", "Workouts a week"], rows)
                + "".join(f"<p>{g}</p>" for g in gaps) + "<p>Open a month to see its categories.</p>" + "".join(more))

    def notes(self):
        d, out = self.d, []
        if d.moved:
            out.append("Corrections or deletions written down this month changed an earlier month: "
                       + ", ".join(f"{e(i)} ({e(c)}) in {mname(m)}" for m, i, c in d.moved) + ". Older totals may differ from what you saw before.")
        out += [
            "Corrected lines replace the old ones. Deleted lines do not count, and an older version does not come back.",
            "Refunds are taken off in the month when the money came back, also when the purchase was in an earlier month.",
            "Dollars are changed into DOP with the rate of the month of the line.",
            "Totals are added first and rounded after, so a sum can differ by 0.01.",
            "A category without a budget counts in all spending, but not in the comparison with the budget.",
            "The answer at the top is \"no\" when at least half of the areas that can be judged are off.",
            "\"Fast\" or \"faster than the month\" means that more of the budget is used than of the month, counting today. It is a warning, not a forecast.",
            "Sleep is the average of measured nights only. A night of exactly 6 hours is not a bad night.",
            "Two workouts on one day count as two. \"Close to plan\" means less than one workout behind.",
            f"Sleep and pace are not judged before day {EARLY_DAYS} of the month. Sleep also needs {MIN_NIGHTS} measured nights and half of the nights so far.",
            "Today counts, but it is not over: a purchase or workout can still be added.",
        ]
        return "<h2>How the numbers are made</h2><ul class=small>" + "".join(f"<li>{x}</li>" for x in out) + "</ul>"

    def html(self):
        warn = ""
        if self.d.warn:
            warn = "<div class='tile warn'><h2>Please check the data</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in self.d.warn) + "</ul></div>"
        body = self.top() + warn + self.todo() + self.categories() + self.nights_chart() + self.weeks() + self.link() + self.history() + self.notes()
        return ("<!DOCTYPE html>\n<html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                f"<title>Monday check, {mname(self.d.month)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>\n")


def d_monday(d):
    return d - timedelta(days=d.weekday())


def ordinal(n):
    return f"{n}" + ("th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def table(heads, rows):
    return ("<div class=scroll><table><thead><tr>" + "".join(f"<th>{h}</th>" for h in heads)
            + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")


CSS = """
:root{color-scheme:light;--bad:#b3261e;--warn:#8a5a00;--good:#1b6e3c;--none:#555}
*{box-sizing:border-box}
body{margin:0;background:#f5f5f2;color:#1c1c1c;font:17px/1.5 system-ui,sans-serif}
main{max-width:860px;margin:auto;padding:20px 16px 48px}
h1{font-size:1.7rem;line-height:1.25;margin:.2em 0 .7em}
h2{font-size:1.25rem;margin:2em 0 .4em}
h3{font-size:1.05rem;margin:0;display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px}
p{margin:.35em 0}ul{padding-left:1.2em;margin:.4em 0}li{margin:.3em 0}
header p{color:#444}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.tile,.cat{background:#fff;border-radius:8px;padding:14px 16px;border-top:5px solid var(--c)}
.cat{border-top:0;border-left:5px solid var(--c);margin:10px 0}
.tile h2{margin:0;font-size:1.05rem;color:var(--c)}.cat h3 span{color:var(--c)}
.tile.warn{margin-top:12px}
.bad{--c:var(--bad)}.warn{--c:var(--warn)}.good{--c:var(--good)}.none{--c:var(--none)}
.big{font-size:1.5rem;font-weight:700}
.small{font-size:.9rem;color:#444}
.bar{position:relative;height:14px;background:#e9e9e4;margin:8px 0}
.bar div{height:100%;background:var(--c)}
.bar i{position:absolute;top:-4px;bottom:-4px;width:3px;background:#000}
svg{display:block;width:100%;height:110px;background:#fff}
svg .b{fill:#b3261e}svg .o{fill:#7d97b0}svg line{stroke:#000;stroke-width:1.5;vector-effect:non-scaling-stroke}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:#fff;font-size:.93rem;font-variant-numeric:tabular-nums}
th,td{padding:7px 10px;border-bottom:1px solid #ddd;text-align:right;vertical-align:top}
th:first-child{text-align:left}tbody th{font-weight:400}
.now th,.now td{font-weight:700;background:#f0f0ea}
em{color:#555;font-size:.85em;font-weight:400}
details{background:#fff;border-radius:8px;margin:8px 0;padding:10px 14px}summary{cursor:pointer;font-weight:600}
"""


def main():
    ap = argparse.ArgumentParser(description="Build the Monday check page.")
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    page = Page(Data(args.data))
    html = page.html()
    facts = [dict(measure=m, period=p, group=g, value=int(v) if m == "workouts" else float(v))
             for (m, p, g), v in sorted(page.facts.items())]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "facts.json").write_text(
        "[\n" + ",\n".join("  " + json.dumps(f, ensure_ascii=False) for f in facts) + "\n]\n", encoding="utf-8")


if __name__ == "__main__":
    main()
