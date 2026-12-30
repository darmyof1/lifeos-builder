#!/usr/bin/env python3
"""Budget report: python3 make.py --data <data folder> --out <folder>"""
import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from pathlib import Path

HOME_CURRENCY = "DOP"
FOREIGN_CURRENCY = "USD"
MONTHS = ("January February March April May June July August September "
          "October November December").split()
ZERO = Decimal(0)


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k}
                for r in csv.DictReader(f)]


def cents(x):
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


def money(x):
    return f"{cents(x):,.2f}"


def month_name(m):
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}"


def day_name(d):
    return f"{int(d[8:10])} {month_name(d[:7])}"


def label(category):
    return escape(category[:1].upper() + category[1:]) if category else "(No category)"


def join(parts):
    parts = list(parts)
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def valid_lines(purchases):
    """Return (line, sign) for each line that counts.

    Corrections and deletions form a chain back to a first line. Only the
    newest line of a chain matters. A corrected refund is still a refund.
    """
    by_id = {r["id"]: r for r in purchases}
    chains = {}
    for pos, r in enumerate(purchases):
        root, depth, seen = r, 0, {r["id"]}
        while root["type"] in ("correction", "deleted"):
            older = by_id.get(root["refers_to"])
            if older is None or older["id"] in seen:
                break
            seen.add(older["id"])
            root, depth = older, depth + 1
        chains.setdefault(root["id"], (root, []))[1].append(
            ((r["recorded"], depth, pos), r))
    result = []
    for root, versions in chains.values():
        last = max(versions, key=lambda v: v[0])[1]
        if last["type"] != "deleted":
            result.append((last, -1 if root["type"] == "refund" else 1))
    return result


def load(folder):
    today = (folder / "today.txt").read_text(encoding="utf-8-sig").strip()
    rates = {r["month"]: Decimal(r["usd_to_dop"]) for r in rows(folder / "rates.csv")
             if r["usd_to_dop"]}
    budget = {(r["month"], r["category"]): Decimal(r["amount_dop"])
              for r in rows(folder / "budget.csv")
              if r["amount_dop"] and r["month"] <= today[:7]}
    spent = defaultdict(lambda: ZERO)
    items = defaultdict(lambda: ZERO)
    unknown, notes = set(), []
    for line, sign in valid_lines(rows(folder / "purchases.csv")):
        if line["date"] > today:
            notes.append(f"Line {line['id']} has a date after today, so it is not counted.")
            continue
        month = line["date"][:7]
        key = (month, line["category"])
        spent[key] += ZERO
        try:
            amount = Decimal(line["amount"])
        except InvalidOperation:
            amount = None
        if line["currency"] == HOME_CURRENCY:
            rate = Decimal(1)
        elif line["currency"] == FOREIGN_CURRENCY:
            rate = rates.get(month)
        else:
            rate = None
        if amount is None or rate is None:
            why = "amount" if amount is None else "exchange rate"
            notes.append(f"Line {line['id']} has no usable {why}. The totals it belongs to "
                         "are shown as “not known”.")
            unknown.add(key)
            continue
        value = sign * (abs(amount) if sign < 0 else amount) * rate
        spent[key] += value
        items[key + (line["item"],)] += value
    for key in budget:
        spent[key] += ZERO
    return today, budget, dict(spent), items, unknown, notes


def build(folder):
    today, budget, spent, items, unknown, notes = load(folder)
    now = today[:7]
    months = sorted({m for m, _ in spent})
    past = [m for m in months if m < now]
    facts = {}

    def fact(measure, period, group, value):
        facts[(measure, period, group)] = float(cents(value))

    def over(key):
        """Amount above budget; None when there is no budget or no sure total."""
        if key not in budget or key in unknown:
            return None
        return max(ZERO, cents(spent[key]) - budget[key])

    def overs(month):
        found = [(c, over((m, c))) for m, c in spent if m == month]
        return sorted(((c, v) for c, v in found if v), key=lambda x: (-x[1], x[0]))

    def budgets_checked(selected):
        return sum(1 for m, c in budget if m in selected and (m, c) not in unknown)

    def gaps(selected):
        missing = sorted(k for k in budget if k[0] in selected and k in unknown)
        return ("" if not missing else "<p><strong>Not checked</strong>, because an amount or "
                "exchange rate is missing: "
                + join(f"{label(c)} ({month_name(m)})" for m, c in missing) + ".</p>")

    def cell(text, name, cls=""):
        return f'<td data-l="{name}" class="{cls}">{text}</td>'

    def month_table(month):
        cats = [c for m, c in spent if m == month]
        cats.sort(key=lambda c: (-(over((month, c)) or ZERO), (month, c) not in budget, c))
        body = []
        for c in cats:
            key, o = (month, c), over((month, c))
            known, has_budget = key not in unknown, key in budget
            group = c or "no category"
            if known:
                fact("spent", month, group, spent[key])
            if has_budget:
                fact("budget", month, group, budget[key])
            if o is not None:
                fact("over_budget", month, group, o)
            if not has_budget:
                result, cls = "No budget set", "muted"
            elif not known:
                result, cls = "Not known", "muted"
            elif o:
                result, cls = f"{money(o)} over", "bad"
            else:
                left = budget[key] - cents(spent[key])
                result, cls = f"{money(left)} left" if left else "Exactly on budget", ""
            if o:
                top = sorted(((v, i) for (m, cc, i), v in items.items()
                              if (m, cc) == key and v > 0), key=lambda x: (-x[0], x[1]))
                if top:
                    result += (f'<small>Biggest item: {escape(top[0][1] or "no name")}, '
                               f'{money(top[0][0])}</small>')
            if has_budget and known and not any(k[:2] == key for k in items):
                result += "<small>No spending was recorded. Is something missing?</small>"
            bar = ""
            if has_budget and known:
                s, b = max(ZERO, spent[key]), max(ZERO, budget[key])
                scale = max(s, b) or Decimal(1)
                inside, extra = min(s, b) / scale * 100, max(ZERO, s - b) / scale * 100
                bar = (f'<span class="bar" aria-hidden="true"><i style="width:{inside:.1f}%"></i>'
                       f'<b style="width:{extra:.1f}%"></b></span>')
            body.append(f'<tr><th scope="row">{label(c)}{bar}</th>'
                        + cell(money(budget[key]) if has_budget else "–", "Budget")
                        + cell(money(spent[key]) if known else "Not known", "Spent")
                        + cell(result, "Result", cls) + "</tr>")
        if not any((month, c) in unknown for c in cats):
            total = sum((spent[(month, c)] for c in cats), ZERO)
            fact("spent", month, "all", total)
            body.append('<tr class="total"><th scope="row">All spending</th><td class="empty"></td>'
                        + cell(money(total), "Spent") + '<td class="empty"></td></tr>')
        return ('<table><thead><tr><th scope="col">Category</th><th scope="col">Budget</th>'
                '<th scope="col">Spent</th><th scope="col">Result</th></tr></thead><tbody>'
                + "".join(body) + "</tbody></table>")

    out = []
    # 1. The current month
    out.append(f'<p class="muted">{day_name(today)}. All amounts are in {HOME_CURRENCY}.</p>')
    n_now = budgets_checked([now])
    if not n_now:
        out.append(f"<h1>There is no budget to check for {month_name(now)}</h1>")
    else:
        o_now = overs(now)
        if o_now:
            total = sum((v for _, v in o_now), ZERO)
            fact("over_budget_sum", now, "all", total)
            out.append(f'<h1>{month_name(now)}: you are already over budget by '
                       f'<span class="bad">{money(total)}</span></h1>')
            out.append(f"<p>You are over in {len(o_now)} of {plural(n_now, 'budget')}: "
                       + join(f"<strong>{label(c)}</strong> by {money(v)}" for c, v in o_now)
                       + ". The month is not finished, so this can still grow.</p>")
        else:
            out.append(f"<h1>{month_name(now)}: you are not over budget so far</h1>"
                       "<p>The month is not finished.</p>")
    out.append(gaps([now]))
    if now in months:
        out.append(month_table(now))

    # 2. Earlier months
    n_past = budgets_checked(past)
    if n_past:
        by_cat = defaultdict(list)
        for m in past:
            for c, v in overs(m):
                by_cat[c].append((v, m))
        total = sum((v for hits in by_cat.values() for v, _ in hits), ZERO)
        span = month_name(past[0]) + (f" to {month_name(past[-1])}" if len(past) > 1 else "")
        fact("over_budget_sum", "finished months", "all", total)
        out.append(f"<h2>Finished months: {money(total)} over</h2>")
        n_hits = sum(map(len, by_cat.values()))
        out.append(f"<p>{span}. You went over {plural(n_hits, 'time')} "
                   f"in {plural(n_past, 'monthly budget')}.</p>")
        body = []
        cats = {c for m, c in budget if m in past and (m, c) not in unknown}
        sums = {c: sum((v for v, _ in by_cat[c]), ZERO) for c in cats}
        for c in sorted(cats, key=lambda c: (-sums[c], c)):
            n = sum(1 for m in past if (m, c) in budget and (m, c) not in unknown)
            fact("over_budget_sum", "finished months", c, sums[c])
            worst = "–"
            if by_cat[c]:
                v, m = min(by_cat[c], key=lambda x: (-x[0], x[1]))
                worst = f"{money(v)}<small>{month_name(m)}</small>"
            body.append(f'<tr><th scope="row">{label(c)}</th>'
                        + cell(money(sums[c]), "Total over", "bad" if sums[c] else "")
                        + cell(f"{len(by_cat[c])} of {n}", "Months over")
                        + cell(worst, "Worst month") + "</tr>")
        out.append('<table><thead><tr><th scope="col">Category</th><th scope="col">Total over</th>'
                   '<th scope="col">Months over</th><th scope="col">Worst month</th></tr></thead>'
                   "<tbody>" + "".join(body) + "</tbody></table>")
    out.append(gaps(past))
    if past:
        out.append("<h2>Month by month</h2><p>Tap a month to see all its budgets.</p>")
        for m in reversed(past):
            o = overs(m)
            if o:
                text = (f'<span class="bad">{money(sum((v for _, v in o), ZERO))} over</span>'
                        "<small>" + ", ".join(f"{label(c)} {money(v)}" for c, v in o) + "</small>")
                fact("over_budget_sum", m, "all", sum((v for _, v in o), ZERO))
            else:
                text = "not over" if budgets_checked([m]) else "no budget to check"
            out.append(f"<details><summary><strong>{month_name(m)}</strong>: {text}</summary>"
                       + month_table(m) + "</details>")

    # 3. Spending that has no budget
    free = defaultdict(list)
    for m, c in sorted(spent):
        if (m, c) not in budget and (m, c) not in unknown:
            free[c].append(m)
    if free:
        out.append("<h2>Spending with no budget</h2><p>This cannot be over budget, because no "
                   "budget was set. It is not in the amounts over budget above.</p><ul>")
        for c, ms in sorted(free.items()):
            total = sum((spent[(m, c)] for m in ms), ZERO)
            everything = [m for m, cc in spent if cc == c]
            whole = len(everything) == len(ms)
            fact("spent" if whole else "spent_without_budget", "all", c or "no category", total)
            out.append(f"<li><strong>{label(c)}</strong>: {money(total)} in "
                       f"{plural(len(ms), 'month')}{', with the current month so far' if now in ms else ''}</li>")
        out.append("</ul>")

    # 4. Notes
    assume = [
        "Each budget is for one category in one month. Money left in one budget does not "
        "reduce what is over in another, and nothing moves to the next month.",
        "Corrections replace the old line. Deleted lines do not count.",
        "A refund lowers spending in the month the money came back, not the month of the purchase.",
        "Dollars are changed to pesos with the rate of the month of each line.",
        "Amounts are rounded only at the end, so a sum can differ by a few cents.",
    ]
    out.append("<h2>How this is counted</h2><ul>"
               + "".join(f"<li>{escape(a)}</li>" for a in assume + notes) + "</ul>")
    fact_list = [{"measure": a, "period": p, "group": g, "value": v}
                 for (a, p, g), v in sorted(facts.items())]
    return PAGE.replace("@@BODY@@", "\n".join(out)), fact_list


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Where I am over budget</title>
<style>
body{font:17px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1d2329;background:#fff;
 max-width:760px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.7rem;line-height:1.25;margin:.2em 0 .5em}
h2{font-size:1.25rem;margin:2.2em 0 .3em}
p{margin:.3em 0 .8em}
.bad{color:#b3261e;font-weight:600}
.muted{color:#59636e}
small{display:block;color:#59636e;font-weight:400;font-size:.85rem}
table{border-collapse:collapse;width:100%;margin:12px 0}
th,td{padding:9px 8px;border-bottom:1px solid #dde1e6;text-align:right;vertical-align:top;
 font-variant-numeric:tabular-nums}
th:first-child{text-align:left;padding-left:0}
thead th{font-size:.85rem;color:#59636e;font-weight:600}
.total th,.total td{border-bottom:0;font-weight:600}
.bar{display:flex;width:130px;height:7px;margin-top:6px;background:#e6e9ed}
.bar i{background:#6b7d90}.bar b{background:#b3261e}
details{border-top:1px solid #dde1e6}
summary{padding:11px 0;cursor:pointer}
summary small{padding-left:1.1em}
@media(max-width:560px){
 thead{position:absolute;left:-9999px}
 table,tbody{display:block}
 tr{display:block;padding:10px 0;border-bottom:1px solid #dde1e6}
 th,td{display:block;border:0;padding:2px 0}
 td{display:flex;flex-wrap:wrap;justify-content:space-between}
 td::before{content:attr(data-l);color:#59636e;font-weight:400}
 td small{width:100%;text-align:right}
 td.empty{display:none}
 .bar{width:100%;margin-bottom:4px}
}
</style></head><body>
@@BODY@@
</body></html>
"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    page, facts = build(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page, encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False) + "\n",
                                      encoding="utf-8")


if __name__ == "__main__":
    main()
