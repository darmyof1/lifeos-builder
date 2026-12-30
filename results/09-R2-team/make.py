#!/usr/bin/env python3
"""Budget page. Usage: python3 make.py --data <data folder> --out <folder>"""
import argparse
import calendar
import csv
import json
import os
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape

MONTHS = ("January February March April May June July August September "
          "October November December").split()
CENT = Decimal("0.01")
ZERO = Decimal(0)


# ---------- reading ----------

def read_csv(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()
                 if k is not None} for row in csv.DictReader(f)]


def number(text):
    try:
        d = Decimal(text)
        return d if d.is_finite() else None
    except InvalidOperation:
        return None


def current_lines(rows, notes):
    """Return (sign, line) for each item that still counts."""
    by_id = {}
    for r in rows:
        if r["id"] in by_id:
            notes.append(f"Line {r['id']} is there more than once. Only the last one is used.")
        by_id[r["id"]] = r

    def root_and_depth(row):
        depth, seen = 0, set()
        while row["type"] in ("correction", "deleted"):
            if row["id"] in seen or row["refers_to"] not in by_id:
                return None, depth
            seen.add(row["id"])
            row, depth = by_id[row["refers_to"]], depth + 1
        return row, depth

    events = []
    for pos, r in enumerate(rows):
        if r["type"] not in ("purchase", "refund", "correction", "deleted"):
            notes.append(f"Line {r['id']} has an unknown type and is not counted.")
            continue
        root, depth = root_and_depth(r)
        if root is None:
            notes.append(f"Line {r['id']} changes a line that does not exist. "
                         "It is not counted.")
            continue
        events.append((r["recorded"], depth, pos, root["id"], r))
    events.sort(key=lambda e: e[:3])

    # The newest change to an item decides: a new version of it, or gone.
    state, before = {}, {}
    for _, depth, _, root_id, r in events:
        if depth == 0:
            state[root_id] = r
        elif r["type"] == "deleted":
            if by_id[r["refers_to"]]["type"] == "deleted":
                # The deletion itself is deleted: the item is back.
                state[root_id] = before.get(r["refers_to"])
            else:
                before[r["id"]] = state.get(root_id)
                state[root_id] = None
        else:
            if root_id in state and state[root_id] is None:
                notes.append(f"Line {r['id']} corrects a purchase that was deleted before. "
                             "It is counted again.")
            state[root_id] = r
    return [(-1 if by_id[k]["type"] == "refund" else 1, r)
            for k, r in state.items() if r is not None]


# ---------- calculating ----------

def add(values):
    """Sum. None (not known) makes the whole sum not known."""
    total = ZERO
    for v in values:
        if v is None:
            return None
        total += v
    return total


def cents(v):
    return None if v is None else v.quantize(CENT, ROUND_HALF_UP)


def calculate(folder):
    notes = []
    with open(os.path.join(folder, "today.txt"), encoding="utf-8-sig") as f:
        today = f.read().strip()
    now = today[:7]
    rates = {r["month"]: number(r["usd_to_dop"]) for r in read_csv(folder, "rates.csv")}

    spent, count, future = {}, {}, 0
    rows = read_csv(folder, "purchases.csv")
    known = [r for r in rows if r["recorded"] <= today]
    if len(known) < len(rows):
        notes.append(f"Lines recorded after today are not used ({len(rows) - len(known)}).")
    for sign, r in current_lines(known, notes):
        if r["date"] > today:
            future += 1
            continue
        month = r["date"][:7]
        cell = (month, r["category"])
        amount = number(r["amount"])
        if amount is not None and amount < 0:
            notes.append(f"Line {r['id']} has an amount below zero. Please check it.")
        if r["currency"] == "DOP":
            rate = Decimal(1)
        elif r["currency"] == "USD":
            rate = rates.get(month)
        else:
            rate = None
        if amount is None or not rate:
            why = "the amount cannot be read" if amount is None else \
                  "there is no exchange rate for it"
            notes.append(f"Line {r['id']} ({r['category']}, {month_name(month)}): {why}. "
                         "Totals that need it are shown as “not known”.")
            value = None
        else:
            value = sign * amount * rate
        spent[cell] = add([spent.get(cell, ZERO), value])
        count[cell] = count.get(cell, 0) + 1
    if future:
        notes.append(f"Lines dated after today are not counted ({future}).")

    budget = {}
    for r in read_csv(folder, "budget.csv"):
        cell = (r["month"], r["category"])
        if cell[0] > now:
            continue
        value = number(r["amount_dop"])
        if value is None:
            notes.append(f"The budget for {cell[1]}, {month_name(cell[0])} cannot be read. "
                         "It is treated as not set.")
            continue
        if cell in budget:
            notes.append(f"There are two budgets for {cell[1]}, {month_name(cell[0])}. "
                         "The last one is used.")
        budget[cell] = value

    for cell in budget:
        spent.setdefault(cell, ZERO)
    over = {}
    for cell, b in budget.items():
        s = spent[cell]
        over[cell] = None if s is None else max(ZERO, s - b)
    return {
        "today": today, "now": now, "notes": notes,
        "months": sorted({m for m, _ in spent} | {now}),
        "spent": spent, "count": count, "budget": budget, "over": over,
    }


# ---------- writing ----------

def month_name(m):
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}"


def short_month(m):
    return f"{MONTHS[int(m[5:7]) - 1][:3]} {m[:4]}"


def money(v):
    return "not known" if v is None else f"{cents(v):,.2f}"


def label(c):
    return escape(c[:1].upper() + c[1:]) if c else "(no category)"


def words(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def dop(text):
    """Add the currency, but only to a real number."""
    return text if text == "not known" else text + " DOP"


def is_over(v):
    return v is not None and cents(v) > 0


def bar(spent, budget, top):
    """Grey part: inside the budget. Red part: over it. Same scale for all bars."""
    inside = min(spent, budget) / top * 100 if top > 0 else ZERO
    inside = max(ZERO, inside)
    red = (spent - budget) / top * 100 if spent > budget and top > 0 else ZERO
    return (f'<div class="bar" aria-hidden="true"><i style="width:{inside:.1f}%"></i>'
            f'<b style="width:{min(red, Decimal(100)):.1f}%"></b></div>')


CSS = """
:root{--ink:#1c2330;--dim:#5a6372;--line:#dde1e8;--bg:#f5f6f8;--card:#fff;--red:#b3261e;--grey:#8b95a5}
@media(prefers-color-scheme:dark){:root{--ink:#e9ecf1;--dim:#a5aebc;--line:#363d49;--bg:#14181f;--card:#1d232c;--red:#ff8a80;--grey:#77818f}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:820px;margin:0 auto;padding:20px 16px 48px}
h1{font-size:1.55rem;line-height:1.25;margin:4px 0 8px}h2{font-size:1.2rem;margin:36px 0 6px}
p{margin:6px 0}.dim{color:var(--dim);font-size:.92rem}.red{color:var(--red);font-weight:650}
.item{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:10px 0}
.row{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px}
.item .row{font-size:1.1rem;font-weight:650}
.bar{display:flex;height:10px;margin:8px 0;background:var(--line);border-radius:3px;overflow:hidden}
.bar i{background:var(--grey)}.bar b{background:var(--red)}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:8px;margin:10px 0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;text-align:right;white-space:nowrap;border-bottom:1px solid var(--line)}
th:first-child,td:first-child{text-align:left;position:sticky;left:0;background:var(--card)}
thead th{font-size:.88rem;color:var(--dim)}tbody th{font-weight:500}
tr:last-child>*{border-bottom:0}tr.sum>*{font-weight:650;border-top:2px solid var(--line)}
details{margin:8px 0}summary{cursor:pointer;padding:8px 0}
"""


def table(head, rows, sum_row=None):
    out = ['<div class="scroll"><table><thead><tr>',
           "".join(f'<th scope="col">{h}</th>' for h in head), "</tr></thead><tbody>"]
    for i, r in enumerate(rows + ([sum_row] if sum_row else [])):
        cls = ' class="sum"' if sum_row and i == len(rows) else ""
        out.append(f'<tr{cls}><th scope="row">{r[0]}</th>'
                   + "".join(f"<td>{c}</td>" for c in r[1:]) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def build(d):
    spent, budget, over, now = d["spent"], d["budget"], d["over"], d["now"]
    facts = {}

    def show(measure, period, group, value):
        """Text for the page; the same number goes to facts.json."""
        if value is not None:
            facts[(measure, period, group)] = float(cents(value))
        return money(value)

    def over_text(cell):
        v = over[cell]
        text = show("over_budget", cell[0], cell[1], v)
        if v is None:
            return text
        return f'<span class="red">{text}</span>' if is_over(v) else \
            '<span class="dim">not over</span>'

    def total_over(period, group, cells):
        return show("total_over_budget", period, group, add(over[c] for c in cells))

    def order(cells):
        return sorted(cells, key=lambda c: (over[c] is not None, -(over[c] or ZERO), c[1]))

    cells = sorted(budget)
    now_cells = [c for c in cells if c[0] == now]
    day, days = int(d["today"][8:10]), calendar.monthrange(int(now[:4]), int(now[5:7]))[1]
    unknown_now = [c for c in now_cells if over[c] is None]
    hits = [c for c in order(now_cells) if is_over(over[c])]
    name = month_name(now)
    h = []

    def empty(c):
        return not d["count"].get(c)

    # 1. The answer for the current month
    if not now_cells:
        h.append(f"<h1>No budget is set for {name}.</h1>")
    elif hits:
        total = show("total_over_budget", now, "all", add(over[c] for c in hits)) \
            if unknown_now else total_over(now, "all", now_cells)
        h.append(f'<h1>In {name} you are over budget in '
                 f'{plural(len(hits), "category", "categories")}, <span class="red">by '
                 f'{"at least " if unknown_now else ""}{dop(total)}</span>.</h1>')
    elif unknown_now:
        h.append(f"<h1>For {name} the answer is not complete: some totals are not known.</h1>")
    else:
        h.append(f"<h1>In {name} you are not over budget in any category so far.</h1>")
    h.append(f'<p class="dim">Up to {day} {name}, day {day} of {days}. The month is not '
             "finished" + (", but the budgets are for the full month" if now_cells else "")
             + ".</p>")
    top = max([spent[c] for c in hits], default=ZERO)
    for c in hits:
        h.append(f'<div class="item"><div class="row"><span>{label(c[1])}</span>'
                 f'<span class="red">{show("over_budget", now, c[1], over[c])} over</span></div>'
                 f"{bar(spent[c], budget[c], top)}"
                 f'<div class="dim">Spent {show("spent", now, c[1], spent[c])} of a budget of '
                 f'{show("budget", now, c[1], budget[c])}</div></div>')
    if hits:
        h.append('<p class="dim">Bars: grey is spending inside the budget, red is over it.</p>')
    rest = [c for c in now_cells if over[c] is not None and c not in hits]
    if rest:
        h.append("<p>Not over so far: " + words(
            f"{label(c[1])} ({show('budget_left', now, c[1], budget[c] - spent[c])} left"
            f"{', no purchases recorded' if empty(c) else ''})" for c in rest) + "."
            + (" This money is not taken off the total above." if hits else "") + "</p>")
    if unknown_now:
        h.append("<p>Not known: " + words(label(c[1]) for c in unknown_now) + ".</p>")

    loose = sorted(c for c in spent if c[0] == now and c not in budget)
    if loose:
        h.append("<p>No budget is set for " + words(
            f"{label(c[1])} ({show('spent', now, c[1], spent[c])} spent)" for c in loose)
            + ".</p>")

    # 2. All months
    months = [m for m in d["months"] if any(c[0] == m for c in cells)]
    cats = sorted({c[1] for c in cells})
    if cells:
        by_cat = {k: [c for c in cells if c[1] == k] for k in cats}
        cat_total = {k: add(over[c] for c in v) for k, v in by_cat.items()}
        cats.sort(key=lambda k: (cat_total[k] is not None, -(cat_total[k] or ZERO), k))
        n_over = sum(is_over(over[c]) for c in cells)
        h.append(f"<h2>All months together, {month_name(months[0])} to "
                 f"{month_name(months[-1])}</h2>" if len(months) > 1 else
                 f"<h2>{month_name(months[0])}, all categories</h2>")
        h.append(f'<p>Total over budget: <span class="red">'
                 f'{dop(total_over("all", "all", cells))}</span>. You were over in {n_over} of '
                 f'{plural(len(cells), "monthly budget", "monthly budgets")}'
                 + (f", including {name} so far" if now_cells else "") + ".")
        closed = [c for c in cells if c[0] < now]
        if closed and now_cells:
            h.append(f' Of this, {dop(total_over("finished months", "all", closed))} '
                     "is from finished months.")
        h.append("</p>")
        always = [k for k in cats if len(by_cat[k]) == len(months) > 1
                  and all(is_over(over[c]) for c in by_cat[k])]
        if always:
            h.append(f"<p>{words(label(k) for k in always)} "
                     f'{"was" if len(always) == 1 else "were"} over budget in every month shown.</p>')
        room = add(None if spent[c] is None else max(ZERO, budget[c] - spent[c]) for c in cells)
        h.append(f'<p class="dim">These totals add up only the amounts over budget. Money left '
                 f'in other budgets ({dop(show("budget_left", "all", "all", room))} in total) is '
                 "not taken off.</p>")
        rows = []
        for m in reversed(months):
            mark = "<br>(so far)" if m == now else ""
            rows.append([short_month(m) + mark,
                         f'<b>{total_over(m, "all", [c for c in cells if c[0] == m])}</b>']
                        + [over_text((m, k)) + ('<br><span class="dim">no purchases<br>recorded</span>'
                                               if empty((m, k)) else "")
                           if (m, k) in budget else
                           '<span class="dim">no budget</span>' for k in cats])
        h.append("<h3>Amount over budget, in DOP</h3>")
        h.append(table(["Month", "Total"] + [label(k) for k in cats], rows,
                       ["All months", total_over("all", "all", cells)]
                       + [total_over("all", k, by_cat[k]) for k in cats]))

    # 3. Each month in detail
    h.append("<h2>Spent and budget, month by month</h2>"
             '<p class="dim">Choose a month to open it. Amounts in DOP.</p>')
    for m in reversed(d["months"]):
        rows = []
        for c in order(x for x in cells if x[0] == m):
            none = '<br><span class="dim">no purchases<br>recorded</span>' if empty(c) else ""
            rows.append([label(c[1]) + none, show("spent", m, c[1], spent[c]),
                         show("budget", m, c[1], budget[c]), over_text(c)])
        for c in sorted(x for x in spent if x[0] == m and x not in budget):
            rows.append([label(c[1]), show("spent", m, c[1], spent[c]),
                         '<span class="dim">no budget</span>', "–"])
        all_spent = add(v for c, v in spent.items() if c[0] == m)
        in_month = [c for c in cells if c[0] == m]
        o_sum = total_over(m, "all", in_month) if in_month else "–"
        so_far = " (so far)" if m == now else ""
        h.append(f"<details><summary>{month_name(m)}{so_far}: "
                 + (f"over budget {o_sum}" if in_month else "no budget") + "</summary>")
        if rows:
            h.append(table(["Category", "Spent", "Budget", "Over"], rows))
        h.append(f'<p class="dim">Spent in all categories, with or without a budget: '
                 f'{show("spent", m, "all", all_spent)}.</p></details>')

    # 4. Spending without a budget
    free = sorted(c for c in spent if c not in budget)
    if free:
        h.append("<h2>Spending without a budget</h2><p>No budget was set here, so it cannot be "
                 "over budget. It is not in the amounts over budget above.</p>")
        rows = []
        for k in sorted({c[1] for c in free}):
            mine = [c for c in free if c[1] == k]
            value = add(spent[c] for c in mine)
            if k not in cats:
                text = show("spent", "all", k, value)
            else:
                text = show("spent_without_budget", "all", k, value)
            rows.append([label(k), str(len(mine)), text])
        h.append(table(["Category", "Months", "Spent, DOP"], rows))

    # 5. Assumptions
    h.append("<h2>How this was worked out</h2><ul>"
             f"<li>The day used as today is {day} {name}. It comes from the data.</li>"
             "<li>Corrected purchases replace the old ones. Deleted purchases do not count, "
             "even if they were corrected before.</li>"
             "<li>A refund lowers spending in the month the money came back, not in the month "
             "of the purchase.</li>"
             "<li>Dollars are changed to pesos (DOP) with the exchange rate for that month.</li>"
             "<li>Totals are rounded only at the end, so a sum can differ by 0.01.</li>"
             + "".join(f"<li>{escape(n)}</li>" for n in d["notes"]) + "</ul>")

    page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Over budget: {name}</title><style>{CSS}</style></head><body><main>\n"
            + "\n".join(h) + "\n</main></body></html>\n")
    return page, [{"measure": k[0], "period": k[1], "group": k[2], "value": v}
                  for k, v in sorted(facts.items())]


def main():
    p = argparse.ArgumentParser(description="Write index.html and facts.json")
    p.add_argument("--data", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    page, facts = build(calculate(a.data))
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    with open(os.path.join(a.out, "facts.json"), "w", encoding="utf-8") as f:
        json.dump(facts, f, indent=1, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
