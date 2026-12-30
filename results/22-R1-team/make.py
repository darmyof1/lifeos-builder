#!/usr/bin/env python3
"""Spending dashboard: python3 make.py --data <data folder> --out <folder>"""
import argparse
import calendar
import csv
import html
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

ZERO = Decimal(0)
HOME = "DOP"      # currency of all totals, from the data guide
FOREIGN = "USD"   # the only other currency the rates file covers


# ---------- small helpers ----------
def rows(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def number(text):
    try:
        d = Decimal(text)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def day(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def r2(x):
    x = x.quantize(Decimal("0.01"), ROUND_HALF_UP)
    return x if x else Decimal("0.00")     # no "-0.00"


def money(x):
    return f"{r2(x):,.2f}"


def esc(x):
    return html.escape(str(x), quote=True)


def month_name(m, short=False):
    y, n = m.split("-")
    return f"{(calendar.month_abbr if short else calendar.month_name)[int(n)]} {y}"


def day_name(d):
    return f"{d.day} {calendar.month_name[d.month]} {d.year}"


def month_range(first, last):
    y, n = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{n:02d}" <= last:
        out.append(f"{y:04d}-{n:02d}")
        y, n = (y + 1, 1) if n == 12 else (y, n + 1)
    return out


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


# ---------- reading and working out ----------
def final_lines(raw, notes):
    """One final version of each purchase or refund: the last thing recorded about it wins."""
    by_id, lines = {}, []
    for i, r in enumerate(raw):
        r["_i"] = i
        old = by_id.get(r["id"])
        if old is not None:
            if all(old[k] == r[k] for k in r if k != "_i"):
                notes.append(f"Line {r['id']} is in the file twice, exactly the same. It counts once.")
                continue
            notes.append(f"Two different lines use the id {r['id']}. Both count. Please check them.")
        else:
            by_id[r["id"]] = r
        lines.append(r)

    def root(r):
        seen = {r["id"]}
        while r["type"] in ("correction", "deleted"):
            nxt = by_id.get(r["refers_to"])
            if nxt is None:
                return r            # the start is missing: the oldest line found stands for it
            if nxt["id"] in seen:   # a circle: one shared key, so that it cannot count twice
                return min((by_id[i] for i in seen), key=lambda x: x["_i"])
            seen.add(nxt["id"])
            r = nxt
        return r

    versions, kind = defaultdict(list), {}
    for r in lines:
        base = root(r)
        if base is r and r["type"] == "deleted":
            notes.append(f"Line {r['id']} deletes a line that cannot be found. It has no effect.")
        elif base is r and r["type"] == "correction":
            notes.append(f"Line {r['id']} corrects a line that cannot be found. It counts as a purchase.")
        versions[base["_i"]].append(r)
        kind[base["_i"]] = base["type"] if base["type"] not in ("correction", "deleted") else "purchase"

    out = []
    for key in sorted(versions):
        chain = sorted(versions[key], key=lambda r: (r["recorded"], r["_i"]))
        for prev, cur in zip(chain, chain[1:]):
            if cur["refers_to"] != prev["id"]:
                notes.append(f"Line {cur['id']} does not refer to the newest version of its purchase. "
                             "The last recorded line is used.")
        if chain[-1]["type"] != "deleted":
            out.append(dict(chain[-1], kind=kind[key]))
    return out


class Book:
    """All amounts, unrounded. Parts of a total that cannot be worked out mark it incomplete."""

    def __init__(self, folder):
        self.notes = notes = []
        self.today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
        self.now = self.today.isoformat()[:7]

        self.rates = {}
        for r in rows(folder / "rates.csv"):
            v = number(r["usd_to_dop"])
            if v is None or v <= 0:
                notes.append(f"The dollar rate for {r['month']} cannot be read.")
            else:
                self.rates[r["month"]] = v

        self.budget, future = {}, 0
        for r in rows(folder / "budget.csv"):
            v, key = number(r["amount_dop"]), (r["month"], r["category"])
            if day(r["month"] + "-01") is None or v is None or v < 0:
                notes.append(f"A budget line for {r['category']} in {r['month']} cannot be read. It is left out.")
            elif r["month"] > self.now:
                future += 1
            else:
                if key in self.budget:
                    notes.append(f"There are two budgets for {r['category']} in {r['month']}. The last one is used.")
                self.budget[key] = v
        if future:
            notes.append(f"{plural(future, 'budget line')} for later months not shown yet.")

        raw = rows(folder / "purchases.csv")
        self.counts = defaultdict(int)
        for r in raw:
            self.counts[r["type"]] += 1
        self.items, self.gaps, same = [], set(), defaultdict(list)
        for r in final_lines(raw, notes):
            d, amount, cur, cat = day(r["date"]), number(r["amount"]), r["currency"], r["category"]
            cat = cat or "(no category)"
            if d and d > self.today:
                notes.append(f"Line {r['id']} ({cat}, {r['amount']} {cur}) is dated {r['date']}, "
                             "after today. It is not counted yet.")
                continue
            m = d.isoformat()[:7] if d else None
            why = None
            if r["kind"] not in ("purchase", "refund"):
                why = f"its type \"{r['kind']}\" is not known"
            elif d is None:
                why = "its date cannot be read"
            elif amount is None:
                why = "its amount cannot be read"
            elif amount < 0:
                why = "its amount is below zero, so its meaning is not clear"
            elif cur not in (HOME, FOREIGN):
                why = f"the currency \"{cur}\" is not known"
            elif cur == FOREIGN and m not in self.rates:
                why = f"there is no dollar rate for {month_name(m)}"
            if why:
                notes.append(f"Line {r['id']} ({cat}, {r['date']}, {r['amount']} {cur}) could not be counted: "
                             f"{why}. Totals marked * are incomplete.")
                self.gaps.add((m, cat))
                continue
            value = amount * (self.rates[m] if cur == FOREIGN else 1)
            self.items.append((d, m, cat, -value if r["kind"] == "refund" else value))
            if r["kind"] == "purchase":
                same[(r["date"], r["item"], cat, amount, cur)].append(r["id"])
        for key in sorted(same):
            if len(same[key]) > 1:
                notes.append(f"Lines {', '.join(same[key])} have the same day, item and amount. "
                             "All of them count. Please check that none was entered twice.")

        used = [m for _, m, _, _ in self.items] + [m for m, _ in self.gaps if m]
        self.months = month_range(min(used + [m for m, _ in self.budget] + [self.now]), self.now)
        self.sums = defaultdict(Decimal)
        for _, m, c, v in self.items:
            for key in ((m, c), (m, "all"), ("all", c), ("all", "all")):
                self.sums[key] += v
        names = {c for _, _, c, _ in self.items} | {c for _, c in self.gaps} | {c for _, c in self.budget}
        self.cats = sorted(names, key=lambda c: (-self.sums[("all", c)], c))
        active = {(m, c) for _, m, c, _ in self.items} | self.gaps
        self.empty = {(m, c) for m in self.months[:-1] for c in self.cats
                      if (m, c) not in active and not any(g[0] is None and g[1] == c for g in self.gaps)}

    def spent(self, m, c):
        return self.sums.get((m, c), ZERO)

    def complete(self, m, c):
        return not any((m == "all" or gm is None or gm == m) and (c == "all" or gc == c) for gm, gc in self.gaps)

    def until(self, m, last_day):
        return sum((v for d, im, _, v in self.items if im == m and d.day <= last_day), ZERO)


# ---------- the page ----------
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f4f5f7;color:#1c2430;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1000px;margin:0 auto;padding:20px 16px 48px}
h1{font-size:1.6rem;margin:0 0 4px}h2{font-size:1.25rem;margin:36px 0 8px}h3{font-size:1.05rem;margin:0 0 8px}
p{margin:6px 0}.soft{color:#586374}
.lead{font-size:1.1rem;margin:14px 0}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr))}
.wide{grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));align-items:start}
.card{background:#fff;border:1px solid #dde1e7;border-radius:10px;padding:14px 16px;min-width:0}
.big{font-size:1.65rem;font-weight:700;font-variant-numeric:tabular-nums}
.line{padding:9px 0;border-top:1px solid #e8ebef}
.row{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px}
.row b,.num{font-variant-numeric:tabular-nums}
.name{font-weight:600;overflow-wrap:anywhere}
.over{color:#a8261c;font-weight:600}.under{color:#1d6b45}
.bar{position:relative;height:9px;background:#e8ebef;border-radius:5px;overflow:hidden;margin:5px 0}
.bar i{display:block;height:100%;background:#3565a8;border-radius:5px}
.bar u{position:absolute;top:0;width:3px;height:100%;background:#1c2430}
.bar i.red{background:#c4453a}.bar i.open{background:#9db7da}
.scroll{overflow-x:auto;background:#fff;border:1px solid #dde1e7;border-radius:10px}
table{border-collapse:collapse;width:100%}
th,td{padding:9px 12px;text-align:right;white-space:nowrap;border-top:1px solid #e8ebef;font-variant-numeric:tabular-nums}
thead th{border-top:0}
th:first-child{text-align:left;position:sticky;left:0;background:#fff;border-right:1px solid #dde1e7}
tfoot th,tfoot td{font-weight:700;border-top:2px solid #b9c0ca}
tfoot tr+tr th,tfoot tr+tr td{font-weight:400;border-top:1px solid #e8ebef}
summary{cursor:pointer;font-weight:600;padding:12px 0}
li{margin:4px 0}ul{padding-left:20px}
"""


def build(b):
    facts, seen = [], set()

    def fact(measure, period, group, value):
        if (measure, period, group) not in seen:
            seen.add((measure, period, group))
            facts.append({"measure": measure, "period": period, "group": group, "value": float(r2(value))})

    def spent(m, c):
        """Text of a spent total; also adds it to the facts."""
        v, ok = b.spent(m, c), b.complete(m, c)
        fact("spent" if ok else "spent_incomplete", m, c, v)
        return money(v) + ("" if ok else " *")

    now, last = b.now, (b.months[-2] if len(b.months) > 1 else None)
    full = b.months[:-1]

    def over(m, c):
        """Amount over budget, or None when there is no budget or the total is incomplete."""
        if (m, c) not in b.budget or not b.complete(m, c):
            return None
        return max(ZERO, b.spent(m, c) - b.budget[(m, c)])

    def overs(m):
        got = [(over(m, c), c) for c in b.cats if over(m, c) is not None and r2(over(m, c)) > 0]
        return sorted(got, key=lambda t: (-t[0], t[1]))

    def story(m, already):
        text, found = "", overs(m)
        if found:
            names = "; ".join(f"{esc(c)} by {money(v)}" for v, c in found)
            text = f"{'Already over' if already else 'Over'} budget: {names}."
        elif any(k[0] == m for k in b.budget):
            text = "No category with a known total is over its budget" + (" so far." if already else ".")
        else:
            text = "No budget was set."
        return text

    out = []
    add = out.append
    add(f"<h1>Spending by month and category</h1><p class=soft>All amounts in Dominican pesos (DOP). "
        f"Data up to {day_name(b.today)}.</p>")
    if b.gaps:
        add("<p class=over>Totals marked * are incomplete: some lines could not be counted. "
            "The reasons are at the end of the page.</p>")
    elif b.cats and b.spent("all", b.cats[0]) > 0:
        text = f"Most money went to {esc(b.cats[0])}: {spent('all', b.cats[0])} of {spent('all', 'all')} DOP"
        if len(b.cats) > 1:
            text += f", then {esc(b.cats[1])}: {spent('all', b.cats[1])}"
        peak = max(b.months, key=lambda m: b.spent(m, "all"))
        add(f"<p class=lead><b>{text}. The highest month was {month_name(peak)}: {spent(peak, 'all')}.</b></p>")
    add(f"<p class=lead><b>{month_name(now)} so far.</b> {story(now, True)}</p>")
    if last:
        add(f"<p class=lead><b>{month_name(last)}, the last full month.</b> {story(last, False)}</p>")

    # headline figures
    add("<div class=grid>")
    extra = "This month is not finished."
    if last and b.complete(last, "all") and b.complete(now, "all"):
        same = b.until(last, b.today.day)
        fact("spent_to_same_day", last, "all", same)
        end = min(b.today.day, calendar.monthrange(*map(int, last.split("-")))[1])
        gap = r2(b.spent(now, "all")) - r2(same)   # as the reader would subtract
        word = "the same as" if r2(gap) == 0 else f"{money(abs(gap))} {'more' if gap > 0 else 'less'} than"
        extra += f" It is {word} on the same days of {month_name(last)} (1 to {end}): {money(same)}."
    add(f"<div class=card><div>{month_name(now)}, up to day {b.today.day}</div>"
        f"<div class=big>{spent(now, 'all')}</div><div class=soft>{extra}</div></div>")
    if last:
        add(f"<div class=card><div>{month_name(last)}, full month</div>"
            f"<div class=big>{spent(last, 'all')}</div>")
        if b.complete(last, "all"):
            avg = sum((b.spent(m, "all") for m in full), ZERO) / len(full)
            if all(b.complete(m, "all") for m in full):
                fact("average_full_month", "all", "all", avg)
                add(f"<div class=soft>Average of the {plural(len(full), 'full month')}: {money(avg)}.</div>")
        add("</div>")
    add(f"<div class=card><div>Total, {month_name(b.months[0], True)} to {day_name(b.today)}</div>"
        f"<div class=big>{spent('all', 'all')}</div>"
        "<div class=soft>Includes the month that is not finished.</div></div></div>")

    # month by category
    add("<h2>Every month and category</h2><p class=soft>Newest month first. Darker blue means more money. "
        "On a phone, swipe the table sideways.</p>")
    top = max([b.spent(m, c) for m in b.months for c in b.cats] + [ZERO])
    add("<div class=scroll tabindex=0><table><thead><tr><th scope=col>Month</th><th scope=col>Total</th>"
        + "".join(f"<th scope=col>{esc(c)}</th>" for c in b.cats) + "</tr></thead><tbody>")
    for m in reversed(b.months):
        add(f"<tr><th scope=row>{month_name(m, True)}{' (so far)' if m == now else ''}</th>"
            f"<td><b>{spent(m, 'all')}</b></td>")
        for c in b.cats:
            v = b.spent(m, c)
            shade = float(v / top) * 0.42 if top and v > 0 else 0
            add(f"<td style=\"background:rgba(53,101,168,{shade:.3f})\">{spent(m, c)}"
                + ("<br><small>no lines</small>" if (m, c) in b.empty else "") + "</td>")
        add("</tr>")
    add(f"</tbody><tfoot><tr><th scope=row>Total</th><td>{spent('all', 'all')}</td>"
        + "".join(f"<td>{spent('all', c)}</td>" for c in b.cats) + "</tr>")
    if full:
        add("<tr><th scope=row>Average full month</th>")
        for c in ["all"] + b.cats:
            if all(b.complete(m, c) for m in full):
                avg = sum((b.spent(m, c) for m in full), ZERO) / len(full)
                fact("average_full_month", "all", c, avg)
                add(f"<td>{money(avg)}</td>")
            else:
                add("<td>not known</td>")
        add("</tr>")
    add("</tfoot></table></div>")
    for m in full:
        none = [esc(c) for c in b.cats if (m, c) in b.empty]
        if none:
            add(f"<p><b>Please check {month_name(m)}:</b> no purchase or refund counts there for {', '.join(none)}. "
                "It is shown as 0.00 and the average includes it. If purchases are missing, both are too low.</p>")

    # total per month
    add("<h2>Total for each month</h2><div class=card>")
    high = max([b.spent(m, "all") for m in b.months] + [ZERO])
    for m in b.months:
        v = b.spent(m, "all")
        w = float(v / high) * 100 if high and v > 0 else 0
        tag = f" (up to day {b.today.day}, not finished)" if m == now else ""
        add(f"<div class=row><span>{month_name(m)}{tag}</span><b>{spent(m, 'all')}</b></div>"
            f"<div class=bar><i{' class=open' if m == now else ''} style=\"width:{w:.1f}%\"></i></div>")
    add("</div>")

    # budgets
    def budget_card(m):
        add(f"<div class=card><h3>{month_name(m)}{' so far' if m == now else ''}</h3>")
        for c in sorted(b.cats, key=lambda c: (-(over(m, c) or ZERO), -b.spent(m, c), c)):
            v = b.spent(m, c)
            if (m, c) not in b.budget:
                add(f"<div class=line><div class=row><span class=name>{esc(c)}</span>"
                    f"<span class=soft>no budget set</span></div>"
                    f"<div class=soft>Spent {spent(m, c)}</div></div>")
                continue
            limit, o = b.budget[(m, c)], over(m, c)
            fact("budget", m, c, limit)
            if o is None:
                state = "<span class=soft>result not known *</span>"
            else:
                fact("over_budget", m, c, o)
                if r2(o) > 0:
                    state = f"<span class=over>over by {money(o)}</span>"
                elif (m, c) in b.empty:
                    state = "<span class=soft>no lines in this month</span>"
                elif r2(limit - v) == 0:
                    state = "<span class=under>exactly on budget</span>"
                else:
                    state = f"<span class=under>{money(limit - v)} {'left so far' if m == now else 'under'}</span>"
            w = min(100.0, float(v / limit) * 100) if limit and v > 0 else (100.0 if v > 0 else 0.0)
            red = " class=red" if o and r2(o) > 0 else ""
            mark = f"<u style=\"left:{min(99.0, float(limit / v) * 100):.1f}%\"></u>" if red else ""
            add(f"<div class=line><div class=row><span class=name>{esc(c)}</span>{state}</div>"
                f"<div class=bar><i{red} style=\"width:{w:.1f}%\"></i>{mark}</div>"
                f"<div class=soft>Spent {spent(m, c)} of {money(limit)}</div></div>")
        add("</div>")

    if b.budget:
        add("<h2>Spending against budget</h2><p class=soft>A red bar is all the money spent; "
            "the dark mark on it is the budget. A blue bar is the part of the budget that is used.</p>")
        known = [(m, c) for m, c in b.budget if m != now and over(m, c) is not None]
        if known:
            hit = [k for k in known if r2(over(*k)) > 0]
            add(f"<p>In the full months, spending went over {len(hit)} of "
                f"{plural(len(known), 'budget')}.</p>")
            parts = []
            for c in b.cats:
                n = sum(1 for k in known if k[1] == c)
                if n:
                    parts.append(f"{esc(c)} {sum(1 for k in hit if k[1] == c)} of {n}")
            add(f"<p class=soft>Months over budget, by category: {'; '.join(parts)}.</p>")
        bare = [c for c in b.cats if not any(k[1] == c for k in b.budget)]
        if bare:
            add("<p>Never had a budget: "
                + "; ".join(f"{esc(c)} ({spent('all', c)} spent in total)" for c in bare) + ".</p>")
        add("<div class='grid wide'>")
        with_budget = [m for m in reversed(b.months) if any(k[0] == m for k in b.budget)]
        recent = [m for m in with_budget if m in (now, last)]
        for m in recent:
            budget_card(m)
        add("</div>")
        older = [m for m in with_budget if m not in recent]
        if older:
            add("<details><summary>Show the budgets of earlier months</summary><div class='grid wide'>")
            for m in older:
                budget_card(m)
            add("</div></details>")

    # assumptions and notes
    add("<h2>How the numbers are made</h2><ul>"
        "<li>Dollars are changed to pesos with the rate of the month of the purchase or refund.</li>"
        "<li>A corrected line counts once, in its newest version, in the month it was bought. "
        "So an old month can still change.</li>"
        "<li>A refund lowers the month and category in which the money came back, "
        "not the month of the purchase.</li>"
        "<li>The budget is for the whole month, also in the month that is not finished.</li>"
        "<li>The averages leave out the month that is not finished and count every other month shown "
        "as a full month.</li>"
        "<li>Totals are added first and rounded last, so a sum of rounded numbers can differ by a few cents.</li></ul>")
    n = b.counts
    add(f"<h2>Check of the data</h2><p>The file has {plural(n['purchase'], 'purchase')}, "
        f"{plural(n['correction'], 'correction')}, {plural(n['deleted'], 'deleted line')} and "
        f"{plural(n['refund'], 'refund')}.")
    if b.items:
        newest = max(i[0] for i in b.items)
        add(f" The newest purchase or refund counted is from {day_name(newest)}.")
    add("</p>")
    if b.notes:
        add("<ul>" + "".join(f"<li>{esc(t)}</li>" for t in b.notes) + "</ul>")
    else:
        add("<p>Nothing unusual was found.</p>")

    page = ("<!DOCTYPE html>\n<html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Spending by month and category</title><style>{CSS}</style></head><body><main>\n"
            + "\n".join(out) + "\n</main></body></html>\n")
    return page, facts


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    page, facts = build(Book(a.data))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page, encoding="utf-8")
    (a.out / "facts.json").write_text(
        "[\n" + ",\n".join(json.dumps(f, ensure_ascii=False) for f in facts) + "\n]\n", encoding="utf-8")


if __name__ == "__main__":
    main()
