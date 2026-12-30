#!/usr/bin/env python3
"""Builds the Monday page: python3 make.py --data <data folder> --out <folder>"""
import argparse
import calendar
import csv
import json
import math
import os
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape

BAD_NIGHT = Decimal(6)        # hours, from the data guide
MIN_DAYS = 7                  # before this day of the month there is no pace verdict
MIN_NIGHTS = 5                # measured nights needed for a sleep verdict
MIN_GROUP = 20                # nights needed in each group to compare them
CLOSE = Decimal("0.05")       # "close" means within 5%
BASE = "DOP"
ZERO = Decimal(0)


# ---------- reading ----------
def rows(folder, name):
    path = os.path.join(folder, name)
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in r.items() if k is not None}
                for r in csv.DictReader(f)]


def num(text):
    try:
        d = Decimal(text)
        return d if d.is_finite() else None
    except (InvalidOperation, TypeError):
        return None


def r2(x):
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------- purchases ----------
def live_lines(lines, as_of):
    """The lines that count, as known at the end of the day as_of.

    Every line is grouped under its original line. The last event of the group
    decides: a correction replaces, a deletion removes.
    """
    known = [l for l in lines if l["recorded"] <= as_of]
    by_id = {l["id"]: l for l in known}
    groups = {}
    for pos, line in enumerate(known):
        root, depth, seen = line, 0, {line["id"]}
        while root["type"] in ("correction", "deleted"):
            parent = by_id.get(root["refers_to"])
            if parent is None or parent["id"] in seen:
                break
            root, depth = parent, depth + 1
            seen.add(root["id"])
        groups.setdefault(root["id"], []).append((line["recorded"], depth, pos, line, root))
    out = []
    for events in groups.values():
        _, _, _, line, root = max(events, key=lambda e: e[:3])
        if line["type"] != "deleted":
            out.append(dict(line, sign=-1 if root["type"] == "refund" else 1))
    return out


def in_dop(line, rates):
    """Signed amount in DOP, or None when it cannot be worked out."""
    amount = num(line["amount"])
    if amount is None:
        return None
    if line["currency"] == BASE:
        rate = Decimal(1)
    elif line["currency"] == "USD":
        rate = rates.get(line["date"][:7])
    else:
        rate = None
    return None if rate is None else amount * rate * line["sign"]


def total(lines):
    """Sum of the lines; None (missing) if any amount is not known."""
    values = [l["dop"] for l in lines]
    return None if any(v is None for v in values) else sum(values, ZERO)


# ---------- words and numbers ----------
def money(x):
    return "missing" if x is None else f"{r2(x):,.2f}"


def two(x):
    return f"{r2(Decimal(x)):,.2f}"


def plural(n, word):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def day_name(d, year=False):
    return f"{d.day} {calendar.month_name[d.month]}" + (f" {d.year}" if year else "")


def month_name(m):
    return f"{calendar.month_name[int(m[5:])]} {m[:4]}"


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def next_month(m):
    y, n = int(m[:4]), int(m[5:])
    return f"{y + n // 12:04d}-{n % 12 + 1:02d}"


GOOD, NEAR, BAD, EARLY, NONE = "good", "near", "bad", "early", "none"
WORD = {GOOD: "On track", NEAR: "Close", BAD: "Behind", EARLY: "Too early to say", NONE: "Cannot say"}


def build(folder):
    with open(os.path.join(folder, "today.txt"), encoding="utf-8-sig") as f:
        today = date.fromisoformat(f.read().strip())
    tday = today.isoformat()
    cur = tday[:7]
    ndays = calendar.monthrange(today.year, today.month)[1]
    dayno, left_days = today.day, ndays - today.day
    share = Decimal(dayno) / Decimal(ndays)
    notes = []

    rates = {r["month"]: num(r["usd_to_dop"]) for r in rows(folder, "rates.csv")}
    goals = {r["goal"]: num(r["value"]) for r in rows(folder, "goals.csv")}
    budget = {(r["month"], r["category"]): num(r["amount_dop"]) for r in rows(folder, "budget.csv")
              if r["month"] <= cur and num(r["amount_dop"]) is not None}

    raw = rows(folder, "purchases.csv")
    lines, ids = [], set()
    for l in raw:
        if l["id"] in ids:
            notes.append(f"Purchase line {l['id']} is in the file more than once. Only the first one counts.")
            continue
        ids.add(l["id"])
        lines.append(l)
    for l in lines:
        if l["type"] in ("correction", "deleted") and l["refers_to"] not in ids:
            notes.append(f"Line {l['id']} changes a line that is not in the file.")
    live = live_lines(lines, tday)
    future = [l for l in live if l["date"] > tday]
    unseen = sum(l["recorded"] > tday for l in lines)
    if future or unseen:
        notes.append(f"{plural(len(future) + unseen, 'purchase line')} dated or recorded after today: not counted.")
    live = [l for l in live if l["date"] <= tday]
    for l in live:
        l["dop"] = in_dop(l, rates)
        if l["dop"] is None:
            notes.append(f"Line {l['id']} ({l['date']}) cannot be turned into DOP: the rate or the amount "
                         "is missing. Every total that needs it is shown as missing.")

    nights = {}
    for r in rows(folder, "sleep.csv"):
        h = num(r["hours"])
        if h is not None and r["date"] <= tday:
            if r["date"] in nights:
                notes.append(f"The night of {r['date']} is in the file more than once. The last one counts.")
            nights[r["date"]] = h
    workouts = [r for r in rows(folder, "workouts.csv") if r["date"] <= tday]
    trained = {w["date"] for w in workouts}

    # months: from the first data to the current month, without holes
    firsts = {"p": min((l["date"][:7] for l in live), default=cur),
              "w": min((w["date"][:7] for w in workouts), default=cur)}
    starts = list(firsts.values()) + [d[:7] for d in nights] + [m for m, _ in budget]
    months, m = [], min(starts)
    while m <= cur:
        months.append(m)
        m = next_month(m)
    cats = sorted({l["category"] for l in live} | {c for _, c in budget})
    past = months[:-1]

    # ---------- the named measures ----------
    facts, F = [], {}

    def fact(measure, period, group, value):
        if value is None:
            return
        value = r2(Decimal(value))
        F[measure, period, group] = value
        facts.append({"measure": measure, "period": period, "group": group,
                      "value": int(value) if measure == "workouts" else float(value)})

    def pick(period, seq, key):
        return [x for x in seq if period == "all" or key(x)[:7] == period]

    groups = {}
    for p in months + ["all"]:
        if p == "all" or p >= firsts["p"]:
            mine = pick(p, live, lambda l: l["date"])
            for c in cats:
                fact("spent", p, c, total([l for l in mine if l["category"] == c]))
            fact("spent", p, "all", total(mine))
        for c in cats:
            if (p, c) in budget:
                b = budget[p, c]
                fact("budget", p, c, b)
                s = F.get(("spent", p, c))
                if s is not None:
                    fact("over_budget", p, c, max(ZERO, s - b))
        ds = pick(p, sorted(nights), lambda d: d)
        if ds:
            fact("hours_slept", p, "all", sum(nights[d] for d in ds) / len(ds))
        if p == "all" or p >= firsts["w"]:
            fact("workouts", p, "all", len(pick(p, workouts, lambda w: w["date"])))
        for name, test in (("trained_after_bad_night", lambda d: nights[d] < BAD_NIGHT),
                           ("trained_after_other_night", lambda d: nights[d] >= BAD_NIGHT)):
            g = [d for d in ds if test(d)]
            hit = sum(d in trained for d in g)
            groups[name, p] = (hit, len(g))
            if g:
                fact(name, p, "all", Decimal(100 * hit) / len(g))

    def spent_between(a, b, only=None):
        return total([l for l in live if a <= l["date"] <= b and (only is None or l["category"] in only)])

    week0 = (today - timedelta(days=6)).isoformat()

    # ---------- money ----------
    bcats = [c for c in cats if (cur, c) in budget]
    ucats = [c for c in cats if c not in bcats]
    m1 = cur + "-01"
    btotal = sum((budget[cur, c] for c in bcats), ZERO)
    bspent = spent_between(m1, tday, set(bcats))
    uspent = spent_between(m1, tday, set(ucats))
    pace = btotal * share
    overs = sorted((c for c in bcats if F.get(("over_budget", cur, c), 0) > 0),
                   key=lambda c: (-F["over_budget", cur, c], c))
    if not bcats or bspent is None:
        mstat = NONE
    elif bspent > btotal:
        mstat = BAD
    elif dayno < MIN_DAYS:
        mstat = NEAR if overs else EARLY
    elif bspent > pace * (1 + CLOSE):
        mstat = BAD
    elif bspent > pace or overs:
        mstat = NEAR
    else:
        mstat = GOOD

    if not bcats:
        mwhy, mmain, msub = "no budget is set for this month", money(F.get(("spent", cur, "all"))), "DOP spent, no budget set"
    elif bspent is None:
        mwhy, mmain, msub = "a rate or an amount is missing", "missing", "a rate or an amount is missing"
    else:
        mmain, msub = money(bspent), f"DOP spent of a {money(btotal)} budget"
        if bspent > btotal:
            mwhy = f"already {money(bspent - btotal)} DOP over the whole month's budget"
        elif bspent > pace:
            mwhy = f"{money(bspent - pace)} DOP more than the budget share for {plural(dayno, 'day')}"
        else:
            mwhy = f"{money(pace - bspent)} DOP under the budget share for {plural(dayno, 'day')}"
    mfacts = []
    if bcats and bspent is not None:
        mfacts.append(f"Budget share for {dayno} of {ndays} days: {money(pace)}.")
        if bspent <= btotal:
            per = f", or {money((btotal - bspent) / left_days)} a day" if left_days else ""
            mfacts.append(f"Left: {money(btotal - bspent)}{per}.")
        if overs:
            c = overs[0]
            mfacts.append(f"Largest overrun: <b>{escape(c)}</b>, {money(F['over_budget', cur, c])} over its budget.")
        room = [c for c in bcats if F.get(("spent", cur, c)) is not None and F["spent", cur, c] < budget[cur, c]]
        if bspent > btotal and room:
            mfacts.append("Still under budget: " + join(
                f"{escape(c)} ({money(budget[cur, c] - F['spent', cur, c])} left)" for c in room) + ".")
    if bcats and ucats:
        mfacts.append(f"Not in this comparison, because no budget is set: {join(map(escape, ucats))}, "
                      f"{money(uspent)} spent.")

    # ---------- sleep ----------
    sgoal = goals.get("hours_of_sleep_per_night")
    ds = [d for d in sorted(nights) if d[:7] == cur]
    avg = F.get(("hours_slept", cur, "all"))
    exact = sum(nights[d] for d in ds) / len(ds) if ds else None
    if sgoal is None:
        sstat, swhy = NONE, "no goal is set"
    elif avg is None:
        sstat, swhy = (EARLY if dayno < MIN_DAYS else NONE), "no night measured yet"
    else:
        diff = r2(exact) - sgoal
        swhy = (f"{two(-diff)} hours a night below the goal" if diff < 0 else
                f"{two(diff)} hours a night above the goal" if diff > 0 else "exactly at the goal")
        if len(ds) < MIN_NIGHTS:
            sstat = EARLY if dayno < MIN_DAYS else NONE
        elif len(ds) * 2 < dayno:
            sstat, swhy = NONE, f"only {len(ds)} of {dayno} nights are measured"
        else:
            sstat = GOOD if exact >= sgoal else NEAR if exact >= sgoal * (1 - CLOSE) else BAD
    sfacts = [f"{len(ds)} of {dayno} nights measured, {dayno - len(ds)} missing."]
    if ds:
        sfacts.append(f"Bad nights (less than {BAD_NIGHT} hours): {groups['trained_after_bad_night', cur][1]}.")
    lw = [nights[d] for d in sorted(nights) if d >= week0]
    if lw:
        sfacts.append(f"Last 7 days: {two(sum(lw) / len(lw))} hours a night ({len(lw)} measured).")
    if sgoal is not None and ds and exact < sgoal and left_days:
        need = (sgoal * (len(ds) + left_days) - sum(nights[d] for d in ds)) / left_days
        sfacts.append(f"To end the month at the goal: {two(need)} hours a night for the "
                      f"{plural(left_days, 'night')} left.")

    # ---------- workouts ----------
    wgoal = goals.get("workouts_per_week")
    wn = sum(w["date"][:7] == cur for w in workouts)
    wlast = sum(w["date"] >= week0 for w in workouts)
    wfacts = []
    if wgoal is None:
        wstat, wwhy = NONE, "no goal is set"
    else:
        wpace, wfull = wgoal * dayno / 7, wgoal * ndays / 7
        short = wpace - wn
        wwhy = (f"{two(short)} short of the goal for {plural(dayno, 'day')}" if short > 0
                else f"at or above the goal for {plural(dayno, 'day')}")
        wstat = GOOD if short <= 0 else EARLY if dayno < MIN_DAYS else NEAR if short < 1 else BAD
        wfacts.append(f"Goal for {plural(dayno, 'day')}: {two(wpace)}. That is {two(Decimal(wn * 7) / dayno)} "
                      f"a week against a goal of {wgoal}.")
    wfacts.append(f"Last 7 days: {plural(wlast, 'workout')}.")
    if wgoal is not None and wn < wfull and left_days:
        wfacts.append(f"To end the month at the goal ({two(wfull)}): {math.ceil(wfull - wn)} more in "
                      f"{plural(left_days, 'day')}.")

    # ---------- verdict ----------
    areas = [("Money", mstat, mwhy, mmain, msub, mfacts),
             ("Sleep", sstat, swhy, two(avg) if avg is not None else "none",
              "hours a night" + (f", goal {sgoal}" if sgoal is not None else ""), sfacts),
             ("Workouts", wstat, wwhy, str(wn),
              "this month" + (f", goal {wgoal} a week" if wgoal is not None else ""), wfacts)]
    judged = [s for _, s, *_ in areas if s in (GOOD, NEAR, BAD)]
    if not judged:
        tone, verdict = EARLY, "Too early to say."
    elif BAD in judged:
        tone, verdict = (NEAR, "Only partly.") if GOOD in judged else (BAD, "No, not so far.")
    elif NEAR in judged:
        tone, verdict = NEAR, "Almost."
    elif len(judged) < len(areas):
        tone, verdict = GOOD, "Yes, for what can be judged so far."
    else:
        tone, verdict = GOOD, "Yes."

    # ---------- page ----------
    h = []
    w = h.append
    mn = calendar.month_name[today.month]
    w(f"<header><p class=k>Is {mn} going well?</p><h1 class={tone}>{verdict}</h1><ul class=why>")
    for name, stat, why, *_ in areas:
        w(f"<li><b class={stat}>{name}: {WORD[stat].lower()}</b> &ndash; {why}.</li>")
    w("</ul>")
    if dayno < MIN_DAYS and past:
        lm, parts = past[-1], []
        bc = [c for c in cats if (lm, c) in budget]
        got = total([l for l in live if l["date"][:7] == lm and l["category"] in bc]) if lm >= firsts["p"] else None
        if bc and got is not None:
            d = sum(budget[lm, c] for c in bc) - got
            parts.append(f"{money(abs(d))} DOP {'over' if d < 0 else 'under'} the total budget")
        if ("hours_slept", lm, "all") in F:
            parts.append(f"{two(F['hours_slept', lm, 'all'])} hours of sleep a night")
        if ("workouts", lm, "all") in F:
            parts.append(plural(int(F["workouts", lm, "all"]), "workout"))
        if parts:
            w(f"<p><b>How {calendar.month_name[int(lm[5:])]} ended:</b> {join(parts)}.</p>")
    w(f"<p class=mut>As of {calendar.day_name[today.weekday()]} {day_name(today, True)}, day {dayno} of {ndays}. "
      "The month is not finished.</p></header><div class=cards>")
    for name, stat, _, big, sub, items in areas:
        w(f"<section class='card {stat}'><h2>{name}<span class=tag>{WORD[stat]}</span></h2>"
          f"<p class=big>{big}</p><p class=mut>{sub}</p><ul>" + "".join(f"<li>{i}</li>" for i in items)
          + "</ul></section>")
    w("</div>")

    # late changes to finished months
    cutoff = (today - timedelta(days=7)).isoformat()
    before = [dict(l, dop=in_dop(l, rates)) for l in live_lines(lines, cutoff)]
    changes = []
    for p in past:
        if p < cutoff[:7]:
            old, new = total([l for l in before if l["date"][:7] == p]), F.get(("spent", p, "all"))
            if old is not None and new is not None and r2(old) != new:
                d = new - r2(old)
                changes.append(f"{month_name(p)} went {'up' if d > 0 else 'down'} by {money(abs(d))} DOP to {money(new)}")
    if changes:
        w(f"<p class=note><b>A finished month changed.</b> Because of changes recorded in the last 7 days, "
          f"{join(changes)}.</p>")

    # categories
    vals = [v for c in cats for v in (F.get(("spent", cur, c)), budget.get((cur, c))) if v is not None]
    top = max(vals + [Decimal(1)])
    w(f"<section><h2>Where the money went in {mn}</h2><p class=mut>DOP, {mn} 1 to {dayno}. Bar: spent. "
      "Black line: budget for the whole month.</p><div class=scroll><table><thead><tr><th>Category<th class=n>Spent"
      "<th class=n>Budget<th class=n>Over budget<th class=barh><th>Status<th>Finished months over budget</thead><tbody>")
    order = overs + sorted((c for c in cats if c not in overs),
                           key=lambda c: (c in ucats, -F.get(("spent", cur, c), ZERO), c))
    for c in order:
        s, b = F.get(("spent", cur, c)), budget.get((cur, c))
        if b is None:
            st, word = NONE, "No budget set"
        elif s is None:
            st, word = NONE, "Cannot say"
        elif s > b:
            st, word = BAD, "Over budget"
        elif dayno < MIN_DAYS:
            st, word = EARLY, "Too early to say"
        elif s > b * share:
            st, word = NEAR, "Above its share so far"
        else:
            st, word = GOOD, "On track"
        width = max(ZERO, (s or ZERO) / top * 100)
        mark = f"<i style='left:{b / top * 100:.2f}%'></i>" if b is not None else ""
        hist = [F["over_budget", p, c] for p in past if ("over_budget", p, c) in F]
        w(f"<tr><th>{escape(c)}<td class=n>{money(s)}<td class=n>{money(b) if b is not None else 'not set'}"
          f"<td class=n>{money(F['over_budget', cur, c]) if ('over_budget', cur, c) in F else '&ndash;'}"
          f"<td><div class='bar {st}'><u style='width:{width:.2f}%'></u>{mark}</div>"
          f"<td class='st {st}'>{word}<td>{f'{sum(x > 0 for x in hist)} of {len(hist)}' if hist else '&ndash;'}")
    allspent = F.get(("spent", cur, "all"))
    w(f"</tbody><tfoot><tr><th>All<td class=n>{money(allspent)}<td colspan=5></tfoot></table></div>")
    if past and past[-1] >= firsts["p"]:
        lm = past[-1]
        end = min(dayno, calendar.monthrange(int(lm[:4]), int(lm[5:]))[1])
        prev = spent_between(lm + "-01", f"{lm}-{end:02d}")
        if prev is not None and allspent is not None:
            d = r2(allspent) - r2(prev)
            w(f"<p>Same days last month ({calendar.month_name[int(lm[5:])]} 1 to {end}): {money(prev)} DOP. "
              + (f"This month is {money(abs(d))} DOP {'higher' if d > 0 else 'lower'}." if d else "No difference.") + "</p>")
    over_months = counted = 0
    for p in past:
        bc = [c for c in cats if (p, c) in budget]
        got = total([l for l in live if l["date"][:7] == p and l["category"] in bc]) if p >= firsts["p"] else None
        if bc and got is not None:
            counted += 1
            over_months += got > sum(budget[p, c] for c in bc)
    if counted:
        w(f"<p>In {over_months} of {plural(counted, 'finished month')}, the categories with a budget went over their total budget."
          + (" When this happens most of the time, either the spending or the budgets need to change."
             if counted >= 3 and over_months * 2 > counted else "") + "</p>")
    w("</section>")

    # day by day chart
    step, H, scale = 20, 120, 10
    svg = [f"<svg viewBox='0 0 {ndays * step + 30} {H + 48}' role=img aria-label='Hours slept and workouts for each day'>"]
    if sgoal is not None:
        y = H - float(sgoal) * scale
        svg.append(f"<line x1=0 x2={ndays * step} y1={y:.1f} y2={y:.1f} class=goal />"
                   f"<text x={ndays * step + 3} y={y + 4:.1f}>{sgoal} h</text>")
    for d in range(1, ndays + 1):
        key, x = f"{cur}-{d:02d}", (d - 1) * step
        if key in nights:
            hh = min(float(nights[key]) * scale, H)
            svg.append(f"<rect x={x + 3} y={H - hh:.1f} width=14 height={hh:.1f} class="
                       f"{'badn' if nights[key] < BAD_NIGHT else 'okn'}><title>{key}: {nights[key]} h</title></rect>")
        elif d <= dayno:
            svg.append(f"<text x={x + 10} y={H - 4} class=c>?</text>")
        k = sum(q["date"] == key for q in workouts)
        if k:
            svg.append(f"<circle cx={x + 10} cy={H + 14} r=7 class=wo />"
                       f"<text x={x + 10} y={H + 18} class='c wt'>{k}</text>")
        if d == 1 or d % 5 == 0:
            svg.append(f"<text x={x + 10} y={H + 40} class=c>{d}</text>")
    svg.append("</svg>")
    w(f"<section><h2>Nights and workouts in {mn}</h2><p class=mut>Column: hours slept, orange when less than {BAD_NIGHT}. "
      "&ldquo;?&rdquo;: not measured. Green dot: number of workouts that day.</p>" + "<div class=scroll>" + "".join(svg) + "</div></section>")

    # bad nights
    (bh, bn), (oh, on) = groups["trained_after_bad_night", "all"], groups["trained_after_other_night", "all"]
    bp, op = F.get(("trained_after_bad_night", "all", "all")), F.get(("trained_after_other_night", "all", "all"))
    span = f"{month_name(months[0])} to today"
    w("<section><h2>Do you train after a bad night?</h2>")
    if bn and on:
        w(f"<p>After a bad night you trained on <b>{two(bp)}%</b> of days ({bh} of {bn}). After the other nights: "
          f"<b>{two(op)}%</b> ({oh} of {on}). Period: {span}.</p>")
        if min(bn, on) < MIN_GROUP:
            w("<p class=mut>There are too few nights to draw a conclusion.</p>")
        else:
            w("<p class=mut>This is a link, not proof that one causes the other.</p>")
    else:
        w("<p>There are not yet enough measured nights to compare.</p>")
    w("</section>")

    # earlier months
    def label(p):
        return ("All months" if p == "all" else month_name(p)) + (" (not finished)" if p == cur else "")

    def cell(measure, p, g, missing):
        v = F.get((measure, p, g))
        return f"<td class=n>{missing if v is None else f'{int(v):,}' if measure == 'workouts' else f'{v:,.2f}'}"

    w("<details><summary>All months in numbers</summary>")
    heads = "".join(f"<th class=n>{escape(c)}" for c in cats)
    for title, measure, tot in (("Spent, DOP", "spent", True), ("Budget, DOP", "budget", False),
                                ("Over budget, DOP", "over_budget", False)):
        w(f"<h3>{title}</h3><div class=scroll><table><thead><tr><th>Month{heads}{'<th class=n>All' if tot else ''}</thead><tbody>")
        for p in months + (["all"] if tot else []):
            miss = "missing" if measure == "spent" else "not set" if measure == "budget" else "&ndash;"
            w(f"<tr><th>{label(p)}" + "".join(cell(measure, p, c, miss) for c in cats)
              + (cell(measure, p, "all", miss) if tot else ""))
        w("</table></div>")
    empty = [f"{escape(c)} in {month_name(p)}" for p in past if p >= firsts["p"] for c in cats
             if (p, c) in budget and not any(l["date"][:7] == p and l["category"] == c for l in live)]
    if empty:
        w(f"<p><b>Please check:</b> there is a budget but not one purchase for {join(empty)}. "
          "It is counted as 0.00, but purchases may not have been recorded.</p>")
    w("<h3>Sleep and workouts</h3><div class=scroll><table><thead><tr><th>Month<th class=n>Hours a night<th class=n>Nights measured"
      "<th class=n>Workouts<th class=n>Trained after a bad night<th class=n>Trained after other nights</thead><tbody>")
    for p in months + ["all"]:
        n = len(pick(p, sorted(nights), lambda d: d))
        w(f"<tr><th>{label(p)}{cell('hours_slept', p, 'all', 'not measured')}<td class=n>{n}{cell('workouts', p, 'all', 'missing')}")
        for g in ("trained_after_bad_night", "trained_after_other_night"):
            v = F.get((g, p, "all"))
            w("<td class=n>" + (f"{two(v)}% ({groups[g, p][0]} of {groups[g, p][1]})" if v is not None else "no such nights"))
    w("</table></div><p class=mut>One month has few nights, so the percentages of single months move a lot by chance.</p></details>")

    # how it is counted
    def last(seq):
        return max(seq, default="none")
    w("<details><summary>How this is counted</summary><ul>")
    for t in (
        "All money is in DOP. A line in USD uses the rate of its own month. Corrected lines count once, deleted lines "
        "do not count, and a refund lowers the month and category in which the money came back.",
        "Money is compared with an even share of the budget: today counts as a full day. Categories without a budget are left out.",
        f"Money is on track at or below that share with no category over its budget. It is close when a category is over, "
        f"or the total is up to {CLOSE * 100:.0f}% above the share. It is behind above that, or when the whole budget is used up.",
        f"Sleep is on track when the average of the measured nights reaches the goal, close when it is up to {CLOSE * 100:.0f}% short, "
        "and behind below that. Nights not measured are left out, not counted as zero.",
        "The workout goal is the weekly goal x days / 7. Close means less than one workout short.",
        f"Before day {MIN_DAYS} of the month the page says it is too early, unless the whole budget is already used up or a goal is already met. "
        f"Sleep is not judged with fewer than {MIN_NIGHTS} measured nights, or when less than half of the nights are measured.",
        "The top line says yes when every area that can be judged is on track, almost when one is only close, "
        "only partly when some are on track and some behind, and no when at least one is behind and none is on track.",
        "&ldquo;All months&rdquo; includes the unfinished month. Totals are rounded only at the end, so parts can differ from a total by 0.01.",
        f"Newest entries: purchases {last(l['date'] for l in live)}, sleep {last(nights)}, workouts {last(trained)}.",
    ):
        w(f"<li>{t}</li>")
    w("</ul></details>")
    if notes:
        w("<section class=note><h2>Problems in the data</h2><ul>" + "".join(f"<li>{escape(n)}</li>" for n in notes) + "</ul></section>")

    page = ("<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{month_name(cur)}: is it going well?</title><style>{CSS}</style></head><body><main>"
            + "\n".join(h) + "</main></body></html>\n")
    return page, facts


CSS = """
:root{color-scheme:light;--good:#1b7a43;--near:#8a5a00;--bad:#b3261e;--none:#5b6470;--early:#5b6470}
*{box-sizing:border-box}body{margin:0;background:#f4f5f7;color:#1c2126;font:16px/1.45 system-ui,sans-serif}
main{max-width:960px;margin:auto;padding:20px 16px 40px}header,section,details,.note{background:#fff;border-radius:10px;padding:16px 18px;margin:0 0 14px}
h1{font-size:2.2rem;line-height:1.1;margin:2px 0 10px}h2{font-size:1.1rem;margin:0 0 6px}h3{font-size:1rem;margin:16px 0 4px}
p{margin:6px 0}.k{font-size:1.1rem;margin:0}.mut{color:#5b6470;font-size:.9rem}ul{margin:6px 0;padding-left:18px}.why{list-style:none;padding:0}
h1.good,b.good,.st.good{color:var(--good)}h1.near,b.near,.st.near{color:var(--near)}h1.bad,b.bad,.st.bad{color:var(--bad)}h1.early,b.early,b.none,.st.early,.st.none{color:var(--none)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-bottom:14px}.card{margin:0;border-top:5px solid var(--none)}
.card.good{border-color:var(--good)}.card.near{border-color:var(--near)}.card.bad{border-color:var(--bad)}.card li{font-size:.92rem;margin:3px 0}
.tag{float:right;font-size:.85rem;font-weight:600}.good .tag{color:var(--good)}.near .tag{color:var(--near)}.bad .tag{color:var(--bad)}
.big{font-size:1.9rem;font-weight:700;margin:0;line-height:1.2}.note{border-left:5px solid var(--near)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid #e4e7ea;vertical-align:middle}
thead th{color:#5b6470;font-weight:600}.n{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}tbody th{white-space:nowrap}.barh{min-width:130px}
.bar{position:relative;height:14px;background:#eceef1}.bar u{position:absolute;left:0;top:0;bottom:0;background:#7d8894}.bar.bad u{background:#d0564e}
.bar.good u{background:#4c9a6c}.bar.near u{background:#c98f2b}.bar i{position:absolute;top:-3px;bottom:-3px;width:3px;margin-left:-2px;background:#111}
svg{width:100%;min-width:600px;height:auto;display:block}svg text{font-size:11px;fill:#5b6470}.c{text-anchor:middle}.okn{fill:#7f9cc0}.badn{fill:#d9822b}.goal{stroke:#1c2126;stroke-dasharray:4 3}
.wo{fill:#1b7a43}svg text.wt{fill:#fff;font-weight:700}summary{cursor:pointer;font-weight:600}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    page, facts = build(a.data)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    with open(os.path.join(a.out, "facts.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write("[\n" + ",\n".join(" " + json.dumps(x, ensure_ascii=False) for x in facts) + "\n]\n")


if __name__ == "__main__":
    main()
