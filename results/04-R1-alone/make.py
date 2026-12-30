#!/usr/bin/env python3
"""Spending by month and category.

python3 make.py --data <data folder> --out <folder>
Writes index.html and facts.json. Standard library only, no clock, no internet.
"""
import argparse
import csv
import datetime as dt
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from pathlib import Path

MONTHS = ("January February March April May June July August September "
          "October November December").split()
CENT = Decimal("0.01")
ZERO = Decimal(0)


# ---------- reading ----------

def read_csv(folder, name):
    with open(folder / name, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k}
                for row in csv.DictReader(f)]


def number(text):
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def counted_lines(rows, notes):
    """Apply corrections and deletions. The newest entry about a purchase or
    refund decides. Returns (line, is_refund) pairs."""
    by_id = {r["id"]: r for r in rows}

    def root(row):
        seen = set()
        while row["type"] in ("correction", "deleted"):
            seen.add(row["id"])
            parent = by_id.get(row["refers_to"])
            if parent is None or parent["id"] in seen:
                notes.append(f"Line {row['id']} refers to a line that cannot be found "
                             f"({row['refers_to'] or 'empty'}).")
                break
            row = parent
        return row

    newest = {}
    order = sorted(enumerate(rows), key=lambda p: (p[1]["recorded"], p[0]))
    for _, row in order:
        if row["type"] not in ("purchase", "correction", "deleted", "refund"):
            notes.append(f"Line {row['id']} has the unknown type "
                         f"\"{row['type']}\" and is not counted.")
            continue
        first = root(row)
        newest[first["id"]] = (row, first["type"] == "refund")
    return [(r, back) for r, back in newest.values() if r["type"] != "deleted"]


def month_range(first, last):
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# ---------- the numbers ----------

class Numbers:
    def __init__(self, folder):
        self.notes = []
        self.today = dt.date.fromisoformat(
            (folder / "today.txt").read_text(encoding="utf-8-sig").strip())
        self.now = self.today.isoformat()[:7]
        self.rates = {r["month"]: number(r["usd_to_dop"])
                      for r in read_csv(folder, "rates.csv")}
        self.used_rates = set()

        self.lines = []  # (date, category, DOP amount or None)
        for row, back in counted_lines(read_csv(folder, "purchases.csv"), self.notes):
            value = self.to_dop(row)
            if value is not None and back:
                value = -value
            self.lines.append((row["date"], row["category"], value))
            if row["date"] > self.today.isoformat():
                self.notes.append(f"Line {row['id']} is dated after today "
                                  f"({row['date']}). It is counted.")

        self.budget = {}
        for r in read_csv(folder, "budget.csv"):
            key, value = (r["month"], r["category"]), number(r["amount_dop"])
            if value is None:
                self.notes.append(f"The budget for {r['category']} in {r['month']} cannot be read.")
                continue
            if key in self.budget:
                self.notes.append(f"There are two budgets for {r['category']} in "
                                  f"{r['month']}. The last one is used.")
            self.budget[key] = value

        used = [d[:7] for d, _, _ in self.lines]
        planned = [m for m, _ in self.budget if m <= self.now]
        self.months = month_range(min(used + planned + [self.now]),
                                  max(used + [self.now]))
        names = {c for _, c, _ in self.lines} | {
            c for m, c in self.budget if m in self.months}
        self.cats = sorted(names, key=lambda c: (self.spent(None, c) is None,
                                                 -(self.spent(None, c) or ZERO), c))

    def to_dop(self, row):
        amount = number(row["amount"])
        if amount is None:
            self.notes.append(f"Line {row['id']} has no readable amount.")
            return None
        if row["currency"] == "DOP":
            return amount
        month = row["date"][:7]
        if row["currency"] == "USD" and self.rates.get(month) is not None:
            self.used_rates.add(month)
            return amount * self.rates[month]
        self.notes.append(f"Line {row['id']} is in {row['currency'] or 'no currency'} and "
                          f"there is no rate for it in {month}.")
        return None

    def total(self, keep):
        """Exact sum, or None when one of the amounts is not known."""
        values = [v for d, c, v in self.lines if keep(d, c)]
        return None if None in values else sum(values, ZERO)

    def spent(self, month=None, cat=None):
        return self.total(lambda d, c: month in (None, d[:7]) and cat in (None, c))

    def over(self, month, cat):
        spent, budget = self.spent(month, cat), self.budget.get((month, cat))
        if spent is None or budget is None:
            return None
        return max(spent - budget, ZERO)

    def empty(self, month, cat):
        return not any(d[:7] == month and c == cat for d, c, _ in self.lines)

    def gaps(self):
        """Finished months with no line in a category that has lines in all
        the other finished months: perhaps something was not recorded."""
        done = [m for m in self.months if m < self.now]
        out = []
        for c in self.cats:
            none = [m for m in done if self.empty(m, c)]
            if len(none) == 1 and len(done) >= 4:
                out.append((none[0], c))
        return sorted(out)

    def facts(self):
        out = []

        def add(measure, period, group, value):
            if value is not None:
                out.append({"measure": measure, "period": period, "group": group,
                            "value": float(cents(value))})
        for m in self.months + [None]:
            for c in self.cats + [None]:
                add("spent", m or "all", c or "all", self.spent(m, c))
        for m in self.months:
            for c in self.cats:
                add("budget", m, c, self.budget.get((m, c)))
                add("over_budget", m, c, self.over(m, c))
        return out


# ---------- writing ----------

def cents(value):
    value = value.quantize(CENT, ROUND_HALF_UP)
    return value if value else CENT * 0


def money(value):
    return "not known" if value is None else f"{cents(value):,.2f}"


def month_name(m):
    return f"{MONTHS[int(m[5:]) - 1]} {m[:4]}"


def day_name(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def join(parts):
    parts = list(parts)
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def count(n, one, many):
    return f"{n} {one if n == 1 else many}"


def label(c):
    return escape(c[:1].upper() + c[1:]) or "(no category)"


def summary(n):
    now = n.now
    word = MONTHS[int(now[5:]) - 1]
    out = []
    over = sorted(((n.over(now, c), c) for c in n.cats if n.over(now, c)),
                  key=lambda p: (-p[0], p[1]))
    if over:
        out.append("<strong>Over budget this month:</strong> " + join(
            f"{escape(c)} by {money(v)}" for v, c in over) + ".")
    elif any((now, c) in n.budget for c in n.cats):
        out.append("No category is known to be over its budget this month.")

    prev = (n.today.replace(day=1) - dt.timedelta(days=1)).isoformat()[:7]
    if prev in n.months:
        upto = f"{n.today.day:02d}"
        here = n.total(lambda d, c: d[:7] == now and d[8:] <= upto)
        then = n.total(lambda d, c: d[:7] == prev and d[8:] <= upto)
        if here is not None and then is not None:
            diff = here - then
            how = (f"{money(abs(diff))} {'more' if diff > 0 else 'less'} than"
                   if cents(diff) else "the same as")
            out.append(f"Up to day {n.today.day}, {word} is {how} "
                       f"{MONTHS[int(prev[5:]) - 1]} up to the same day ({money(then)}).")

    done = [m for m in n.months if m < now]
    judged = [(c, [n.over(m, c) for m in done if n.over(m, c) is not None]) for c in n.cats]
    judged = [(c, len([v for v in vs if v]), len(vs)) for c, vs in judged if vs]
    if judged:
        judged.sort(key=lambda j: (-Decimal(j[1]) / j[2], -j[1], j[0]))
        out.append("Finished months over budget: " + join(
            f"{escape(c)} {a} of {b}" for c, a, b in judged) + ".")
    for m, c in n.gaps():
        out.append(f"<strong>Please check:</strong> nothing is recorded for {escape(c)} in "
                   f"{month_name(m)}, but there are lines in every other finished month. "
                   "If something is missing, the totals are too low.")
    free = [c for c in n.cats
            if n.spent(None, c) and not any((m, c) in n.budget for m in n.months)]
    if free:
        out.append("No budget is set for " + join(
            f"{escape(c)} ({money(n.spent(None, c))} spent in all months)" for c in free) + ".")
    return "".join(f"<li>{s}</li>" for s in out)


def cell(n, m, c):
    text = money(n.spent(m, c))
    if n.over(m, c):
        return f'<td class="over">{text}<span class="mark"> over</span></td>'
    if n.empty(m, c):
        return f'<td>{text}<span class="mark quiet"> no records</span></td>'
    return f"<td>{text}</td>"


def budget_table(n, m, current):
    head = ("<th>Category</th><th>Spent</th><th>Budget</th><th>Over budget</th>"
            + ("<th>Left</th>" if current else ""))
    body = []
    for c in n.cats:
        spent, budget, over = n.spent(m, c), n.budget.get((m, c)), n.over(m, c)
        cells = f"<th>{label(c)}</th><td>{money(spent)}</td>"
        if budget is None:
            cells += f'<td colspan="{3 if current else 2}" class="quiet">no budget set</td>'
        else:
            cells += (f"<td>{money(budget)}</td>"
                      f'<td{" class=over" if over else ""}>{money(over)}</td>')
            if current:
                left = None if spent is None else max(budget - spent, ZERO)
                cells += f"<td>{money(left)}</td>"
        body.append(f"<tr>{cells}</tr>")
    body.append(f'<tr class="sum"><th>All</th><td>{money(n.spent(m))}</td>'
                f'<td colspan="{3 if current else 2}"></td></tr>')
    return (f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def grid(n):
    head = "".join(f"<th>{label(c)}</th>" for c in n.cats)
    body = []
    for m in n.months:
        cells = "".join(cell(n, m, c) for c in n.cats)
        so_far = ' <small>so far</small>' if m == n.now else ""
        body.append(f"<tr><th>{month_name(m)}{so_far}</th>"
                    f'<td class="tot">{money(n.spent(m))}</td>{cells}</tr>')
    cells = "".join(f"<td>{money(n.spent(None, c))}</td>" for c in n.cats)
    body.append(f'<tr class="sum"><th>All months</th><td class="tot">{money(n.spent())}</td>'
                f"{cells}</tr>")
    return ('<div class="scroll" tabindex="0"><table class="grid"><thead><tr><th>Month</th>'
            f'<th>All</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def month_bars(n):
    top = max([n.spent(m) or ZERO for m in n.months] + [Decimal(1)])
    out = []
    for m in n.months:
        v = n.spent(m)
        width = max(v or ZERO, ZERO) / top * 100
        now = m == n.now
        out.append(f'<div class="row"><span>{month_name(m)}{" <small>so far</small>" if now else ""}'
                   f'</span><span class="track"><i class="{"now" if now else ""}" '
                   f'style="width:{width:.1f}%"></i></span><b>{money(v)}</b></div>')
    return "".join(out)


def panel(n, c, low, high):
    """Bars for one category; every panel has the same scale."""
    w, h, top, foot = 300, 130, 8, 18
    span = high - low
    step = Decimal(w) / len(n.months)

    def y(v):
        return top + (high - v) / span * (h - top - foot)
    skip = (len(n.months) + 11) // 12
    parts = []
    for i, m in enumerate(n.months):
        v, b, x = n.spent(m, c), n.budget.get((m, c)), i * step
        if v is not None:
            kind = "o" if n.over(m, c) else "s"
            faded = " f" if m == n.now else ""
            y1, y2 = y(max(v, ZERO)), y(min(v, ZERO))
            parts.append(f'<rect class="{kind}{faded}" x="{x + step * Decimal("0.18"):.1f}" '
                         f'y="{y1:.1f}" width="{step * Decimal("0.64"):.1f}" '
                         f'height="{y2 - y1:.1f}"><title>{month_name(m)}: {money(v)}</title></rect>')
        if b is not None:
            parts.append(f'<line class="b" x1="{x + step * Decimal("0.06"):.1f}" '
                         f'x2="{x + step * Decimal("0.94"):.1f}" y1="{y(b):.1f}" y2="{y(b):.1f}"/>')
        if i % skip == 0:
            parts.append(f'<text x="{x + step / 2:.1f}" y="{h - 4}">'
                         f'{MONTHS[int(m[5:]) - 1][:3]}</text>')
    zero = f"{y(ZERO):.1f}"
    return (f'<figure><figcaption><b>{label(c)}</b> <span>{money(n.spent(None, c))} in all'
            f'</span></figcaption><svg viewBox="0 0 {w} {h}" role="img" '
            f'aria-label="{label(c)} by month; the numbers are in the table above">'
            f'<line class="z" x1="0" x2="{w}" y1="{zero}" y2="{zero}"/>{"".join(parts)}</svg></figure>')


def panels(n):
    values = [n.spent(m, c) or ZERO for m in n.months for c in n.cats]
    values += [b for (m, _), b in n.budget.items() if m in n.months]
    low, high = min(values + [ZERO]), max(values + [ZERO])
    if high == low:
        high = low + 1
    return "".join(panel(n, c, low, high) for c in n.cats)


CSS = """
:root{color-scheme:light}*{box-sizing:border-box}
body{margin:0 auto;padding:24px 16px 48px;max-width:1000px;background:#fff;color:#1d2733;
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
h1{font-size:1.7rem;margin:0}h2{font-size:1.2rem;margin:40px 0 8px}p{margin:4px 0 10px}
small,.quiet,.sub{color:#5b6776}.sub{margin-bottom:24px}
.big{font-size:2.3rem;font-weight:700;line-height:1.2;margin:0;font-variant-numeric:tabular-nums}
.big small{font-size:1rem;font-weight:400}ul{padding-left:20px;margin:10px 0}li{margin:5px 0}
.scroll{overflow-x:auto}table{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%}
th,td{padding:7px 10px;text-align:right;white-space:nowrap;border-bottom:1px solid #e3e7ec}
th:first-child{text-align:left;padding-left:0;position:sticky;left:0;background:#fff}
thead th{font-size:.85rem;color:#5b6776;font-weight:600}tbody th{font-weight:500}
.sum th,.sum td{font-weight:700;border-bottom:0;border-top:2px solid #1d2733}.tot{font-weight:700}
.over{color:#a83a10;font-weight:600}.mark{display:block;font-size:.72rem;line-height:1}
.grid td{vertical-align:top}
.row{display:grid;grid-template-columns:155px 1fr 105px;gap:10px;align-items:center;margin:6px 0}
.row b{text-align:right;font-variant-numeric:tabular-nums}.track i{display:block;height:16px;background:#2f6690}
.track .now{opacity:.5}
.panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:22px 28px}
figure{margin:0;max-width:460px}figcaption{display:flex;justify-content:space-between}
figcaption span{color:#5b6776;font-size:.9rem}
svg{display:block;width:100%}.s{fill:#2f6690}.o{fill:#d0602b}.f{opacity:.5}
.b{stroke:#1d2733;stroke-width:2}.z{stroke:#aab3bd}text{font-size:10px;fill:#5b6776;text-anchor:middle}
.key{font-size:.9rem;color:#5b6776}.key i{display:inline-block;width:12px;height:12px;margin:0 4px 0 12px}
.key i:first-child{margin-left:0}
details{border-bottom:1px solid #e3e7ec;padding:8px 0}summary{cursor:pointer;font-weight:600;padding:4px 0}
.warn{border:1px solid #d0602b;padding:8px 14px;margin:16px 0}
@media(max-width:560px){.row{grid-template-columns:1fr auto}.track{grid-column:1/3;grid-row:2}
th,td{padding:7px 6px;font-size:.88rem}}
"""


def page(n):
    word = month_name(n.now)
    warn = ""
    if n.notes:
        items = "".join(f"<li>{escape(x)}</li>" for x in dict.fromkeys(n.notes))
        warn = (f'<div class="warn"><strong>Please check these records.</strong> A total that '
                f'needs a missing amount is shown as "not known".<ul>{items}</ul></div>')
    earlier = []
    for m in reversed([m for m in n.months if m != n.now]):
        hits = len([c for c in n.cats if n.over(m, c)])
        told = (count(hits, "category", "categories") + " over budget"
                if any((m, c) in n.budget for c in n.cats) else "no budget set")
        earlier.append(f"<details><summary>{month_name(m)}: {told}</summary>"
                       f"{budget_table(n, m, False)}</details>")
    rates = ""
    if n.used_rates:
        rates = "<li>Pesos for one US dollar: " + ", ".join(
            f"{month_name(m)} {n.rates[m]:,.2f}" for m in sorted(n.used_rates)) + ".</li>"
    past = f"<h2>Budget in the other months</h2>{''.join(earlier)}" if earlier else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Spending by month and category</title><style>{CSS}</style></head><body>
<h1>Spending by month and category</h1>
<p class="sub">All amounts are in pesos (DOP). Data up to {day_name(n.today)}.</p>
{warn}
<p>{word}, so far</p>
<p class="big">{money(n.spent(n.now))} <small>DOP spent</small></p>
<ul>{summary(n)}</ul>
<h2>{word} against the budget</h2>
<p class="quiet">The month is not finished. The budget is for the whole month.</p>
{budget_table(n, n.now, True)}
<h2>Total for each month</h2>
{month_bars(n)}
<h2>Each month and category</h2>
<p class="quiet">"Over" means above the budget of that month.</p>
{grid(n)}
<h2>How each category moves</h2>
<p class="key"><i style="background:#2f6690"></i>Spent <i style="background:#d0602b"></i>Spent,
over budget <i style="background:#1d2733;height:3px;vertical-align:middle"></i>Budget.
The lighter bar is the unfinished month. All charts have the same scale.</p>
<div class="panels">{panels(n)}</div>
{past}
<h2>How this is counted</h2>
<ul><li>A corrected line replaces the old one, and it counts in the month of its own date.
Deleted lines do not count. If a line was changed more than once, the newest change decides.</li>
<li>Money that came back is taken off in the month it came back, not in the month of the purchase.
A total can be below zero for this reason.</li>
<li>Dollar amounts use the rate of the month of the line.</li>{rates}
<li>Totals are added up first and rounded after, so a sum of rounded numbers can differ by a few cents.</li>
</ul></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description="Build the spending page.")
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    n = Numbers(args.data)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(page(n), encoding="utf-8")
    facts = ",\n".join(json.dumps(f, ensure_ascii=False) for f in n.facts())
    (args.out / "facts.json").write_text(f"[\n{facts}\n]\n", encoding="utf-8")


if __name__ == "__main__":
    main()
