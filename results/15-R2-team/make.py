#!/usr/bin/env python3
"""Budget page: where spending is above the budget, and by how much.

Usage: python3 make.py --data <data folder> --out <folder>
Writes index.html and facts.json. Standard library only.
"""
import argparse
import csv
import datetime
import html
import json
import os
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0")
MONTH_NAMES = ("January February March April May June July August September "
               "October November December").split()


class DataError(Exception):
    """The data cannot give a safe number."""


# ---------------------------------------------------------------- reading

def read_csv(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as f:
        rows = []
        for raw in csv.DictReader(f):
            row = {(k or "").strip(): (v or "").strip()
                   for k, v in raw.items() if isinstance(v, (str, type(None)))}
            if any(row.values()):
                rows.append(row)
        return rows


def number(text, where):
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite():
        raise DataError(f"{where}: '{text}' is not a number")
    return value


def day(text, where):
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        raise DataError(f"{where}: '{text}' is not a day (YYYY-MM-DD)")


def cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP) + ZERO


# ---------------------------------------------------------------- which lines count

def final_lines(rows, notes):
    """Apply corrections and deletions. Returns [(line, is_refund)]."""
    by_id, order = {}, {}
    for n, row in enumerate(rows):
        key = row["id"]
        if key in by_id:
            if by_id[key] != row:
                raise DataError(f"purchases.csv: id {key} is used for two different lines")
            notes.append(f"Line {key} is in the file twice. It is counted once.")
            continue
        by_id[key], order[key] = row, n

    changes = {}
    for key, row in by_id.items():
        kind, ref = row["type"], row["refers_to"]
        if kind not in ("purchase", "correction", "deleted", "refund"):
            raise DataError(f"purchases.csv: line {key} has the unknown type '{kind}'")
        if kind in ("correction", "deleted"):
            if ref not in by_id:
                raise DataError(f"purchases.csv: line {key} refers to '{ref}', which does not exist")
            changes.setdefault(ref, []).append(key)

    def root_of(key):
        seen = set()
        while by_id[key]["type"] in ("correction", "deleted"):
            if key in seen:
                raise DataError(f"purchases.csv: line {key} refers to itself in a circle")
            seen.add(key)
            key = by_id[key]["refers_to"]
        return key

    for key in by_id:
        root_of(key)

    def last_version(key):
        """The id that counts for this line, or None if it was deleted."""
        while True:
            later = changes.get(key, [])
            if any(by_id[c]["type"] == "deleted" and last_version(c) for c in later):
                return None
            fixes = [c for c in later if by_id[c]["type"] == "correction"]
            if not fixes:
                return key
            key = max(fixes, key=lambda c: (by_id[c]["recorded"], order[c]))

    result = []
    for key, row in by_id.items():
        if row["type"] not in ("purchase", "refund"):
            continue
        final = last_version(key)
        if row["type"] == "refund":
            ref = row["refers_to"]
            if ref not in by_id:
                notes.append(f"Refund {key} does not point to a known purchase. It is still counted.")
            elif final and last_version(root_of(ref)) is None:
                notes.append(f"Refund {key} is for a purchase that was deleted. "
                             "It is still counted, so please check it.")
        if final:
            result.append((by_id[final], row["type"] == "refund"))
    return result


# ---------------------------------------------------------------- numbers

def load(folder):
    notes = []
    with open(os.path.join(folder, "today.txt"), encoding="utf-8-sig") as f:
        today = day(f.read().strip(), "today.txt")
    current = today.isoformat()[:7]

    rates = {r["month"]: number(r["usd_to_dop"], f"rates.csv, {r['month']}")
             for r in read_csv(folder, "rates.csv")}

    budget = {}
    for r in read_csv(folder, "budget.csv"):
        key = (r["month"], r["category"])
        value = number(r["amount_dop"], f"budget.csv, {key[0]} {key[1]}")
        if budget.get(key, value) != value:
            raise DataError(f"budget.csv: two different budgets for {key[1]} in {key[0]}")
        budget[key] = value

    lines, seen = {}, {}
    for row, is_refund in final_lines(read_csv(folder, "purchases.csv"), notes):
        where = f"purchases.csv, line {row['id']}"
        when = day(row["date"], where)
        if when > today:
            notes.append(f"Line {row['id']} ({row['item']}, {row['amount']} {row['currency']}) has the date "
                         f"{row['date']}, which is after today. It is not counted.")
            continue
        month = row["date"][:7]
        original = number(row["amount"], where)
        if original < 0:
            raise DataError(f"{where}: the amount is below zero")
        if row["currency"] == "DOP":
            value = original
        elif row["currency"] == "USD":
            if month not in rates:
                raise DataError(f"{where}: no dollar rate for {month}")
            value = original * rates[month]
        else:
            raise DataError(f"{where}: unknown currency '{row['currency']}'")
        same = (row["date"], row["item"], row["category"], original, row["currency"], is_refund)
        if same in seen:
            notes.append(f"Lines {seen[same]} and {row['id']} look the same ({row['item']}, {row['date']}). "
                         "Both are counted.")
        seen.setdefault(same, row["id"])
        lines.setdefault((month, row["category"]), []).append({
            "id": row["id"], "date": row["date"], "item": row["item"], "refund": is_refund,
            "dop": -value if is_refund else value,
            "usd": original if row["currency"] == "USD" else None})
    for group in lines.values():
        group.sort(key=lambda x: (x["date"], x["id"]))

    later = sorted({m for m, _ in budget if m > current})
    if later:
        notes.append("Budgets for months after this one are not shown: "
                     + ", ".join(month_name(m) for m in later) + ".")
    return today, current, budget, lines, notes


def calculate(current, budget, lines):
    keys = {k for k in budget if k[0] <= current} | set(lines)
    cells, exact = {}, {}
    for key in keys:
        exact[key] = sum((x["dop"] for x in lines.get(key, [])), ZERO)
        spent = cents(exact[key])
        plan = budget.get(key)
        cells[key] = {"spent": spent, "budget": plan,
                      "over": None if plan is None else max(ZERO, spent - plan)}
    return cells, exact


# ---------------------------------------------------------------- page

def money(value):
    return f"{cents(value):,.2f}"


def month_name(month):
    return f"{MONTH_NAMES[int(month[5:7]) - 1]} {month[:4]}"


def day_name(date):
    return f"{int(date[8:10])} {MONTH_NAMES[int(date[5:7]) - 1]}"


def plural(count, word):
    return f"{count} {word if count == 1 else word[:-1] + 'ies' if word.endswith('y') else word + 's'}"


esc = html.escape

STYLE = """
:root{color-scheme:light}*{box-sizing:border-box}
body{margin:0;background:#f5f5f2;color:#1d2327;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:760px;margin:0 auto;padding:20px 14px 48px}
h1{font-size:1rem;font-weight:600;color:#59636b;margin:0 0 6px}
h2{font-size:1.2rem;margin:36px 0 6px}
.lead{font-size:1.55rem;line-height:1.25;font-weight:700;margin:0 0 8px}
p{margin:0 0 10px}.quiet{color:#59636b;font-size:.92rem}.over{color:#a8231c;font-weight:700}
.box{background:#fff;border:1px solid #dcdfe0;border-radius:8px;padding:4px 14px;margin:12px 0}
.row{padding:12px 0;border-top:1px solid #e8eaea}.row:first-child{border-top:0}
.top{display:flex;justify-content:space-between;gap:12px;font-weight:700;flex-wrap:wrap}
.bar{position:relative;height:10px;background:#eceeee;border-radius:2px;margin:7px 0 5px}
.bar i{position:absolute;left:0;top:0;bottom:0;background:#5b7f95;border-radius:2px}
.bar i.x{background:#c4483f}.bar b{position:absolute;top:-3px;bottom:-3px;width:2px;background:#1d2327}
table{width:100%;border-collapse:collapse;font-size:.9rem;font-variant-numeric:tabular-nums}
th,td{padding:7px 4px;text-align:right;border-top:1px solid #e8eaea;vertical-align:top}
thead th{border-top:0;color:#59636b;font-weight:600}
th:first-child,td:first-child{text-align:left}tbody th{font-weight:600;overflow-wrap:anywhere}
tr.sum>*{border-top:2px solid #59636b;font-weight:700}
.lines td:nth-child(2){text-align:left;overflow-wrap:anywhere}.lines td:first-child{white-space:nowrap}
details{margin:4px 0}summary{cursor:pointer;padding:8px 0}
details details summary{color:#24566f;font-size:.92rem}
.note{background:#fff6dc;border:1px solid #e3cd8b;border-radius:8px;padding:10px 14px;margin:12px 0}
ul{padding-left:20px;margin:6px 0}li{margin:4px 0}
@media(max-width:420px){table{font-size:.82rem}th,td{padding:7px 2px}.lead{font-size:1.35rem}}
"""


def build_page(today, current, cells, exact, lines, notes):
    facts = {}

    def fact(measure, period, group, value):
        facts[(measure, period, group)] = cents(value)
        return money(value)

    months = sorted({m for m, _ in cells} | {current})
    finished = [m for m in months if m != current]
    groups = sorted({c for _, c in cells})

    def ranked(month):
        """Categories with a budget, largest overrun first, then the least room left."""
        found = [(c, cells[month, c]) for c in groups
                 if (month, c) in cells and cells[month, c]["budget"] is not None]
        return sorted(found, key=lambda x: (-x[1]["over"], x[1]["budget"] - x[1]["spent"], x[0]))

    def total_over(month):
        return sum((v["over"] for _, v in ranked(month)), ZERO)

    def budgeted(month):
        """Spent and budget of all categories that have a budget."""
        rows = ranked(month)
        return (sum((exact[month, c] for c, _ in rows), ZERO), sum((v["budget"] for _, v in rows), ZERO))

    out = []
    add = out.append
    now = ranked(current)
    over_now = [x for x in now if x[1]["over"] > 0]
    today_text = f"{day_name(today.isoformat())} {today.year}"

    # --- the answer
    add("<h1>Where you are over budget</h1>")
    if not now:
        add(f'<p class="lead">No budget is set for {month_name(current)}, '
            "so this page cannot say if you are over this month.</p>")
    elif not over_now:
        add(f'<p class="lead">{month_name(current)}: you are not over any budget so far.</p>')
    else:
        add(f'<p class="lead">{month_name(current)} so far: {len(over_now)} of '
            f'{plural(len(now), "budget")} {"is" if len(over_now) == 1 else "are"} over, '
            f'by <span class="over">{money(total_over(current))} pesos</span>'
            f'{" together" if len(over_now) > 1 else ""}.</p>')
    if now:
        spent, plan = budgeted(current)
        gap = spent - plan
        result = (f"{money(gap)} over" if gap > 0 else f"{money(-gap)} left" if gap < 0 else "exactly on budget")
        add(f"<p>All budgets added up: spent {money(spent)} of {money(plan)}, {result}.</p>")
    free = [(c, cells[current, c]["spent"]) for c in groups
            if (current, c) in cells and cells[current, c]["budget"] is None]
    if free:
        add("<p>Not in these figures, because no budget is set: "
            + ", ".join(f'{esc(c)} {fact("spent", current, c, v)} spent' for c, v in free) + ".</p>")
    add(f'<p class="quiet">Counted up to {today_text}. The month is not finished, but the budgets are for the '
        "whole month. All amounts are in Dominican pesos (DOP).</p>")
    if notes:
        add('<div class="note"><strong>Please check</strong><ul>'
            + "".join(f"<li>{esc(n)}</li>" for n in notes) + "</ul></div>")

    if now:
        scale = max([max(v["spent"], v["budget"]) for _, v in now] + [CENT])

        def width(value):
            return f"{max(ZERO, min(Decimal(100), value * 100 / scale)):.1f}%"
        add('<div class="box">')
        for c, v in now:
            over, left = v["over"], v["budget"] - v["spent"]
            spent = fact("spent", current, c, v["spent"])
            plan = fact("budget", current, c, v["budget"])
            fact("over_budget", current, c, over)
            state = (f'<span class="over">{money(over)} over</span>' if over > 0
                     else f"<span>not over, {money(left)} left</span>")
            red = (f'<i class="x" style="left:{width(v["budget"])};width:{width(over)}"></i>' if over > 0 else "")
            add(f'<div class="row"><div class="top"><span>{esc(c)}</span>{state}</div>'
                f'<div class="bar" aria-hidden="true"><i style="width:{width(min(v["spent"], v["budget"]))}"></i>'
                f'{red}<b style="left:calc({width(v["budget"])} - 1px)"></b></div>'
                f'<div class="quiet">Spent {spent} of a budget of {plan}</div></div>')
        add("</div>")
        add('<p class="quiet">The black mark is the budget. Red is the part above it.</p>')

    # --- finished months
    with_budget = [m for m in finished if ranked(m)]
    if finished:
        add("<h2>Finished months</h2>")
        if with_budget:
            whole = sum((total_over(m) for m in with_budget), ZERO)
            count = sum(1 for m in with_budget if total_over(m) > 0)
            add(f"<p>At least one budget was over in {count} of {plural(len(with_budget), 'finished month')}. "
                f"Adding only the budgets that were over, that is <strong>{money(whole)}</strong> pesos.</p>")
        add('<div class="box">')
        for m in reversed(finished):
            over = [(c, v) for c, v in ranked(m) if v["over"] > 0]
            if over:
                state = f'<span class="over">{money(total_over(m))} over</span>'
                text = ", ".join(f'{esc(c)} {fact("over_budget", m, c, v["over"])}' for c, v in over)
            else:
                state = "<span>not over</span>" if ranked(m) else "<span>no budget set</span>"
                text = ""
            empty = [c for c, _ in ranked(m) if not lines.get((m, c))]
            if empty:
                text += (("<br>" if text else "") + "No purchases recorded for " + esc(", ".join(empty))
                         + ". Please check that none are missing.")
            add(f'<div class="row"><div class="top"><span>{month_name(m)}</span>{state}</div>'
                f'<div class="quiet">{text}</div></div>')
        add("</div>")

    # --- by category
    add("<h2>Which categories go over most</h2>")
    add(f'<p class="quiet">All months together, {month_name(months[0])} to {month_name(current)} so far.</p>')
    totals = []
    for c in groups:
        mine = [cells[m, c] for m in months if (m, c) in cells]
        planned = [v for v in mine if v["budget"] is not None]
        totals.append((c, sum((exact[m, c] for m in months if (m, c) in cells), ZERO),
                       sum((v["over"] for v in planned), ZERO),
                       sum(1 for v in planned if v["over"] > 0), len(planned)))
    totals.sort(key=lambda t: (t[4] == 0, -t[2], t[0]))
    add('<div class="box"><table><thead><tr><th>Category</th><th>Months over</th><th>Spent</th>'
        "<th>Over</th></tr></thead><tbody>")
    for c, spent, over, times, planned in totals:
        shown = f"{times} of {planned}" if planned else "no budget"
        amount = f'<span class="over">{money(over)}</span>' if over > 0 else (money(over) if planned else "&ndash;")
        add(f'<tr><th>{esc(c)}</th><td>{shown}</td><td>{fact("spent", "all", c, spent)}</td><td>{amount}</td></tr>')
    add(f'<tr class="sum"><th>All</th><td></td><td>{fact("spent", "all", "all", sum(exact.values(), ZERO))}</td>'
        f"<td>{money(sum((t[2] for t in totals), ZERO))}</td></tr></tbody></table></div>")
    if any(v["budget"] is None for v in cells.values()):
        add('<p class="quiet">Spending with no budget is in Spent, but it is never counted as over.</p>')

    # --- details
    add("<h2>Every month in detail</h2>")
    add('<p class="quiet">Open a month to see budgets and purchases.</p>')
    for m in reversed(months):
        rows = ranked(m) + [(c, cells[m, c]) for c in groups
                            if (m, c) in cells and cells[m, c]["budget"] is None]
        name = month_name(m) + (" so far" if m == current else "")
        add(f'<details class="box"><summary><strong>{name}</strong></summary>')
        add("<table><thead><tr><th>Category</th><th>Spent</th><th>Budget</th><th>Over</th></tr></thead><tbody>")
        for c, v in rows:
            spent = fact("spent", m, c, v["spent"])
            if v["budget"] is None:
                plan, over = "no budget", "&ndash;"
            else:
                plan = fact("budget", m, c, v["budget"])
                over = fact("over_budget", m, c, v["over"])
                if v["over"] > 0:
                    over = f'<span class="over">{over}</span>'
            add(f"<tr><th>{esc(c)}</th><td>{spent}</td><td>{plan}</td><td>{over}</td></tr>")
        if any(v["budget"] is None for _, v in rows) and ranked(m):
            spent, plan = budgeted(m)
            add(f'<tr class="sum"><th>With a budget</th><td>{money(spent)}</td><td>{money(plan)}</td>'
                f"<td>{money(total_over(m))}</td></tr>")
            end, over = "All spending", ""
        else:
            end, over = "All", money(total_over(m)) if ranked(m) else ""
        month_spent = sum((exact[m, c] for c, _ in rows), ZERO)
        add(f'<tr class="sum"><th>{end}</th><td>{fact("spent", m, "all", month_spent)}</td><td></td>'
            f"<td>{over}</td></tr></tbody></table>")
        for c, v in rows:
            bought = lines.get((m, c), [])
            if not bought:
                continue
            add(f"<details><summary>{esc(c)}: what the money was spent on</summary>"
                '<table class="lines"><tbody>')
            for x in bought:
                extra = ", money back" if x["refund"] else ""
                if x["usd"] is not None:
                    extra += f" ({money(x['usd'])} US dollars)"
                add(f'<tr><td>{day_name(x["date"])}</td><td>{esc(x["item"])}{extra}</td>'
                    f'<td>{money(x["dop"])}</td></tr>')
            add(f'<tr class="sum"><td>Total</td><td></td><td>{money(v["spent"])}</td></tr></tbody></table></details>')
        add("</details>")

    # --- rules
    add("<h2>How this is counted</h2><ul>")
    for text in (
            "Over means spent minus budget. If you spent less than the budget, over is 0.",
            "A total in an Over column adds only the budgets that are over. Money left in other budgets is not "
            "taken off.",
            "Corrected lines replace the old ones, in the month of the corrected date. Deleted lines do not count.",
            "Money back is taken off in the month and category where it came back, "
            "even if you bought the item in an earlier month.",
            "Dollars are changed to pesos with the rate of the month of the line.",
            "Amounts are rounded only at the end, so a list can differ from its total by a cent or so."):
        add(f"<li>{text}</li>")
    add("</ul>")

    page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Where you are over budget</title><style>{STYLE}</style></head>\n<body><main>\n"
            + "\n".join(out) + "\n</main></body></html>\n")
    listed = [{"measure": k[0], "period": k[1], "group": k[2], "value": float(facts[k])} for k in sorted(facts)]
    return page, listed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        today, current, budget, lines, notes = load(args.data)
        cells, exact = calculate(current, budget, lines)
        page, facts = build_page(today, current, cells, exact, lines, notes)
        problem = None
    except (DataError, OSError, KeyError) as error:
        # Replace any older page, so that old numbers never look like new ones.
        problem = f"column {error} is missing" if isinstance(error, KeyError) else str(error)
        facts = []
        page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f"<title>Budget page not made</title><style>{STYLE}</style></head><body><main>"
                "<h1>Where you are over budget</h1><p class=\"lead\">There are no numbers today, because "
                f'the data has a problem.</p><div class="note">{esc(problem)}</div></main></body></html>\n')
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    with open(os.path.join(args.out, "facts.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(facts, f, indent=1, ensure_ascii=False)
        f.write("\n")
    if problem:
        sys.exit(f"No numbers were made: {problem}")


if __name__ == "__main__":
    main()
