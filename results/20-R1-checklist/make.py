#!/usr/bin/env python3
"""Spending dashboard: make.py --data <data folder> --out <folder>
Writes index.html and facts.json. Standard library only."""
import argparse
import calendar
import csv
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path

CENT = Decimal("0.01")
ZERO = Decimal(0)


# ---------- reading ----------

def read_csv(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k}
                for row in csv.DictReader(f)]


def current_lines(rows):
    """Apply corrections and deletions. Returns [(sign, line)] that count.

    Every line is followed back to the first line of its chain; the latest
    entry of the chain decides. A corrected refund stays a refund."""
    by_id = {}
    for r in rows:
        if r["id"] in by_id:
            raise SystemExit(f"purchases.csv: id {r['id']} is used twice")
        by_id[r["id"]] = r

    def root(r):
        seen = set()
        while r["type"] in ("correction", "deleted"):
            if r["id"] in seen or r["refers_to"] not in by_id:
                raise SystemExit(f"purchases.csv: line {r['id']} refers to no usable line")
            seen.add(r["id"])
            r = by_id[r["refers_to"]]
        return r

    chains = {}
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["recorded"], i))
    for i in order:
        r = rows[i]
        if r["type"] not in ("purchase", "correction", "deleted", "refund"):
            raise SystemExit(f"purchases.csv: unknown type in line {r['id']}")
        chains.setdefault(root(r)["id"], []).append(r)

    result = []
    for root_id, chain in chains.items():
        # A deletion that is itself deleted has no effect.
        undone = set()
        for r in reversed(chain):
            if (r["type"] == "deleted" and r["id"] not in undone
                    and by_id[r["refers_to"]]["type"] == "deleted"):
                undone.update((r["id"], r["refers_to"]))
        live = [r for r in chain if r["id"] not in undone]
        # The first line of a chain may stand later in the file than its fix.
        fixes = [r for r in live if r["id"] != root_id]
        last = fixes[-1] if fixes else by_id[root_id]
        if last["type"] != "deleted":
            result.append((-1 if by_id[root_id]["type"] == "refund" else 1, last))
    return result


def month_range(first, last):
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class Data:
    def __init__(self, folder):
        self.today = date.fromisoformat((folder / "today.txt").read_text("utf-8-sig").strip())
        today = self.today.isoformat()
        self.now = today[:7]
        rows = read_csv(folder / "purchases.csv")
        self.late = [r for r in rows if r["recorded"] > today]
        rows = [r for r in rows if r["recorded"] <= today]
        self.counts = {t: sum(r["type"] == t for r in rows)
                       for t in ("purchase", "correction", "deleted", "refund")}
        rates = {r["month"]: Decimal(r["usd_to_dop"])
                 for r in read_csv(folder / "rates.csv") if r["usd_to_dop"]}

        self.entries = []      # (day, category, DOP or None when not known)
        self.unknown = []      # lines that cannot be turned into DOP
        self.future = []
        for sign, r in current_lines(rows):
            if r["date"] > today:
                self.future.append(r)
                continue
            rate = {"DOP": Decimal(1), "USD": rates.get(r["date"][:7])}.get(r["currency"])
            value = None
            if rate is not None and r["amount"]:
                value = sign * Decimal(r["amount"]) * rate
            else:
                self.unknown.append(r)
            self.entries.append((r["date"], r["category"], value))
        if not self.entries:
            raise SystemExit("purchases.csv: no purchases to show")

        self.budget = {(r["month"], r["category"]): Decimal(r["amount_dop"])
                       for r in read_csv(folder / "budget.csv")
                       if r["amount_dop"] and r["month"] <= self.now}
        self.first_day = min(d for d, _, _ in self.entries)
        first = min([self.first_day[:7]] + [m for m, _ in self.budget])
        self.months = month_range(first, self.now)
        self.done = self.months[:-1]
        cats = {c for _, c, _ in self.entries} | {c for _, c in self.budget}
        self.cats = sorted(cats, key=lambda c: (-(self.spent(cat=c) or ZERO), c))

    def spent(self, month=None, cat=None, days=31):
        """Net spending in DOP; None when a needed exchange rate is missing."""
        total = ZERO
        for d, c, v in self.entries:
            if (month in (None, d[:7]) and cat in (None, c) and int(d[8:]) <= days):
                if v is None:
                    return None
                total += v
        return total

    def empty(self, cat=None):
        """Finished months without a single line (in one category)."""
        seen = {d[:7] for d, c, _ in self.entries if cat in (None, c)}
        return [m for m in self.done if m not in seen] if seen else []

    def over(self, month, cat):
        """Amount above budget; None without a budget or a known total."""
        b, s = self.budget.get((month, cat)), self.spent(month, cat)
        return None if b is None or s is None else max(s - b, ZERO)


# ---------- text helpers ----------

def rounded(v):
    return v.quantize(CENT, ROUND_HALF_UP) + ZERO   # + 0 removes "-0.00"


def money(v):
    return "not known" if v is None else f"{rounded(v):,.2f}"


def month_name(m, short=False):
    names = calendar.month_abbr if short else calendar.month_name
    return f"{names[int(m[5:])]} {m[2:4] if short else m[:4]}"


def day_name(d):
    return f"{d.day} {calendar.month_name[d.month]} {d.year}"


def join(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def mean(values):
    return None if not values or None in values else sum(values, ZERO) / len(values)


# ---------- page ----------

def chart(d, values, budgets, top, low, label):
    """Bars per month. Dark mark = budget. The unfinished month is pale."""
    step, height = 44, 110
    span = (top - low) or Decimal(1)
    y = lambda v: float((top - v) / span) * height + 6
    width = step * len(d.months)
    out = [f'<svg viewBox="0 0 {width} {height + 28}" style="min-width:{width * 0.9:.0f}px;max-width:{width * 1.3:.0f}px" '
           f'role="img" aria-label="{escape(label)}">']
    for i, m in enumerate(d.months):
        x, v = i * step, values[i]
        if v is None:
            out.append(f'<text x="{x + 22}" y="{y(ZERO) - 4:.1f}" class="ax">?</text>')
        else:
            a, b = sorted((y(v), y(ZERO)))
            over = budgets[i] is not None and v > budgets[i]
            cls = ("bar over" if over else "bar") + (" now" if m == d.now else "")
            out.append(f'<rect x="{x + 8}" y="{a:.1f}" width="28" height="{b - a:.1f}" class="{cls}"/>')
        if budgets[i] is not None:
            by = y(budgets[i])
            out.append(f'<line x1="{x + 3}" x2="{x + 41}" y1="{by:.1f}" y2="{by:.1f}" class="bud"/>')
        out.append(f'<text x="{x + 22}" y="{height + 22}" class="ax">{month_name(m, True)}</text>')
    zero = y(ZERO)
    out.append(f'<line x1="0" x2="{width}" y1="{zero:.1f}" y2="{zero:.1f}" class="base"/></svg>')
    return "".join(out)


def status(d, m, c):
    """Words for budget position in one month: (css class, text)."""
    if (m, c) not in d.budget:
        return "none", "no budget set"
    if m in d.empty(c):
        return "none", "nothing recorded"
    over, spent = d.over(m, c), d.spent(m, c)
    if over is None:
        return "none", "not known"
    if over > 0:
        return "bad", f"{money(over)} over"
    word = "left" if m == d.now else "under"
    return "ok", f"{money(d.budget[m, c] - spent)} {word}"


def top_section(d):
    now, day = d.now, d.today.day
    days = calendar.monthrange(d.today.year, d.today.month)[1]
    spent = d.spent(now)
    out = ['<section class="cards">']

    # 1. this month, compared only with the same days of finished months
    same = mean([d.spent(m, days=day) for m in d.done])
    text = f"DOP, day {day} of {days}."
    if same is not None and spent is not None:
        diff = spent - same
        text += (f" That is {money(abs(diff))} {'more' if diff > 0 else 'less'} than the average for "
                 f"days 1 to {day} of the {plural(len(d.done), 'finished month')} ({money(same)}).")
    out.append(f'<div class="card"><h2>{month_name(now)} so far</h2>'
               f'<p class="big">{money(spent)}</p><p>{text}</p></div>')

    # 2. over budget now
    have = [c for c in d.cats if (now, c) in d.budget]
    known = [c for c in have if d.over(now, c) is not None]
    bad = sorted((c for c in known if d.over(now, c) > 0), key=lambda c: (-d.over(now, c), c))
    if not have:
        big, text = "No budget", "No budget is set for this month."
    else:
        big = f"{len(bad)} of {len(have)}"
        text = "categories with a budget are already over it"
        text += (": " + join([f"{escape(c)} by {money(d.over(now, c))}" for c in bad]) if bad else "") + "."
        if len(known) < len(have):
            text += f" {len(have) - len(known)} cannot be judged: an amount is not known."
    out.append(f'<div class="card{" alert" if bad else ""}"><h2>Over budget now</h2>'
               f'<p class="big">{big}</p><p>{text}</p></div>')

    # 3. a usual month
    if d.done:
        avg = mean([d.spent(m) for m in d.done])
        text = f"DOP, average of {plural(len(d.done), 'finished month')}."
        if avg is not None:
            order = sorted(d.cats, key=lambda c: (-mean([d.spent(m, c) for m in d.done]), c))
            text += " Largest: " + join(
                [f"{escape(c)} ({money(mean([d.spent(m, c) for m in d.done]))})" for c in order[:2]]) + "."
        out.append(f'<div class="card"><h2>A usual full month</h2>'
                   f'<p class="big">{money(avg)}</p><p>{text}</p></div>')
    gaps = [f"{escape(c)} in {join([month_name(m) for m in d.empty(c)])}" for c in d.cats
            if 0 < len(d.empty(c)) < len(d.done) / 2]   # only categories that are used in most months
    warn = ""
    if gaps:
        warn = ('<p class="warn"><b>Please check:</b> nothing is recorded for ' + "; ".join(gaps)
                + ". It counts as 0.00 here. If purchases were not written down, the totals and averages are too low.</p>")
    return "".join(out) + "</section>" + warn


def now_section(d):
    m = d.now
    rows = []
    for c in sorted(d.cats, key=lambda c: (-(d.over(m, c) or ZERO), -(d.spent(m, c) or ZERO), c)):
        cls, text = status(d, m, c)
        b = money(d.budget[m, c]) if (m, c) in d.budget else "–"
        rows.append(f'<tr><th>{escape(c)}</th><td>{money(d.spent(m, c))}</td><td>{b}</td>'
                    f'<td class="{cls}">{text}</td></tr>')
    return (f'<section><h2>{month_name(m)} so far, against the budget of the full month</h2>'
            '<div class="scroll"><table><thead><tr><th>Category</th><th>Spent</th><th>Budget</th>'
            f'<th>Position</th></tr></thead><tbody>{"".join(rows)}</tbody>'
            f'<tfoot><tr><th>Total</th><td>{money(d.spent(m))}</td><td></td><td></td></tr></tfoot>'
            '</table></div></section>')


def matrix_section(d):
    head = "".join(f"<th>{escape(c)}</th>" for c in d.cats)
    rows = []
    for m in d.months:
        cells = []
        for c in d.cats:
            over = d.over(m, c)
            note = f"<small>{money(over)} over</small>" if over else ""
            if m in d.empty(c):
                note = "<small>nothing recorded</small>"
            cells.append(f'<td{" class=bad" if over else ""}>{money(d.spent(m, c))}{note}</td>')
        tag = "<small>so far</small>" if m == d.now else ""
        rows.append(f'<tr{" class=now" if tag else ""}><th>{month_name(m)}{tag}</th>'
                    f'<td class="sum">{money(d.spent(m))}</td>{"".join(cells)}</tr>')
    foot = "".join(f"<td>{money(d.spent(cat=c))}</td>" for c in d.cats)
    return ('<section><h2>Spent by month and category, in DOP</h2>'
            '<p>Red means over the budget of that category in that month.</p>'
            f'<div class="scroll"><table><thead><tr><th>Month</th><th>All</th>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody><tfoot><tr><th>Total<small>with {month_name(d.now)} so far'
            f'</small></th><td class="sum">{money(d.spent())}</td>{foot}</tr></tfoot></table></div></section>')


def charts_section(d):
    vals = {c: [d.spent(m, c) for m in d.months] for c in d.cats}
    buds = {c: [d.budget.get((m, c)) for m in d.months] for c in d.cats}
    flat = [v for c in d.cats for v in vals[c] + buds[c] if v is not None] + [ZERO]
    top, low = max(flat), min(flat)
    cards = []
    for c in d.cats:
        judged = [m for m in d.done if d.over(m, c) is not None]
        n = sum(d.over(m, c) > 0 for m in judged)
        text = []
        if d.done:
            text.append(f"Average {money(mean([d.spent(m, c) for m in d.done]))} in a finished month.")
        if judged:
            total = sum((d.over(m, c) for m in judged), ZERO)
            text.append(f"Over budget in <b>{n} of {plural(len(judged), 'finished month')}</b>"
                        + (f", by {money(total)} in total." if n else "."))
        elif not any(b is not None for b in buds[c]):
            text.append("<b>No budget set.</b>")
        if d.empty(c):
            text.append(f"Nothing recorded in {join([month_name(m) for m in d.empty(c)])}.")
        cards.append(f'<div class="card"><h3>{escape(c)}</h3><p>{" ".join(text)}</p><div class="scroll">'
                     + chart(d, vals[c], buds[c], top, low, f"{c}: spending per month; numbers are in the table above")
                     + "</div></div>")
    return ('<section><h2>Each category over time</h2><p class="key"><i class="k"></i> within budget or no budget '
            '<i class="k r"></i> over budget <i class="k p"></i> pale: month not finished <i class="k l"></i> budget. '
            f'All charts use the same scale; the highest point is {money(top)} DOP.</p>'
            f'<div class="cards">{"".join(cards)}</div></section>')


def budget_section(d):
    rows = []
    for m in reversed(d.months):
        for c in d.cats:
            cls, text = status(d, m, c)
            b = money(d.budget[m, c]) if (m, c) in d.budget else "–"
            tag = " (so far)" if m == d.now else ""
            rows.append(f'<tr><th>{month_name(m)}{tag}</th><td class="l">{escape(c)}</td>'
                        f'<td>{money(d.spent(m, c))}</td><td>{b}</td><td class="{cls}">{text}</td></tr>')
    return ('<section><details><summary>Every budget, month by month</summary><div class="scroll"><table><thead>'
            '<tr><th>Month</th><th class="l">Category</th><th>Spent</th><th>Budget</th><th>Position</th></tr>'
            f'</thead><tbody>{"".join(rows)}</tbody></table></div></details></section>')


def notes_section(d):
    n = d.counts
    notes = [
        "Everything is in Dominican pesos (DOP). Dollar amounts use the rate of the month of the line.",
        "Spent means purchases minus refunds. A refund counts in the month and category of the refund, "
        "not of the first purchase.",
        "Only the latest version of a corrected line counts. Deleted lines do not count. "
        f"Lines read: {plural(n['purchase'], 'purchase')}, {plural(n['correction'], 'correction')}, "
        f"{plural(n['deleted'], 'deletion')}, {plural(n['refund'], 'refund')}.",
        f"{month_name(d.now)} is not finished. It is not in any average or count of finished months.",
        "“No budget set” means that no budget exists. It does not mean a budget of zero.",
        f"The first purchase is from {day_name(date.fromisoformat(d.first_day))}. A purchase that was "
        "never written down is not here, and the data cannot show that it is missing.",
        "Totals are added from exact amounts and then rounded, so rounded parts can differ from a total by 0.01 or so.",
    ]
    if d.unknown:
        ids = ", ".join(escape(r["id"]) for r in d.unknown)
        notes.insert(0, f"<b>Some totals are “not known”.</b> These lines have no usable amount or exchange rate: {ids}.")
    skipped = d.late + d.future
    if skipped:
        notes.insert(0, "<b>Lines dated or recorded after today are left out:</b> "
                     + ", ".join(escape(r["id"]) for r in skipped) + ".")
    return ('<section class="notes"><h2>How the numbers are made</h2><ul>'
            + "".join(f"<li>{x}</li>" for x in notes) + "</ul></section>")


CSS = """
:root{color-scheme:light}*{box-sizing:border-box}
body{margin:0 auto;max-width:1080px;padding:20px 16px 40px;font:16px/1.45 system-ui,sans-serif;color:#1d2733;background:#f5f6f8}
h1{font-size:1.6rem;margin:0}h2{font-size:1.15rem;margin:0 0 6px}h3{font-size:1.05rem;margin:0}p{margin:4px 0 8px}
section{margin-top:28px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:14px}
.card{background:#fff;border:1px solid #d9dee5;border-radius:8px;padding:14px;min-width:0}
.card h2{font-size:1rem;color:#4c5a69}.big{font-size:1.9rem;font-weight:700;margin:0;line-height:1.2}
.alert .big,.bad{color:#b3261e}.ok{color:#1d6b43}.none{color:#5b6875}
.warn{background:#fff6dc;border:1px solid #e2c36b;border-radius:8px;padding:10px 14px;margin:14px 0 0}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;background:#fff;font-variant-numeric:tabular-nums}
th,td{padding:7px 10px;text-align:right;border-bottom:1px solid #e3e7ec;white-space:nowrap;vertical-align:top}
tr>th:first-child{text-align:left;position:sticky;left:0;background:#fff}th.l,td.l{text-align:left}
thead th{color:#4c5a69;font-size:.9rem}tfoot th,tfoot td,.sum{font-weight:700}tfoot th,tfoot td{border-top:2px solid #8793a0}
small{display:block;font-weight:400;font-size:.8rem}.now td,.now th:first-child{background:#eef3f9}
svg{display:block;width:100%;height:auto}.bar{fill:#4a7fb5}.bar.over{fill:#c5443b}.bar.now{fill-opacity:.45}
.bud{stroke:#1d2733;stroke-width:2.5}.base{stroke:#8793a0}.ax{font-size:10.5px;text-anchor:middle;fill:#4c5a69}
.k{display:inline-block;width:12px;height:12px;background:#4a7fb5;margin-left:8px}.k:first-child{margin-left:0}
.k.r{background:#c5443b}.k.p{opacity:.45}.k.l{height:3px;width:18px;background:#1d2733;vertical-align:middle}
summary{cursor:pointer;font-weight:600;padding:6px 0}.notes{font-size:.92rem;color:#3c4854}.notes ul{padding-left:20px}
"""


def page(d):
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>My spending</title><style>{CSS}</style></head><body>'
            f'<header><h1>My spending by month and category</h1><p>Up to {day_name(d.today)}. '
            'All amounts are in Dominican pesos (DOP).</p></header><main>'
            + "\n".join(f(d) for f in (top_section, now_section, matrix_section,
                                       charts_section, budget_section, notes_section))
            + "</main></body></html>\n")


def facts(d):
    out = []

    def add(measure, period, group, value):
        if value is not None:
            out.append({"measure": measure, "period": period, "group": group,
                        "value": float(rounded(value))})
    for m in d.months + [None]:
        for c in [None] + d.cats:
            add("spent", m or "all", c or "all", d.spent(m, c))
    for m in d.months:
        for c in d.cats:
            add("budget", m, c, d.budget.get((m, c)))
            add("over_budget", m, c, d.over(m, c))
    return out


def main():
    p = argparse.ArgumentParser(description="Build the spending dashboard")
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    d = Data(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page(d), encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(facts(d), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
