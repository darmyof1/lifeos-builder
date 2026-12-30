#!/usr/bin/env python3
"""Spending dashboard. Usage: python3 make.py --data <data folder> --out <folder>"""
import argparse
import csv
import datetime
import json
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from pathlib import Path

NAMES = ("January February March April May June July August September "
         "October November December").split()
CENT = Decimal("0.01")
ZERO = Decimal(0)


# ---------- reading ----------

def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k}
                for row in csv.DictReader(f)]


def number(text):
    try:
        n = Decimal(text)
        return n if n.is_finite() else None
    except InvalidOperation:
        return None


def lookup(rows, key, column, what, notes):
    """Table of single values. Two different values for one key: use neither."""
    out, bad = {}, set()
    for r in rows:
        k, v = key(r), number(r[column])
        label = " ".join(k) if isinstance(k, tuple) else k
        if v is None or (k in out and out[k] != v):
            bad.add(k)
            notes.append(f"The {what} for {label} is unclear in the data, so it is not used.")
        else:
            out[k] = v
    return {k: v for k, v in out.items() if k not in bad}


def final_lines(rows, notes):
    """Apply corrections and deletions. Gives (sign, line) for each line that counts."""
    by_id = {}
    for r in rows:
        old = by_id.get(r["id"])
        if old is None:
            by_id[r["id"]] = r
        elif old == r:
            notes.append(f"Line {r['id']} is in the file twice. It is counted once.")
        else:
            sys.exit(f"Stopped: two different lines have the id {r['id']}.")

    def root(r):
        seen = set()
        while r["type"] in ("correction", "deleted"):
            if r["id"] in seen:
                sys.exit(f"Stopped: line {r['id']} refers to itself.")
            seen.add(r["id"])
            target = by_id.get(r["refers_to"])
            if target is None:
                notes.append(f"Line {r['id']} changes a line that is not in the file.")
                break
            r = target
        return r

    # All lines about one purchase or refund form a chain; the last recorded one decides.
    chains = {}
    for r in sorted(by_id.values(), key=lambda r: r["recorded"]):  # stable: file order on ties
        if r["type"] not in ("purchase", "correction", "deleted", "refund"):
            sys.exit(f"Stopped: line {r['id']} has the unknown type {r['type']!r}.")
        first = root(r)
        chains.setdefault(first["id"], (first, []))[1].append(r)
    for first, chain in chains.values():
        changes = [r for r in chain if r is not first]
        last = changes[-1] if changes else first
        if last["type"] != "deleted":
            yield (-1 if first["type"] == "refund" else 1), last


# ---------- calculating ----------

def month_range(first, last):
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def calculate(folder):
    notes = []
    today = datetime.date.fromisoformat((folder / "today.txt").read_text("utf-8-sig").strip())
    now = today.isoformat()[:7]
    rates = lookup(read_csv(folder / "rates.csv"), lambda r: r["month"],
                   "usd_to_dop", "dollar rate", notes)
    budget = lookup(read_csv(folder / "budget.csv"), lambda r: (r["month"], r["category"]),
                    "amount_dop", "budget", notes)
    budget = {k: v for k, v in budget.items() if k[0] <= now}

    cells, unknown = {}, set()
    rows = read_csv(folder / "purchases.csv")
    for sign, r in final_lines(rows, notes):
        day = datetime.date.fromisoformat(r["date"])
        if day > today:
            notes.append(f"Line {r['id']} has a date after today. It is not counted yet.")
            continue
        month, amount = r["date"][:7], number(r["amount"])
        key = (month, r["category"])
        rate = {"DOP": Decimal(1), "USD": rates.get(month)}.get(r["currency"])
        if amount is None or not rate or rate < 0:
            why = "no clear amount" if amount is None else f"no {r['currency']} rate for its month"
            notes.append(f"Line {r['id']} has {why}. Totals that need it are shown as “not known”.")
            unknown.add(key)
            continue
        cells[key] = cells.get(key, ZERO) + sign * amount * rate

    used = set(cells) | unknown | set(budget)
    months = month_range(min([k[0] for k in used] + [now]), now)
    cats = sorted({k[1] for k in used})

    def total(ms, cs):
        keys = [(m, c) for m in ms for c in cs]
        if any(k in unknown for k in keys):
            return None
        return sum((cells.get(k, ZERO) for k in keys), ZERO)

    # A usual category with nothing in a finished month may be a gap in the records.
    has = set(cells) | unknown
    gaps = [(m, c) for m in months[:-1] for c in cats if (m, c) not in has
            and 2 * sum((x, c) in has for x in months) > len(months)]

    spent = {}
    for m, ms in [(m, [m]) for m in months] + [("all", months)]:
        for c, cs in [(c, [c]) for c in cats] + [("all", cats)]:
            spent[m, c] = total(ms, cs)
    over = {k: max(ZERO, spent[k] - b) for k, b in budget.items() if spent[k] is not None}
    # Largest category first; a category with an unknown total goes last.
    cats.sort(key=lambda c: (spent["all", c] is None, -(spent["all", c] or ZERO), c))
    return dict(today=today, now=now, months=months, cats=cats, spent=spent,
                budget=budget, over=over, has=has, gaps=gaps, notes=list(dict.fromkeys(notes)))


# ---------- writing ----------

def cents(n):
    n = n.quantize(CENT, ROUND_HALF_UP)
    return n if n else ZERO.quantize(CENT)  # no "-0.00"


def show(n):
    return "not known" if n is None else f"{cents(n):,.2f}"


def facts(d):
    out = []
    for m in d["months"] + ["all"]:
        for c in d["cats"] + ["all"]:
            for name in ("spent", "budget", "over_budget"):
                table = d["over" if name == "over_budget" else name]
                if table.get((m, c)) is not None:
                    out.append(dict(measure=name, period=m, group=c, value=float(cents(table[m, c]))))
    return out


def month_name(m, short=False):
    name = NAMES[int(m[5:]) - 1]
    return f"{name[:3] if short else name} {m[:4]}"


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


CSS = """
:root{color-scheme:light}*{box-sizing:border-box}
body{margin:0;background:#f4f5f7;color:#1c2430;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1080px;margin:auto;padding:24px 16px 48px}
h1{font-size:1.7rem;line-height:1.2;margin:0}h2{font-size:1.2rem;margin:36px 0 4px}h3{font-size:1.05rem;margin:0}
p{margin:4px 0 12px}.soft{color:#586273;font-size:.9rem}
.card{background:#fff;border:1px solid #dde1e7;border-radius:10px;padding:16px}
.top{margin-top:20px}.big{font-size:2.1rem;font-weight:700;line-height:1.2}.top p{margin:4px 0 0}
.scroll{overflow-x:auto;padding:0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;text-align:right;vertical-align:top;white-space:nowrap}
th{font-weight:600;font-size:.88rem}th:first-child,td:first-child{text-align:left}
tbody tr{border-top:1px solid #e8ebef}
.scroll th:first-child{position:sticky;left:0;background:#fff}
.sum{font-weight:700}tr.sum{border-top:2px solid #aab2be}
.over{color:#b3261e}td small{display:block;font-size:.76rem;line-height:1.3}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:16px}
.grid td,.grid th{padding:5px 0 0 6px;font-size:.86rem}.grid th:first-child,.grid td:first-child{padding-left:0}
.grid .b td{padding:3px 0 6px}.grid tbody tr.b{border:0}
.bar{position:relative;height:9px;background:#eef0f3}
.bar i{position:absolute;left:0;top:0;height:9px;background:#3b6ea8}.bar i.o{background:#c8473d}
.bar b{position:absolute;top:-3px;height:15px;width:2px;background:#1c2430}
.row{display:grid;grid-template-columns:5.2em 1fr 7em;gap:10px;align-items:center;padding:5px 0;font-variant-numeric:tabular-nums}
.row span:last-child{text-align:right}ul{padding-left:20px;margin:8px 0}
@media(max-width:480px){.scroll th,.scroll td{padding:8px 6px;font-size:.88rem}}
.warn{border-color:#c8473d}
"""


def bar(value, scale, budget=None):
    if value is None:
        return '<div class="bar"></div>'

    def width(n):
        return f"{max(ZERO, n) / scale * 100:.2f}%"
    parts = []
    base = value if budget is None else min(value, budget)
    if value > base:
        parts.append(f'<i class="o" style="width:{width(value)}"></i>')
    parts.append(f'<i style="width:{width(base)}"></i>')
    if budget is not None:
        parts.append(f'<b style="left:min({width(budget)},calc(100% - 2px))"></b>')
    return f'<div class="bar" aria-hidden="true">{"".join(parts)}</div>'


def compare(spent, budget):
    """Text and css class for the distance between spent and budget."""
    if budget is None:
        return "no budget set", "soft"
    if spent is None:
        return "not known", ""
    if spent > budget:
        return f"{show(spent - budget)} over", "over"
    return f"{show(budget - spent)} left", ""


def page(d):
    now, months, cats = d["now"], d["months"], d["cats"]
    spent, budget, over, today = d["spent"], d["budget"], d["over"], d["today"]
    done = months[:-1]
    h = []
    add = h.append
    day = f"{today.day} {month_name(now)}"

    def label(m, short=True):
        return month_name(m, short) + ("*" if m == now else "")

    add(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Spending by month and category</title><style>{CSS}</style></head><body><main>
<h1>Spending by month and category</h1>
<p class="soft">Up to {day}. All amounts are in pesos (DOP).</p>""")

    # Headline
    here = [c for c in cats if (now, c) in budget]
    known = [c for c in here if (now, c) in over]
    bad = sorted((c for c in known if over[now, c] > 0), key=lambda c: (-over[now, c], c))
    add(f'<section class="card top"><div>{month_name(now)} so far</div>'
        f'<div class="big">{show(spent[now, "all"])}</div>')
    if bad:
        add(f'<p><strong class="over">Over budget in {len(bad)} of '
            f'{plural(len(here), "budget")}:</strong> '
            + ", ".join(f"{escape(c)} by {show(over[now, c])}" for c in bad) + ".</p>")
    elif here and len(known) == len(here):
        add("<p><strong>No category is over budget so far.</strong></p>")
    elif not here:
        add("<p>No budgets are set for this month.</p>")
    if done:
        whole = [spent[m, "all"] for m in done]
        mean = None if None in whole else sum(whole, ZERO) / len(done)
        add(f'<p>An average finished month: {show(mean)}. '
            f'All {len(months)} months together: {show(spent["all", "all"])}.</p>')
    if d["gaps"]:
        add("<p><strong>Please check:</strong> nothing is recorded for "
            + ", ".join(f"{escape(c)} in {month_name(m)}" for m, c in d["gaps"])
            + ". It is shown as 0.00. If something is missing there, the real totals and averages are higher.</p>")
    add("</section>")

    # Current month
    add(f'<h2>{month_name(now)} against budget</h2>'
        f'<p class="soft">Budgets are for the whole month. The month is not finished.</p>'
        '<div class="card scroll"><table><thead><tr><th>Category</th><th>Spent</th>'
        '<th>Budget</th><th>Left or over</th></tr></thead><tbody>')
    for c in cats:
        b = budget.get((now, c))
        text, css = compare(spent[now, c], b)
        add(f'<tr><th>{escape(c)}</th><td>{show(spent[now, c])}</td>'
            f'<td>{"–" if b is None else show(b)}</td><td class="{css}">{text}</td></tr>')
    add("</tbody></table></div>")

    # Month x category
    add('<h2>Every month and category</h2>'
        '<p class="soft">Red shows how much is above the budget. * = month not finished.</p>'
        '<div class="card scroll"><table><thead><tr><th>Month</th>'
        + "".join(f"<th>{escape(c)}</th>" for c in cats)
        + '<th>All</th></tr></thead><tbody>')
    for m in reversed(months):
        tds = []
        for c in cats:
            o = over.get((m, c), ZERO)
            more = f'<small class="over">{show(o)} over</small>' if o > 0 else ""
            if (m, c) not in d["has"]:
                more = '<small class="soft">nothing recorded</small>'
            tds.append(f"<td>{show(spent[m, c])}{more}</td>")
        add(f'<tr><th>{label(m)}</th>{"".join(tds)}<td class="sum">{show(spent[m, "all"])}</td></tr>')
    add('<tr class="sum"><th>All months</th>'
        + "".join(f"<td>{show(spent['all', c])}</td>" for c in cats + ["all"])
        + "</tr></tbody></table></div>")

    # Totals chart
    scale = max([spent[m, "all"] or ZERO for m in months] + [Decimal(1)])
    add('<h2>Total for each month</h2><div class="card">')
    for m in months:
        add(f'<div class="row"><span>{label(m)}</span>{bar(spent[m, "all"], scale)}'
            f'<span>{show(spent[m, "all"])}</span></div>')
    add("</div>")

    # Categories
    values = [spent[m, c] or ZERO for m in months for c in cats] + list(budget.values())
    scale = max(values + [Decimal(1)])
    add('<h2>Each category against its budget</h2>'
        '<p class="soft">The black mark is the budget. Red is the part above it. '
        'All bars use the same scale.</p><div class="grid">')
    for c in cats:
        checked = [m for m in done if (m, c) in over]
        times = sum(over[m, c] > 0 for m in checked)
        if checked:
            line = f"Over budget in {times} of {plural(len(checked), 'finished month')} with a budget."
        elif any((m, c) in budget for m in months):
            line = "No finished month to compare with a budget yet."
        else:
            line = "No budget was ever set."
        if done:
            whole = [spent[m, c] for m in done]
            mean = None if None in whole else sum(whole, ZERO) / len(done)
            line += f" Average finished month: {show(mean)}."
        add(f'<section class="card"><h3>{escape(c)}</h3><p class="soft">{line}</p>'
            '<table><thead><tr><th>Month</th><th>Spent</th><th>Budget</th><th>Over</th></tr></thead><tbody>')
        for m in months:
            b, o = budget.get((m, c)), over.get((m, c))
            css = ' class="over"' if o else ""
            add(f'<tr><td>{label(m)}</td><td>{show(spent[m, c])}</td>'
                f'<td>{"–" if b is None else show(b)}</td>'
                f'<td{css}>{"–" if b is None else show(o)}</td></tr>'
                f'<tr class="b"><td colspan="4">{bar(spent[m, c], scale, b)}</td></tr>')
        add("</tbody></table></section>")
    add("</div>")

    if d["notes"]:
        add('<h2>Problems in the data</h2><div class="card warn"><ul>'
            + "".join(f"<li>{escape(n)}</li>" for n in d["notes"]) + "</ul></div>")
    add("""<h2>How the numbers are made</h2><ul class="soft">
<li>A corrected line replaces the old one, in the month and category of the corrected line. Deleted lines do not count.</li>
<li>A refund lowers the month and category in which the money came back, not the month of the purchase. So an amount can be below zero.</li>
<li>Dollars are changed to pesos with the rate of the month of the line.</li>
<li>“–” means no budget was set. That spending is in the totals, but it is never called over budget.</li>
<li>Averages use finished months only.</li>
<li>Numbers are rounded only when shown, so a sum can differ by 0.01 or so.</li>
</ul></main></body></html>""")
    return "\n".join(h) + "\n"


def main():
    p = argparse.ArgumentParser(description="Build the spending dashboard.")
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    d = calculate(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page(d), encoding="utf-8")
    (a.out / "facts.json").write_text(
        json.dumps(facts(d), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
