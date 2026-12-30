#!/usr/bin/env python3
"""Monday page: is this month going well?

python3 result/make.py --data <data folder> --out <folder>
writes index.html and facts.json. Standard library only. The day is taken
from today.txt, never from the clock.
"""
import argparse
import calendar
import csv
import datetime as dt
import html
import json
import math
import os
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

ZERO = Decimal(0)
CENT = Decimal("0.01")
BAD_NIGHT = Decimal(6)      # hours, from the data guide
WATCH_SHARE = Decimal("0.9")  # page rule: part of a budget used that needs care
PACE_MARGIN = Decimal("0.1")  # page rule: budgets used this much ahead of the days needs care
EARLY_DAYS = 7              # page rule: before this day nothing is called good
MIN_NIGHTS = 3              # page rule: fewer measured nights are not judged
MAX_NIGHT = Decimal(10)     # page rule: a needed average above this is out of reach
WEEKS_SHOWN = 6

esc = lambda s: html.escape(str(s), quote=True)


# ---------- reading ----------
def read_csv(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() if not isinstance(v, list) else ""
                 for k, v in row.items()} for row in csv.DictReader(f)]


def to_dec(text):
    try:
        d = Decimal(text)
    except (InvalidOperation, TypeError):
        return None
    return d if d.is_finite() else None


def to_date(text):
    try:
        return dt.datetime.strptime(text, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def ym(d):
    return "%04d-%02d" % (d.year, d.month)


def month_days(m):
    return calendar.monthrange(int(m[:4]), int(m[5:7]))[1]


def next_month(m):
    y, n = int(m[:4]), int(m[5:7])
    return "%04d-%02d" % ((y + 1, 1) if n == 12 else (y, n + 1))


# ---------- purchases ----------
def resolve(rows, warn):
    """Return the lines that count, each with a sign and the line it started from."""
    by_id, order = {}, []
    for pos, r in enumerate(rows):
        if r["id"] in by_id:
            warn("Line id %s appears more than once. Only the first one is used." % r["id"])
            continue
        r = dict(r, pos=pos)
        by_id[r["id"]] = r
        order.append(r)
    changes, roots = defaultdict(list), []
    for r in order:
        if r["type"] in ("purchase", "refund"):
            roots.append(r)
        elif r["type"] in ("correction", "deleted"):
            if r["refers_to"] in by_id:
                changes[r["refers_to"]].append(r)
            else:
                warn("Line %s changes line %s, which does not exist. It is not counted."
                     % (r["id"], r["refers_to"] or "(empty)"))
        else:
            warn("Line %s has the unknown type '%s'. It is not counted." % (r["id"], r["type"]))
    for r in order:
        if r["type"] == "deleted" and changes[r["id"]]:
            warn("Line %s was changed after it deleted another line. The deleted line stays "
                 "deleted." % r["id"])
    live = []
    for root in roots:
        line, seen = root, set()
        # The last recorded change to a line wins; a changed line can be changed again.
        while line["type"] != "deleted" and changes[line["id"]] and line["id"] not in seen:
            seen.add(line["id"])
            line = max(changes[line["id"]], key=lambda c: (c["recorded"], c["pos"]))
        if line["type"] != "deleted":
            live.append(dict(line, sign=-1 if root["type"] == "refund" else 1, root=root))
    return live, by_id


def price(live, rates, today, warn):
    """Add date and DOP value. dop is None when it cannot be worked out."""
    out, no_rate = [], set()
    for r in live:
        d = to_date(r["date"])
        if d is None:
            warn("Line %s has no valid date. It is not counted." % r["id"])
            continue
        if d > today:
            warn("Line %s is dated after today. It is not counted." % r["id"])
            continue
        amount, m, dop = to_dec(r["amount"]), ym(d), None
        cur = r["currency"].upper()
        if amount is None:
            warn("Line %s has no valid amount. Its totals are shown as not known." % r["id"])
        elif amount < 0:
            warn("Line %s has an amount below zero. Its totals are shown as not known." % r["id"])
        elif cur == "DOP":
            dop = amount * r["sign"]
        elif cur == "USD":
            if rates.get(m):
                dop = amount * rates[m] * r["sign"]
            elif m not in no_rate:
                no_rate.add(m)
                warn("There is no dollar rate for %s. Totals with dollars in that month "
                     "are shown as not known." % m)
        else:
            warn("Line %s has the unknown currency '%s'. Its totals are shown as not known."
                 % (r["id"], r["currency"]))
        out.append(dict(r, d=d, m=m, dop=dop, category=r["category"] or "(no category)"))
    return out


def total(lines):
    """Exact sum, or None when one part is not known."""
    s = ZERO
    for x in lines:
        if x["dop"] is None:
            return None
        s += x["dop"]
    return s


# ---------- formats ----------
def q2(x, how=ROUND_HALF_UP):
    if not isinstance(x, Decimal):
        x = Decimal(x)
    r = x.quantize(CENT, rounding=how)
    return abs(r) if r == 0 else r


def num(x, how=ROUND_HALF_UP):
    return "not known" if x is None else "{:,.2f}".format(q2(x, how))


def plural(n, one, many=None):
    return "%s %s" % ("{:,}".format(n), one if n == 1 else (many or one + "s"))


def month_name(m):
    return "%s %s" % (calendar.month_name[int(m[5:7])], m[:4])


def day_name(d, year=True):
    s = "%d %s" % (d.day, calendar.month_abbr[d.month])
    return s + " %d" % d.year if year else s


def joined(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ---------- everything the page needs ----------
def compute(folder):
    warnings = []

    def warn(t):
        if t not in warnings:
            warnings.append(t)

    with open(os.path.join(folder, "today.txt"), encoding="utf-8-sig") as f:
        today = to_date(f.read().strip())
    if today is None:
        sys.exit("today.txt does not hold a day like YYYY-MM-DD")
    cur = ym(today)

    rates = {}
    for r in read_csv(folder, "rates.csv"):
        v = to_dec(r["usd_to_dop"])
        if v is not None and v > 0:
            rates[r["month"]] = v

    rows = read_csv(folder, "purchases.csv")
    live, by_id = resolve(rows, warn)
    lines = price(live, rates, today, warn)

    budget = {}
    for r in read_csv(folder, "budget.csv"):
        v = to_dec(r["amount_dop"])
        key = (r["month"], r["category"])
        if v is None or v < 0:
            warn("The budget for %s in %s is not a valid number. It is left out." % key[::-1])
        elif key in budget:
            warn("There is more than one budget for %s in %s. The last one is used." % key[::-1])
            budget[key] = v
        else:
            budget[key] = v

    sleep = {}
    for r in read_csv(folder, "sleep.csv"):
        d, h = to_date(r["date"]), to_dec(r["hours"])
        if d is None or (h is None and r["hours"]) or (h is not None and not 0 <= h <= 24):
            warn("A sleep line (%s) is not valid. It is left out." % (r["date"] or "no date"))
        elif h is None:
            pass  # not measured
        elif d > today:
            warn("Sleep on %s is after today. It is left out." % d)
        elif d in sleep:
            warn("Sleep on %s appears more than once. The first line is used." % d)
        else:
            sleep[d] = h

    workouts = defaultdict(int)
    for r in read_csv(folder, "workouts.csv"):
        d = to_date(r["date"])
        if d is None:
            warn("A workout line has no valid date. It is left out.")
        elif d > today:
            warn("A workout on %s is after today. It is left out." % d)
        else:
            workouts[d] += 1

    goals = {r["goal"]: to_dec(r["value"]) for r in read_csv(folder, "goals.csv")}

    days = [x["d"] for x in lines] + list(sleep) + list(workouts)
    first = min(days) if days else today
    months, m = [], ym(first)
    while m <= cur:
        months.append(m)
        m = next_month(m)

    facts = []

    def fact(measure, period, group, value):
        if value is not None:
            facts.append({"measure": measure, "period": period, "group": group,
                          "value": float(q2(value))})

    def habits(period, keep):
        nights = {d: h for d, h in sleep.items() if keep(d)}
        n_work = sum(c for d, c in workouts.items() if keep(d))
        bad = [d for d, h in nights.items() if h < BAD_NIGHT]
        other = [d for d, h in nights.items() if h >= BAD_NIGHT]
        tr = lambda ds: sum(1 for d in ds if workouts.get(d))
        pct = lambda ds: Decimal(100) * tr(ds) / len(ds) if ds else None
        res = dict(nights=len(nights), hours=sum(nights.values(), ZERO), workouts=n_work,
                   avg=sum(nights.values(), ZERO) / len(nights) if nights else None,
                   bad=(tr(bad), len(bad), pct(bad)), other=(tr(other), len(other), pct(other)))
        fact("hours_slept", period, "all", res["avg"])
        fact("workouts", period, "all", n_work)
        fact("trained_after_bad_night", period, "all", res["bad"][2])
        fact("trained_after_other_night", period, "all", res["other"][2])
        return res

    data = {}
    for m in months:
        mine = [x for x in lines if x["m"] == m]
        cats = []
        for c in sorted({x["category"] for x in mine} | {k[1] for k in budget if k[0] == m}):
            own = [x for x in mine if x["category"] == c]
            s, b = total(own), budget.get((m, c))
            over = None if s is None or b is None else max(s - b, ZERO)
            cats.append(dict(name=c, spent=s, budget=b, over=over, lines=len(own)))
            fact("spent", m, c, s)
            fact("budget", m, c, b)
            fact("over_budget", m, c, over)
        spent = total(mine)
        fact("spent", m, "all", spent)
        data[m] = dict(cats=cats, spent=spent, **habits(m, lambda d, m=m: ym(d) == m))

    all_cats = [(c, total([x for x in lines if x["category"] == c]))
                for c in sorted({x["category"] for x in lines})]
    for c, s in all_cats:
        fact("spent", "all", c, s)
    spent_all = total(lines)
    fact("spent", "all", "all", spent_all)
    whole = habits("all", lambda d: True)

    # Weeks, Monday to Sunday, newest first
    weeks, monday = [], today - dt.timedelta(days=today.weekday())
    while len(weeks) < WEEKS_SHOWN and monday + dt.timedelta(days=6) >= first:
        end = monday + dt.timedelta(days=6)
        hrs = [h for d, h in sleep.items() if monday <= d <= end]
        weeks.append(dict(start=monday, end=end, open=end >= today, cut=monday < first,
                          spent=total([x for x in lines if monday <= x["d"] <= end]),
                          back=total([x for x in lines if monday <= x["d"] <= end
                                      and x["sign"] < 0]),
                          nights=len(hrs), avg=sum(hrs, ZERO) / len(hrs) if hrs else None,
                          workouts=sum(c for d, c in workouts.items() if monday <= d <= end)))
        monday -= dt.timedelta(days=7)

    # What was recorded lately that moved an earlier month
    since = min(today.replace(day=1), today - dt.timedelta(days=7))
    quiet = lambda t: None
    moved = []
    for m in months[:-1]:
        # Normal purchases made before the month ended are not late changes.
        cutoff = max(since.isoformat(), next_month(m) + "-01")
        old = price(resolve([r for r in rows if r["recorded"] < cutoff], quiet)[0],
                    rates, today, quiet)
        for c in sorted({x["category"] for x in lines + old if x["m"] == m}):
            a, b = [total([x for x in g if x["m"] == m and x["category"] == c])
                    for g in (old, lines)]
            if a != b:
                moved.append(dict(month=m, cat=c, before=a, now=b))

    # Refunds this month for things bought in an earlier month
    back = []
    for x in lines:
        if x["m"] == cur and x["sign"] < 0:
            src = by_id.get(x["root"]["refers_to"])
            d = to_date(src["date"]) if src else None
            if d and ym(d) < cur:
                back.append(dict(cat=x["category"], dop=x["dop"], bought=ym(d)))

    # Total by the same day of the month
    def by_day(m):
        return total([x for x in lines if x["m"] == m and x["d"].day <= today.day])

    # Start where purchases start; leave out a first month that began late.
    begin = min([x["d"] for x in lines], default=today)
    past = [by_day(m) for m in months[:-1]
            if m > ym(begin) or (m == ym(begin) and begin.day <= EARLY_DAYS)]
    same = None
    if past and None not in past:
        same = dict(last=past[-1], avg=sum(past, ZERO) / len(past), n=len(past))

    return dict(today=today, cur=cur, first=first, months=months, data=data, all_cats=all_cats,
                spent_all=spent_all, whole=whole, weeks=weeks, moved=moved, since=since,
                back=back, same=same, goals=goals, rates=rates, warnings=warnings, facts=facts)


# ---------- the three judgements ----------
def judge(v, m):
    """Each: status good / watch / bad / early / none, main number, detail, next step."""
    now, dim = v["data"][m], month_days(m)
    day = v["today"].day if m == v["cur"] else dim
    left, early = dim - day, day < EARLY_DAYS
    res = {}

    cats = [c for c in now["cats"] if c["budget"] is not None]
    known = [c for c in cats if c["spent"] is not None]
    over = sorted([c for c in known if c["over"] > 0], key=lambda c: (-c["over"], c["name"]))
    near = [c for c in known if c["over"] == 0 and c["budget"] > 0 and left
            and c["spent"] >= WATCH_SHARE * c["budget"]]
    room = [c for c in known if c["spent"] < c["budget"]]
    if not cats:
        res["money"] = ("none", "no budget is set", "No budget is set for this month.", "")
    else:
        main = "%d of %s over budget" % (len(over), plural(len(cats), "category", "categories"))
        detail, todo, fast, gap = [], [], False, None
        if over:
            detail.append("Over budget: %s DOP." % joined(
                "%s by %s" % (esc(c["name"]), num(c["over"])) for c in over))
        if len(known) == len(cats):
            s, b = sum((c["spent"] for c in cats), ZERO), sum((c["budget"] for c in cats), ZERO)
            gap = b - s
            fast = left > 0 and s > b * (Decimal(day) / dim + PACE_MARGIN)
            detail.append("All budgets together: %s DOP spent of %s DOP, %s DOP %s." % (
                num(s), num(b), num(abs(gap)), "over" if gap < 0 else "left"))
        else:
            detail.append("Some totals are not known, see the notes on the data.")
        if over and left:
            todo.append("Only a refund can bring %s back under budget. Avoid new purchases there."
                        % joined(esc(c["name"]) for c in over))
        if near:
            todo.append("Almost used up: %s." % joined(esc(c["name"]) for c in near))
        if fast and gap >= 0:
            todo.append("The money is going faster than the days of the month.")
        if room and left:
            names = joined("%s (%s DOP)" % (esc(c["name"]), num(c["budget"] - c["spent"]))
                           for c in room)
            if gap is not None and gap < 0:
                todo.append("Still under budget: %s. But all budgets together are already over, "
                            "so this is not spare money." % names)
            else:
                todo.append("Still left: %s." % names)
        st = ("bad" if over else "none" if len(known) < len(cats)
              else "watch" if near or fast else "early" if early else "good")
        res["money"] = (st, main, " ".join(detail), " ".join(todo))

    goal = v["goals"].get("hours_of_sleep_per_night")
    if now["avg"] is None:
        res["sleep"] = ("none", "no night measured", "No night was measured this month.", "")
    else:
        main = "%s hours per night" % num(now["avg"])
        detail = "%d of %s measured." % (now["nights"], plural(day, "night"))
        todo, st = "", "none"
        if goal is None:
            detail += " No sleep goal is set."
        else:
            main += ", goal %s" % num(goal)
            st = ("early" if early or now["nights"] < MIN_NIGHTS
                  else "good" if now["avg"] >= goal else "bad")
            if now["avg"] < goal and left:
                need = (goal * (now["nights"] + left) - now["hours"]) / left
                if need > MAX_NIGHT:
                    todo = ("The goal is out of reach this month. Aim for %s hours a night now."
                            % num(goal))
                else:
                    todo = ("To still reach the goal, sleep about %s hours on each of the %s left."
                            % (num(need, ROUND_CEILING), plural(left, "night")))
        res["sleep"] = (st, main, detail, todo)

    goal, n = v["goals"].get("workouts_per_week"), now["workouts"]
    main = "%s per week" % num(Decimal(n) * 7 / day)
    detail = "%s in %s." % (plural(n, "workout"), plural(day, "day"))
    if goal is None:
        res["training"] = ("none", main, detail + " No training goal is set.", "")
    else:
        main += ", goal %s" % num(goal)
        due, want = goal * day / 7, math.ceil(goal * dim / 7)
        st = "early" if early else "good" if n >= due else "watch" if n > due - 1 else "bad"
        detail += " The goal asks for %s by now and %d in the whole month." % (num(due), want)
        todo = ""
        if left:
            todo = ("The goal for the whole month is already reached." if n >= want else
                    "%d more in the %s left." % (want - n, plural(left, "day")))
        res["training"] = (st, main, detail, todo)
    return res


def groups(res):
    """What is off track and what needs care, in words."""
    text = []
    for st, label in (("bad", "Off track"), ("watch", "Take care"), ("good", "On track"),
                      ("early", "Too early to say"), ("none", "Not judged")):
        names = [k for k in res if res[k][0] == st]
        if names:
            text.append("%s: %s." % (label, joined(names)))
    return " ".join(text)


def headline(v, res):
    judged = [k for k in res if res[k][0] in ("good", "watch", "bad")]
    bad = [k for k in judged if res[k][0] == "bad"]
    name = month_name(v["cur"])
    if v["today"].day < EARLY_DAYS:
        return ("bad" if bad else "none",
                "It is too early to judge %s%s." % (name, ", but a budget is already broken"
                                                   if bad else ""))
    if not judged:
        return "none", "%s cannot be judged: goals, budgets or data are missing." % name
    if not bad:
        return ("watch" if any(res[k][0] == "watch" for k in judged) else "good",
                "%s is going well." % name)
    if 2 * len(bad) > len(judged):
        return "bad", "%s is not going well." % name
    return "watch", "%s is going only partly well." % name


# ---------- page ----------
CSS = """
:root{--ink:#1d2430;--soft:#5b6474;--line:#dfe3ea;--bg:#f4f5f8;--card:#fff;
--good:#17693f;--goodbg:#e2f3e9;--bad:#a3241d;--badbg:#fbe6e4;--watch:#7a5200;--watchbg:#fdf0d2;--none:#4a5364;--nonebg:#e8ebf0}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
main{max-width:860px;margin:0 auto;padding:16px}
h1{font-size:1.6rem;line-height:1.2;margin:0 0 4px}
h2{font-size:1.15rem;margin:0 0 8px}
p{margin:0 0 8px}
.soft{color:var(--soft);font-size:.9rem}
section,.top{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 14px}
.top{border-left:8px solid var(--none)}
.top.good{border-left-color:var(--good)}.top.bad{border-left-color:var(--bad)}.top.watch{border-left-color:var(--watch)}
.cards{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));margin-bottom:14px}
.cards section{margin:0}
.big{font-size:1.15rem;font-weight:700;margin-bottom:4px}
.tag{display:inline-block;border-radius:99px;padding:1px 10px;font-size:.85rem;font-weight:600;background:var(--nonebg);color:var(--none)}
.tag.good{background:var(--goodbg);color:var(--good)}.tag.bad{background:var(--badbg);color:var(--bad)}.tag.watch{background:var(--watchbg);color:var(--watch)}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.92rem}
th,td{text-align:right;padding:6px 6px;border-top:1px solid var(--line);vertical-align:top;font-variant-numeric:tabular-nums}
th{color:var(--soft);font-weight:600;border-top:0}
th:first-child,td:first-child{text-align:left}
.sum td{font-weight:700}
td.bad{color:var(--bad);font-weight:600}
tr.bar td{border-top:0;padding-top:0}
.track{position:relative;height:9px;background:var(--nonebg);border-radius:4px;overflow:hidden}
.track b{position:absolute;top:0;bottom:0;width:3px;margin-left:-3px;background:var(--ink)}
.track i{position:absolute;left:0;top:0;bottom:0;background:#5f7fae}
.track i.x{background:#c9473f}
small{color:var(--soft);display:block}
details{border-top:1px solid var(--line);padding:8px 0}
summary{cursor:pointer;font-weight:600}
.status{list-style:none;padding:0;margin:8px 0}
.status li{padding:4px 0}
ul{margin:0;padding-left:20px}
.alert{border-color:var(--watch);background:var(--watchbg)}
@media(max-width:480px){main{padding:10px}section,.top{padding:12px}table{font-size:.84rem}th,td{padding:5px 3px}}
"""
TAGS = {"good": "On track", "watch": "Take care", "bad": "Off track",
        "early": "Too early to say", "none": "Not judged"}


def table(head, rows):
    out = ['<div class="scroll"><table><thead><tr>',
           "".join('<th scope="col">%s</th>' % h for h in head), "</tr></thead><tbody>"]
    return "".join(out + rows + ["</tbody></table></div>"])


def row(cells, cls=""):
    tds = "".join('<td class="%s">%s</td>' % c if isinstance(c, tuple) else "<td>%s</td>" % c
                  for c in cells)
    return '<tr%s>%s</tr>' % (' class="%s"' % cls if cls else "", tds)


def trained(t):
    k, n, p = t
    return "no data" if not n else "%s%%<small>%d of %s</small>" % (num(p), k, plural(n, "night"))


def result_cell(c):
    if c["budget"] is None:
        return "no budget set"
    if c["spent"] is None:
        return "not known"
    if c["over"] > 0:
        return ("bad", "%s over" % num(c["over"]))
    return "%s left" % num(c["budget"] - c["spent"])


def bar(c, scale):
    if not c["spent"] or c["spent"] < 0 or not scale:
        return ""
    w = lambda x: "%.1f%%" % float(100 * x / scale)
    b = c["budget"]
    if b is None or c["spent"] <= b:
        inner = '<i style="width:%s"></i>' % w(c["spent"])
    else:
        inner = '<i class="x" style="width:%s"></i><i style="width:%s"></i>' % (w(c["spent"]), w(b))
    if b:
        inner += '<b style="left:%s"></b>' % w(b)
    return '<tr class="bar" aria-hidden="true"><td colspan="4"><div class="track">%s</div></td></tr>' % inner


def render(v):
    res = judge(v, v["cur"])
    mood, title = headline(v, res)
    today, cur, now = v["today"], v["cur"], v["data"][v["cur"]]
    dim = month_days(cur)
    done = v["months"][:-1]
    o = []
    add = o.append
    left = dim - today.day
    add('<div class="top %s"><h1>%s</h1><ul class="status">' % (mood, esc(title)))
    for key in res:
        add('<li><strong>%s</strong> <span class="tag %s">%s</span> %s</li>'
            % (key.capitalize(), res[key][0], TAGS[res[key][0]], res[key][1]))
    add("</ul>")
    if today.day < EARLY_DAYS and done:
        add("<p>%s ended like this. %s</p>" % (month_name(done[-1]), groups(judge(v, done[-1]))))
    add('<p class="soft">Data up to %s %s. Day %d of %d%s.</p></div>'
        % (calendar.day_name[today.weekday()], day_name(today), today.day, dim,
           ", the month is not finished" if left else ", the last day of the month"))

    if v["warnings"]:
        add('<section class="alert"><h2>Check the data first</h2><ul>%s</ul></section>'
            % "".join("<li>%s</li>" % esc(w) for w in v["warnings"]))

    add('<div class="cards">')
    for key, name in (("money", "Money"), ("sleep", "Sleep"), ("training", "Training")):
        st, main, detail, todo = res[key]
        add("<section><h2>%s</h2>" % name)
        if detail:
            add("<p>%s</p>" % detail)
        if todo:
            add("<p><strong>Next:</strong> %s</p>" % todo)
        add("</section>")
    add("</div>")

    # This month's money
    order = sorted(now["cats"], key=lambda c: (
        c["budget"] is None, -(c["over"] or ZERO),
        -(c["spent"] / c["budget"]) if c["spent"] is not None and c["budget"] else ZERO, c["name"]))
    scale = max([x for c in now["cats"] for x in (c["spent"], c["budget"]) if x is not None],
                default=ZERO)
    rows = []
    for c in order:
        name = esc(c["name"])
        judged = [k for m in done for k in v["data"][m]["cats"]
                  if k["name"] == c["name"] and k["over"] is not None]
        notes = []
        if not c["lines"]:
            notes.append("no purchases recorded")
        if judged:
            notes.append("over in %d of %s before" % (sum(k["over"] > 0 for k in judged),
                                                      plural(len(judged), "month")))
        if notes:
            name += "<small>%s</small>" % ", ".join(notes)
        rows.append(row([name, num(c["spent"]), "–" if c["budget"] is None else num(c["budget"]),
                         result_cell(c)]))
        rows.append(bar(c, scale))
    rows.append(row(["All spending", num(now["spent"]), "", ""], "sum"))
    add("<section><h2>Money in %s, in DOP</h2>" % month_name(cur))
    add(table(["Category", "Spent", "Budget", "Result"], rows))
    add('<p class="soft">Bars: blue is spending, red is the part over the budget, the black mark is the budget.</p>')
    for b in v["back"]:
        if b["dop"] is not None:
            add("<p>%s DOP came back in %s this month for something bought in %s. Without this "
                "refund, spending would be higher.</p>"
                % (num(-b["dop"]), esc(b["cat"]), month_name(b["bought"])))
    if v["same"] and now["spent"] is not None:
        s = v["same"]
        add("<p>All spending by day %d: %s DOP this month, %s DOP last month, %s DOP on average "
            "in the %s before this one.</p>"
            % (today.day, num(now["spent"]), num(s["last"]), num(s["avg"]),
               plural(s["n"], "month")))
    add("</section>")

    # Weeks
    g_sleep, g_work = v["goals"].get("hours_of_sleep_per_night"), v["goals"].get("workouts_per_week")
    rows = []
    for w in v["weeks"]:
        note = "so far" if w["open"] else "data starts in this week" if w["cut"] else ""
        full = not w["open"] and not w["cut"]
        sl = "no data" if w["avg"] is None else "%s<small>%s</small>" % (
            num(w["avg"]), plural(w["nights"], "night"))
        wo = str(w["workouts"])
        if g_work is not None and (full or w["workouts"] >= g_work):
            wo += "<small>%s</small>" % ("goal reached" if w["workouts"] >= g_work else "below goal")
        rows.append(row(["%s – %s%s" % (day_name(w["start"], False), day_name(w["end"], False),
                                        "<small>%s</small>" % note if note else ""),
                         num(w["spent"]) + ("<small>after refunds of %s</small>" % num(-w["back"])
                                            if w["back"] else ""), sl, wo]))
    add("<section><h2>Last weeks</h2>")
    add(table(["Monday – Sunday", "Spent, DOP", "Hours slept", "Workouts"], rows))
    goals = []
    if g_sleep is not None:
        goals.append("%s hours per night" % num(g_sleep))
    if g_work is not None:
        goals.append("%s workouts per week" % num(g_work))
    if goals:
        add('<p class="soft">Goals: %s.</p>' % joined(goals))
    add("</section>")

    # Bad nights
    a = v["whole"]
    add("<section><h2>Training after a bad night</h2>")
    parts = []
    for t, label in ((a["bad"], "bad nights (less than 6 hours)"), (a["other"], "other nights")):
        parts.append("<li>%s: %s</li>" % (label.capitalize(), "no data" if not t[1] else
                     "you trained on the same day after %d of %d, which is <strong>%s%%</strong>"
                     % (t[0], t[1], num(t[2]))))
    add("<ul>%s</ul>" % "".join(parts))
    add('<p class="soft">All measured nights since %s. This shows a pattern. It does not prove '
        'that sleep is the cause.</p></section>' % day_name(v["first"]))

    # Late changes
    add("<section><h2>Earlier months that changed</h2>")
    if v["moved"]:
        rows = [row(["%s<small>%s</small>" % (month_name(x["month"]), esc(x["cat"])),
                     num(x["before"]), num(x["now"]),
                     "not known" if None in (x["before"], x["now"]) else
                     "{:+,.2f}".format(q2(x["now"] - x["before"]))]) for x in v["moved"]]
        add("<p>Purchases added, corrected or deleted since %s changed these totals.</p>" % day_name(v["since"]))
        add(table(["Month", "Before, DOP", "Now, DOP", "Change"], rows))
    else:
        add("<p>Nothing recorded since %s changed an earlier month.</p>" % day_name(v["since"]))
    add("</section>")

    # All months
    def nights(d, days):
        return "no data" if d["avg"] is None else "%s<small>%d of %s</small>" % (
            num(d["avg"]), d["nights"], plural(days, "night"))

    rows, habit = [], []
    for m in reversed(v["months"]):
        d = v["data"][m]
        gone = today.day if m == cur else month_days(m)
        empty = [esc(c["name"]) for c in d["cats"] if not c["lines"]]
        rows.append(row([month_name(m) + ("<small>so far, %d of %d days</small>" % (gone, dim)
                                          if m == cur else ""),
                         num(d["spent"]) + ("<small>nothing recorded for %s</small>" % joined(empty)
                                            if empty else ""),
                         nights(d, gone), str(d["workouts"])]))
        habit.append(row([month_name(m) + (" (so far)" if m == cur else ""),
                          trained(d["bad"]), trained(d["other"])]))
    rows.append(row(["All", num(v["spent_all"]), nights(a, (today - v["first"]).days + 1),
                     "{:,}".format(a["workouts"])], "sum"))
    habit.append(row(["All", trained(a["bad"]), trained(a["other"])], "sum"))
    add("<section><h2>All months</h2>")
    add(table(["Month", "Spent, DOP", "Hours slept", "Workouts"], rows))
    add("<details><summary>Training after bad and other nights, by month</summary>%s</details>"
        % table(["Month", "Trained after bad night", "Trained after other night"], habit))
    for m in reversed(v["months"]):
        d = v["data"][m]
        rows = [row([esc(c["name"]) + ("" if c["lines"] else "<small>no purchases recorded</small>"),
                     num(c["spent"]),
                     "no budget" if c["budget"] is None else num(c["budget"]),
                     "–" if c["budget"] is None else
                     ("bad" if c["over"] else "", num(c["over"]))]) for c in d["cats"]]
        rows.append(row(["All spending", num(d["spent"]), "", ""], "sum"))
        add("<details><summary>%s by category%s</summary>%s</details>"
            % (month_name(m), " (so far)" if m == cur else "",
               table(["Category", "Spent, DOP", "Budget", "Over budget"], rows)))
    rows = [row([esc(c), num(s)]) for c, s in v["all_cats"]]
    rows.append(row(["All spending", num(v["spent_all"])], "sum"))
    add("<details><summary>All months together by category</summary>%s</details></section>"
        % table(["Category", "Spent, DOP"], rows))

    # Rules
    rate = v["rates"].get(cur)
    notes = [
        "Money is off track when at least one category is over its budget for the whole month. "
        "“Take care” means that a category has used 90% or more of its budget, or that all "
        "budgets together are used more than 10 points faster than the days of the month.",
        "Sleep is off track when the average is below your goal.",
        "Training is off track when you are one workout or more behind your goal. “Take care” "
        "means less than one behind. Today counts as a full day, even if you still plan to train.",
        "Before day %d of the month nothing is called good. Sleep needs at least %d measured "
        "nights." % (EARLY_DAYS, MIN_NIGHTS),
        "Hours needed assume that every night left is measured. More than %s hours a night is "
        "called out of reach. Nights without a measurement are left out, not counted as zero."
        % num(MAX_NIGHT),
        "The month is not going well when more than half of what can be judged is off track, "
        "partly well when a smaller part is, and going well when nothing is.",
        "Corrected and deleted lines are applied. A refund lowers the month and category in which "
        "the money came back.",
        "Dollars are changed to pesos with the rate of the month of the line%s."
        % (" (this month %s DOP for one dollar)" % num(rate) if rate else ""),
        "A category without a budget counts in all spending, but is not judged.",
        "Totals are added first and rounded after, so a sum can differ by 0.01 from its parts.",
    ]
    add("<section><h2>How this page counts</h2><ul class=\"soft\">%s</ul></section>"
        % "".join("<li>%s</li>" % n for n in notes))

    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            "<title>Monday check: %s</title><style>%s</style></head><body><main>\n%s\n</main></body></html>\n"
            % (month_name(cur), CSS, "\n".join(o)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    v = compute(a.data)
    page = render(v)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    with open(os.path.join(a.out, "facts.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in v["facts"]) + "\n]\n")


if __name__ == "__main__":
    main()
