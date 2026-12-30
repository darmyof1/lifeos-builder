#!/usr/bin/env python3
"""Budget report. Usage: python3 make.py --data <data folder> --out <folder>"""
import argparse
import calendar
import csv
import html
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

CENT = Decimal("0.01")
MONTHS = ("January February March April May June July August September "
          "October November December").split()


def cents(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def money(x):
    return f"{cents(x):,.2f}"


def month_name(m):
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}"


def day_name(d):
    return f"{int(d[8:10])} {month_name(d)}"


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k}
                for row in csv.DictReader(f)]


def final_lines(rows):
    """Apply corrections and deletions. Returns [(sign, line)] that count.

    Each correction or deletion belongs to the purchase or refund at the start
    of its chain. The latest one (by recorded day, then file order) decides.
    """
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows):
        raise SystemExit("purchases.csv: an id is used twice")

    def root(r):
        seen = set()
        while r["type"] in ("correction", "deleted"):
            if r["id"] in seen or r["refers_to"] not in by_id:
                raise SystemExit(f"purchases.csv: {r['id']} refers to no valid line")
            seen.add(r["id"])
            r = by_id[r["refers_to"]]
        return r

    latest = {}
    for r in sorted(rows, key=lambda r: r["recorded"]):  # stable sort
        if r["type"] not in ("purchase", "refund", "correction", "deleted"):
            raise SystemExit(f"purchases.csv: unknown type in {r['id']}")
        start = root(r)["id"]
        if r["type"] in ("correction", "deleted") or start not in latest:
            latest[start] = r
    return [(-1 if by_id[s]["type"] == "refund" else 1, r)
            for s, r in latest.items() if r["type"] != "deleted"]


def load(folder):
    today = (folder / "today.txt").read_text(encoding="utf-8-sig").strip()
    now = today[:7]
    rates = {r["month"]: Decimal(r["usd_to_dop"])
             for r in read_csv(folder / "rates.csv") if r["usd_to_dop"]}
    budget = {}
    for r in read_csv(folder / "budget.csv"):
        key = (r["month"], r["category"])
        if key in budget:
            raise SystemExit(f"budget.csv: two budgets for {key[0]} {key[1]}")
        if r["month"] <= now and r["amount_dop"]:
            budget[key] = Decimal(r["amount_dop"])

    spent, unknown, future = defaultdict(Decimal), set(), 0
    for sign, r in final_lines(read_csv(folder / "purchases.csv")):
        if r["date"] > today:
            future += 1
            continue
        key = (r["date"][:7], r["category"])
        if r["currency"] == "DOP":
            rate = Decimal(1)
        elif r["currency"] == "USD":
            rate = rates.get(key[0])
        else:
            rate = None
        if rate is None or not r["amount"]:
            unknown.add(key)  # better no number than a wrong one
        else:
            spent[key] += sign * Decimal(r["amount"]) * rate
    return today, budget, spent, unknown, future


CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1c2126;--soft:#5b6670;--line:#dde2e6;--over:#b3261e;--bar:#7d93a6}
@media(prefers-color-scheme:dark){:root{--bg:#15191d;--fg:#e8ecef;--soft:#a3aeb8;--line:#343c44;--over:#ff8a80;--bar:#6d8496}}
*{box-sizing:border-box}
body{margin:0 auto;max-width:46rem;padding:1.5rem 1rem 3rem;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
h1{font-size:1.6rem;line-height:1.25;margin:.2rem 0 .6rem}h2{font-size:1.2rem;margin:2.2rem 0 .3rem}h3{font-size:1rem;margin:1.5rem 0 .2rem}
p{margin:.4rem 0}.soft{color:var(--soft)}.over{color:var(--over);font-weight:650}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:.45rem .3rem;border-bottom:1px solid var(--line);vertical-align:top}
th:first-child,td:first-child{text-align:left}th{font-size:.85rem;color:var(--soft);font-weight:500}
.bar{position:relative;height:.5rem;margin-top:.3rem;min-width:3rem}
.bar i{position:absolute;left:0;top:0;height:100%;background:var(--bar)}.bar i.x{background:var(--over)}
li{margin:.3rem 0}
@media(max-width:480px){table{font-size:.86rem}th,td{padding:.4rem .15rem}}
"""


def build(folder):
    today, budget, spent, unknown, future = load(folder)
    now = today[:7]
    esc = html.escape
    facts = {}

    def fact(measure, period, group, value):
        facts[(measure, period, group)] = float(cents(value))
        return money(value)

    def over(key):
        return max(cents(spent.get(key, Decimal(0))) - budget[key], Decimal(0))

    known = [k for k in budget if k not in unknown]
    months = sorted({m for m, _ in list(budget) + list(spent) + list(unknown)} | {now})
    done = [m for m in months if m < now]

    def month_table(m, bars=False):
        keys = sorted((k for k in known if k[0] == m),
                      key=lambda k: (budget[k] - spent.get(k, Decimal(0)), k[1]))
        out = []
        if keys:
            top = max([budget[k] for k in keys] + [spent.get(k, Decimal(0)) for k in keys]) or 1
            out.append("<table><thead><tr><th>Category</th><th>Spent</th><th>Budget</th>"
                       "<th>Result</th></tr></thead><tbody>")
            for k in keys:
                s, b, o = spent.get(k, Decimal(0)), budget[k], over(k)
                fact("over_budget", m, k[1], o)
                left = b - cents(s)
                if o:
                    result = f'<span class="over">{money(o)} over</span>'
                else:
                    result = f"{money(left)} left" if left else "on budget"
                bar = ""
                if bars:
                    full = max(s, Decimal(0)) / top * 100
                    part = min(full, b / top * 100)
                    bar = (f'<div class="bar" aria-hidden="true">'
                           f'<i{" class=x" if o else ""} style="width:{full:.1f}%"></i>'
                           f'<i style="width:{part:.1f}%"></i></div>')
                out.append(f"<tr><td>{esc(k[1])}{bar}</td><td>{fact('spent', m, k[1], s)}</td>"
                           f"<td>{fact('budget', m, k[1], b)}</td><td>{result}</td></tr>")
            out.append("</tbody></table>")
        else:
            out.append("<p>No budget to compare with in this month.</p>")
        empty = [esc(k[1]) for k in keys if k not in spent]
        if empty:
            out.append(f"<p>Nothing was recorded for {', '.join(empty)} in this month. "
                       "If you did spend there, the real number is higher.</p>")
        free = sorted(k for k in spent if k[0] == m and k not in budget and k not in unknown)
        if free:
            out.append('<p class="soft">No budget set, so not judged: ' + "; ".join(
                f"{esc(k[1])}, {fact('spent', m, k[1], spent[k])} spent" for k in free) + ".</p>")
        for k in sorted(k for k in unknown if k[0] == m):
            extra = f" (budget {fact('budget', m, k[1], budget[k])})" if k in budget else ""
            out.append(f"<p><strong>{esc(k[1])}{extra}: cannot be worked out.</strong> "
                       "An exchange rate or an amount is missing.</p>")
        return "\n".join(out)

    cur = [k for k in known if k[0] == now]
    cur_over = sorted((k for k in cur if over(k)), key=lambda k: (-over(k), k[1]))
    body = [f'<p class="soft">{month_name(now)} so far, up to {day_name(today)}. '
            'All amounts are in Dominican pesos (DOP).</p>']
    if cur_over:
        total = sum(over(k) for k in cur_over)
        names = [esc(k[1]) for k in cur_over]
        text = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        amount = money(total)
        body.append(f'<h1>You are over budget this month on {text}, by '
                    f'<span class="over">{amount}</span>{" in total" if len(names) > 1 else ""}.</h1>')
    elif cur:
        body.append("<h1>You are not over any budget this month so far.</h1>")
    else:
        body.append("<h1>There is no budget to compare with this month.</h1>")
    if any(k[0] == now for k in unknown):
        body.append("<p><strong>Some of this month cannot be worked out. See below.</strong></p>")
    if cur:
        s = sum(cents(spent.get(k, Decimal(0))) for k in cur)
        b = sum(budget[k] for k in cur)
        gap = f"{money(s - b)} over" if s > b else f"{money(b - s)} left"
        left = calendar.monthrange(int(now[:4]), int(now[5:7]))[1] - int(today[8:10])
        days = f"{left} more day{'' if left == 1 else 's'} to go" if left else "no more days to go"
        body.append(f"<p>All budgets of this month taken together: {money(s)} spent of {money(b)}, "
                    f"{gap}, with {days}.</p>")
    body.append(f"<h2>This month: {month_name(now)}</h2>")
    body.append(month_table(now, bars=True))
    if cur:
        body.append('<p class="soft">Bars show spending. The red part is above the budget.</p>')

    past = [k for k in known if k[0] < now]
    if past:
        rows = []
        for c in {k[1] for k in past}:
            ks = [k for k in past if k[1] == c]
            hits = [k for k in ks if over(k)]
            rows.append((sum((over(k) for k in hits), Decimal(0)), len(hits), len(ks), c))
        rows.sort(key=lambda r: (-r[0], r[3]))
        grand = sum(r[0] for r in rows)
        body.append(f"<h2>Finished months: {month_name(done[0])} to {month_name(done[-1])}</h2>"
                    if len(done) > 1 else f"<h2>Finished month: {month_name(done[0])}</h2>")
        if grand:
            body.append(f"<p>Added up, you went over by <strong>{money(grand)}</strong>. Most of all on "
                        f"{esc(rows[0][3])}: {money(rows[0][0])}.</p>")
        else:
            body.append("<p>You did not go over any budget.</p>")
        body.append("<table><thead><tr><th>Category</th><th>Months over</th><th>Over by, added up</th>"
                    "</tr></thead><tbody>")
        for t, h, n, c in rows:
            body.append(f"<tr><td>{esc(c)}</td><td>{h} of {n}</td>"
                        f"<td{' class=over' if t else ''}>{money(t)}</td></tr>")
        body.append("</tbody></table>")
        if any(k in budget and k[0] < now for k in unknown):
            body.append("<p><strong>Some finished months cannot be worked out and are not in this "
                        "table. See below.</strong></p>")
    if done:
        body.append("<h2>Each finished month</h2>")
        for m in reversed(done):
            body.append(f"<h3>{month_name(m)}</h3>")
            body.append(month_table(m))

    notes = [
        f"{month_name(now)} is not finished. It is compared with the budget of the full month.",
        "Totals of “over” add only the categories that went over. Money left in one category "
        "does not cancel another, and money left does not move to the next month.",
        "Corrected lines replace the old ones and deleted lines do not count.",
        "A refund lowers spending in the month the money came back, not the month of the purchase. "
        "So a month can look higher, and a later one lower, than what you really kept.",
        "Dollar amounts are changed to pesos with the rate of their month.",
    ]
    if future:
        notes.append(f"Lines dated after {day_name(today)} are left out: {future}.")
    body.append("<h2>How this was counted</h2><ul>" + "".join(f"<li>{n}</li>" for n in notes) + "</ul>")
    page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Over budget: {month_name(now)}</title><style>{CSS}</style></head><body>\n"
            + "\n".join(body) + "\n</body></html>\n")
    out = [{"measure": a, "period": p, "group": g, "value": v}
           for (a, p, g), v in sorted(facts.items())]
    return page, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    page, facts = build(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page, encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False) + "\n",
                                      encoding="utf-8")


if __name__ == "__main__":
    main()
