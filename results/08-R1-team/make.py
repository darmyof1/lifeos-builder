#!/usr/bin/env python3
"""Spending dashboard. Usage: make.py --data <data folder> --out <folder>"""
import argparse
import csv
import html
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

NAMES = ("January February March April May June July August September "
         "October November December").split()
CENT = Decimal("0.01")
ZERO = Decimal(0)
esc = html.escape


# ---------- small helpers ----------
def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k}
                for row in csv.DictReader(f)]


def number(text):
    try:
        d = Decimal(text)
        return d if d.is_finite() else None
    except InvalidOperation:
        return None


def r2(d):
    return d.quantize(CENT, ROUND_HALF_UP) + ZERO  # + ZERO turns -0.00 into 0.00


def money(d):
    return "not known" if d is None else f"{r2(d):,.2f}"


def signed(d):
    return ("+" if r2(d) > 0 else "") + money(d)


def month_name(m):
    return f"{NAMES[int(m[5:7]) - 1]} {m[:4]}"


def day_name(d):
    return f"{int(d[8:10])} {month_name(d[:7])}"


def month_range(first, last):
    y, m = int(first[:4]), int(first[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def add(values):
    """Sum; not known if any part is not known."""
    values = list(values)
    return None if any(v is None for v in values) else sum(values, ZERO)


def join(parts):
    parts = list(parts)
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# ---------- reading the money ----------
class Book:
    def __init__(self, folder):
        folder = Path(folder)
        self.warnings = []
        self.today = (folder / "today.txt").read_text(encoding="utf-8-sig").strip()
        self.now = self.today[:7]
        self.rates = {r["month"]: number(r["usd_to_dop"]) for r in read_csv(folder / "rates.csv")}
        self.load_lines(read_csv(folder / "purchases.csv"))
        self.load_budget(read_csv(folder / "budget.csv"))
        self.total_up()

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def load_lines(self, rows):
        late = [r for r in rows if r["recorded"] > self.today]
        if late:
            self.warn(f"{len(late)} purchase line(s) recorded after today are not counted.")
        rows = [r for r in rows if r["recorded"] <= self.today]
        self.lines = {}
        for i, r in enumerate(rows):
            r["order"] = (r["recorded"], i)
            r["category"] = r["category"] or "no category"
            if r["id"] in self.lines:
                self.warn(f"The id {r['id']} is used twice. The last line is counted.")
            self.lines[r["id"]] = r

        # Only corrections and deletions replace a line. A refund stands on its own.
        self.root = {}
        for key in self.lines:
            seen, at = set(), key
            while self.lines[at]["type"] in ("correction", "deleted"):
                seen.add(at)
                target = self.lines[at]["refers_to"]
                if target not in self.lines or target in seen:
                    self.warn(f"Line {at} changes line {target or '(blank)'}, which cannot be found.")
                    break
                at = target
            self.root[key] = at
        groups, replaced = defaultdict(list), set()
        for key, r in self.lines.items():
            groups[self.root[key]].append(key)
            if r["type"] in ("correction", "deleted"):
                replaced.add(r["refers_to"])
        self.live, self.final, self.end = [], {}, {}
        for root, keys in groups.items():
            ends = [k for k in keys if k not in replaced]
            if not ends:
                self.warn(f"Line {root} and its corrections refer to each other. They are not counted.")
                continue
            if len(ends) > 1:
                self.warn(f"Line {root} was changed in more than one way. The last recorded change is counted.")
            last = self.lines[max(ends, key=lambda k: self.lines[k]["order"])]
            self.end[root] = last
            if last["type"] == "deleted":
                continue
            if last["date"] > self.today:
                self.warn(f"Line {last['id']} has a date after today. It is not counted.")
                continue
            self.live.append(last)
            self.final[root] = last

    def value(self, r):
        """Value in DOP with sign, or None when it cannot be known."""
        amount = number(r["amount"])
        if amount is None:
            self.warn(f"Line {r['id']} has no readable amount. Totals that need it are not known.")
            return None
        if r["currency"] == "USD":
            rate = self.rates.get(r["date"][:7])
            if rate is None:
                self.warn(f"There is no dollar rate for {month_name(r['date'][:7])}. "
                          "Totals that need it are not known.")
                return None
            amount *= rate
        elif r["currency"] != "DOP":
            self.warn(f"Line {r['id']} has an unknown currency. Totals that need it are not known.")
            return None
        # A correction of a refund is still a refund.
        return -amount if self.lines[self.root[r["id"]]]["type"] == "refund" else amount

    def load_budget(self, rows):
        self.budget = {}
        for r in rows:
            if r["month"] > self.now:
                continue
            key, amount = (r["month"], r["category"]), number(r["amount_dop"])
            if amount is None:
                self.warn(f"The budget for {r['category']} in {month_name(r['month'])} cannot be read.")
                continue
            if key in self.budget:
                self.warn(f"{r['category']} has two budgets in {month_name(r['month'])}. The last one is used.")
            self.budget[key] = amount

    def total_up(self):
        parts = defaultdict(list)
        for r in self.live:
            parts[r["date"][:7], r["category"]].append(self.value(r))
        keys = set(parts) | set(self.budget)
        self.months = month_range(min([m for m, _ in keys] + [self.now]), self.now)
        self.has_lines = set(parts)
        cats = {c for _, c in keys}
        self.spent = {(m, c): add(parts.get((m, c), [])) for m in self.months for c in cats}
        for c in cats:
            self.spent["all", c] = add(self.spent[m, c] for m in self.months)
        for m in self.months + ["all"]:
            self.spent[m, "all"] = add(self.spent[m, c] for c in cats)
        # Biggest category first.
        self.cats = sorted(cats, key=lambda c: (-(self.spent["all", c] or ZERO), c))
        self.over = {k: max(self.spent[k] - b, ZERO)
                     for k, b in self.budget.items() if self.spent[k] is not None}

    def over_list(self, m):
        found = [(self.over[m, c], c) for c in self.cats if self.over.get((m, c), ZERO) > 0]
        return sorted(found, key=lambda x: (-x[0], x[1]))

    def compare(self, m):
        """Spent, budget for the categories that have a budget."""
        cats = [c for c in self.cats if (m, c) in self.budget]
        if not cats:
            return None
        return add(self.spent[m, c] for c in cats), sum((self.budget[m, c] for c in cats), ZERO)

    def old_refunds(self, m):
        out = []
        for r in self.live:
            source = self.lines[self.root[r["id"]]]
            if source["type"] != "refund" or r["date"][:7] != m:
                continue
            bought = self.final.get(self.root.get(source["refers_to"]))
            if bought is None:
                self.warn(f"Refund {r['id']} belongs to a purchase that is not counted. The refund still counts.")
            elif bought["date"][:7] < m and self.value(r) is not None:
                out.append((r, -self.value(r), bought["date"][:7]))
        return out

    def late_changes(self):
        """One entry for each line that was changed after a month it touches was over:
        (line before the first late change, its value, line now or None, value now, day recorded)."""
        out = []
        for root, r in self.end.items():
            first, newest = None, None
            while r["type"] in ("correction", "deleted") and r["refers_to"] in self.lines and r["id"] != root:
                old = self.lines[r["refers_to"]]
                months = [x["date"][:7] for x in (old, r) if x["type"] != "deleted"]
                if months and r["recorded"][:7] > min(months):
                    first, newest = old, newest or r
                r = old
            if first is None or first["type"] == "deleted":
                continue
            now = self.final.get(root)
            was_value, now_value = self.value(first), self.value(now) if now else ZERO
            if now and (first["date"][:7], first["category"], was_value) == (now["date"][:7], now["category"], now_value):
                continue
            out.append((first, was_value, now, now_value, newest))
        return sorted(out, key=lambda x: x[4]["order"], reverse=True)


# ---------- facts ----------
def make_facts(b):
    facts = []

    def put(measure, period, group, value):
        if value is not None:
            facts.append({"measure": measure, "period": period, "group": group, "value": float(r2(value))})

    for m in b.months + ["all"]:
        for c in b.cats + ["all"]:
            put("spent", m, c, b.spent[m, c])
    for m in b.months:
        for c in b.cats:
            if (m, c) in b.budget:
                put("budget", m, c, b.budget[m, c])
                put("over_budget", m, c, b.over.get((m, c)))
    for m in b.months:
        pair = b.compare(m)
        if pair:
            put("spent_in_categories_with_budget", m, "all", pair[0])
            put("budget_of_categories_with_budget", m, "all", pair[1])
    return facts


# ---------- page ----------
EMPTY = '<small class="empty">no purchases</small>'


CSS = """
*{box-sizing:border-box}body{margin:0;background:#f5f6f8;color:#1c2430;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
main{max-width:1060px;margin:0 auto;padding:16px}h1{font-size:1.5rem;margin:.3em 0}h2{font-size:1.2rem;margin:0 0 .5em}h3{font-size:1rem;margin:0 0 .4em;overflow-wrap:anywhere}
section{background:#fff;border:1px solid #dde1e7;border-radius:10px;padding:16px;margin:0 0 16px}
.big{font-size:2.1rem;font-weight:700;line-height:1.2}.note{color:#566070;font-size:.9rem}.over{color:#b3261e;font-weight:600}
.warn{border-color:#b3261e;border-width:2px}ul{margin:.4em 0;padding-left:1.2em}p{margin:.4em 0}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{padding:7px 9px;border-bottom:1px solid #e6e9ee;text-align:right;vertical-align:top;font-variant-numeric:tabular-nums;white-space:nowrap}
th{font-weight:600}th:first-child{text-align:left}thead th{border-bottom:2px solid #b9c0ca}
.grid th:first-child{position:sticky;left:0;background:#fff;border-right:1px solid #dde1e7}small{display:block}small.empty{color:#566070}.grid tfoot tr:first-child>*{border-top:2px solid #b9c0ca;font-weight:700}
.detail th,.detail td{white-space:normal}.detail th:first-child{overflow-wrap:anywhere}
details{border-top:1px solid #e6e9ee;padding:10px 0}summary{cursor:pointer;font-weight:600}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:22px}
.bar{display:grid;grid-template-columns:4.6em 1fr 6.2em;gap:8px;align-items:center;font-size:.85rem;margin:5px 0}.bar b{font-weight:400;text-align:right;font-variant-numeric:tabular-nums}
.track{position:relative;height:16px;background:#eef0f4}.fill{position:absolute;left:0;top:0;bottom:0;background:#3b6ea8}.fill.o{background:#c2473d}.fill.p{opacity:.55}
.mark{position:absolute;top:-3px;bottom:-3px;width:2px;background:#111}.key{display:inline-block;width:12px;height:12px;margin:0 4px 0 10px;vertical-align:-1px}
@media(max-width:600px){main{padding:8px}section{padding:12px}th,td{padding:6px 5px;font-size:.88rem}}
"""


def result_text(b, m, c):
    if (m, c) not in b.budget:
        return "no budget set"
    if b.spent[m, c] is None:
        return "not known"
    if (m, c) not in b.has_lines:
        return "no purchases" + (" so far" if m == b.now else "")
    running = m == b.now
    if b.over[m, c] > 0:
        return f'<span class="over">{"already over" if running else "over"} by {money(b.over[m, c])}</span>'
    return f'{money(b.budget[m, c] - b.spent[m, c])} left{" so far" if running else ""}'


def compare_text(b, m):
    pair = b.compare(m)
    if not pair:
        return "<p>No budget was set for this month.</p>"
    spent, budget = pair
    text = (f"<p>Categories with a budget, together: spent {money(spent)}, budget {money(budget)}")
    if spent is not None:
        gap = spent - budget
        text += (f' – <span class="over">over by {money(gap)}</span>' if gap > 0
                 else f" – {money(-gap)} left" + (" so far" if m == b.now else ""))
    without = [esc(c) for c in b.cats if (m, c) not in b.budget and (m, c) in b.has_lines]
    if without:
        text += f". Not in this comparison, because no budget was set: {join(without)}"
    return text + ".</p>"


def detail(b, m):
    rows = "".join(
        f"<tr><th>{esc(c)}</th><td>{money(b.spent[m, c])}</td>"
        f"<td>{money(b.budget[m, c]) if (m, c) in b.budget else '–'}</td><td>{result_text(b, m, c)}</td></tr>"
        for c in b.cats)
    notes = ""
    for r, back, bought in b.old_refunds(m):
        cell = b.spent[m, r["category"]]
        without = f" Without it, {esc(r['category'])} would be {money(cell + back)}." if cell is not None else ""
        notes += (f"<li>{esc(r['category'])}: {money(back)} came back for “{esc(r['item'])}”, "
                  f"bought in {month_name(bought)}.{without}</li>")
    notes = f"<p>Refunds for earlier months, already taken off above:</p><ul>{notes}</ul>" if notes else ""
    return (f'<table class="detail"><thead><tr><th>Category</th><th>Spent</th><th>Budget</th><th>Result</th></tr></thead>'
            f"<tbody>{rows}<tr><th>All categories</th><td><strong>{money(b.spent[m, 'all'])}</strong></td><td></td><td></td></tr>"
            f"</tbody></table>{compare_text(b, m)}{notes}")


def headline(b):
    over = b.over_list(b.now)
    out = (f"<section><h2>{month_name(b.now)} so far</h2>"
           f'<div class="big">{money(b.spent[b.now, "all"])} DOP</div>'
           f"<p>Spent up to {day_name(b.today)}. The month is not finished.</p>")
    if over:
        items = "".join(f'<li>{esc(c)}: <span class="over">over by {money(v)}</span> '
                        f"(budget {money(b.budget[b.now, c])})</li>" for v, c in over)
        out += f"<p><strong>Already over the budget for the full month:</strong></p><ul>{items}</ul>"
    elif any(m == b.now for m, _ in b.over):
        out += "<p>No category with a known total is over its budget for the month.</p>"
    out += compare_text(b, b.now)
    done = [p for p in (b.compare(m) for m in b.months[:-1]) if p and p[0] is not None]
    if done:
        out += (f"<p>Finished months in which spending was above the budget (categories with a budget, together): "
                f"{sum(s > limit for s, limit in done)} of {len(done)}.</p>")
    totals = [b.spent["all", c] for c in b.cats]
    if totals and None not in totals and totals[0] > 0 and len(b.months) > 1:
        out += (f"<p>Biggest category since {month_name(b.months[0])}: {esc(b.cats[0])}, {money(totals[0])} "
                f"of {money(b.spent['all', 'all'])}.</p>")
    return out + "</section>"


def grid(b):
    def cell(m, c):
        flag = b.over.get((m, c), ZERO) > 0
        note = '<small class="over">▲ over</small>' if flag else "" if (m, c) in b.has_lines else EMPTY
        return f"<td>{money(b.spent[m, c])}{note}</td>"

    head = "".join(f"<th>{esc(c)}</th>" for c in b.cats)
    rows = ""
    for m in reversed(b.months):
        label = month_name(m) + (f"<small>to day {int(b.today[8:10])}</small>" if m == b.now else "")
        rows += (f"<tr><th>{label}</th><td><strong>{money(b.spent[m, 'all'])}</strong></td>"
                 + "".join(cell(m, c) for c in b.cats) + "</tr>")
    foot = f"<tr><th>All months<small>to date</small></th><td>{money(b.spent['all', 'all'])}</td>"
    foot += "".join(f"<td>{money(b.spent['all', c])}</td>" for c in b.cats) + "</tr>"
    foot += "<tr><th>Finished months<br>over budget</th><td></td>"
    for c in b.cats:
        known = [v for (m, k), v in b.over.items() if k == c and m < b.now]
        foot += f"<td>{sum(v > 0 for v in known)} of {len(known)}</td>" if known else "<td>–</td>"
    foot += "</tr>"
    return (f'<section><h2>Spending by month and category</h2><p class="note">In DOP. “▲ over” means above the budget '
            f"of that month. All months includes the unfinished {month_name(b.now)}. On a phone, slide the table sideways.</p>"
            f'<div class="scroll"><table class="grid"><thead><tr><th>Month</th><th>All</th>{head}</tr></thead>'
            f"<tbody>{rows}</tbody><tfoot>{foot}</tfoot></table></div></section>")


def charts(b):
    sizes = [b.spent[m, c] for m in b.months for c in b.cats if b.spent[m, c] is not None] + list(b.budget.values())
    top = max(sizes + [ZERO]) or Decimal(1)
    pct = lambda v: f"{max(v, ZERO) * 100 / top:.2f}%"
    out = ""
    for c in b.cats:
        bars = ""
        for m in reversed(b.months):
            v, limit = b.spent[m, c], b.budget.get((m, c))
            kind = (" o" if b.over.get((m, c), ZERO) > 0 else "") + (" p" if m == b.now else "")
            fill = f'<span class="fill{kind}" style="width:{pct(v)}"></span>' if v is not None else ""
            mark = f'<span class="mark" style="left:calc({pct(limit)} - 1px)"></span>' if limit is not None else ""
            short = f"{NAMES[int(m[5:7]) - 1][:3]} {m[:4]}" + ("*" if m == b.now else "")
            bars += f'<div class="bar"><span>{short}</span><span class="track">{fill}{mark}</span><b>{money(v)}{"" if (m, c) in b.has_lines else EMPTY}</b></div>'
        out += f"<div><h3>{esc(c)}</h3>{bars}</div>"
    return ('<section><h2>Each category over time</h2><p class="note">All bars use the same scale, in DOP.'
            '<br><span class="key" style="background:#3b6ea8;margin-left:0"></span>not over budget, or no budget'
            '<span class="key" style="background:#c2473d"></span>over budget'
            '<span class="key" style="background:#111;width:2px"></span>budget'
            f"<br>* paler bar: {month_name(b.now)}, only to day {int(b.today[8:10])}</p>"
            f'<div class="charts">{out}</div></section>')


def late(b):
    items = ""
    for old, was, new, now, newest in b.late_changes():
        place = f"{esc(old['category'])}, {month_name(old['date'][:7])}"
        if new is None:
            text = f"no longer counted, it was {money(was)}"
        elif (new["date"][:7], new["category"]) != (old["date"][:7], old["category"]):
            text = f"was {money(was)}, now {money(now)} in {esc(new['category'])}, {month_name(new['date'][:7])}"
        else:
            text = f"was {money(was)}, now {money(now)}"
            if was is not None and now is not None:
                text += f" (change {signed(now - was)})"
        items += f"<li>{place}, “{esc(old['item'])}”: {text}. Recorded {day_name(newest['recorded'])}.</li>"
    if not items:
        return ""
    return ('<section><h2>Changes to finished months</h2><p class="note">These lines were corrected or removed after a '
            f"month was over. In DOP. The totals above include the changes.</p><ul>{items}</ul></section>")


def make_page(b):
    months = "".join(
        f"<details{' open' if m == b.now else ''}><summary>{month_name(m)}{' so far' if m == b.now else ''}: "
        f"{money(b.spent[m, 'all'])}</summary>{detail(b, m)}</details>" for m in reversed(b.months))
    budgets = ('<section><h2>Budget by month</h2><p class="note">Open a month to see it. In DOP. A budget is for the full '
               f"month; {month_name(b.now)} is only up to day {int(b.today[8:10])}.</p>{months}</section>")
    body = [headline(b), grid(b), charts(b), budgets, late(b)]
    if b.warnings:
        body.insert(0, '<section class="warn"><h2>Please check the data</h2><ul>'
                    + "".join(f"<li>{esc(w)}</li>" for w in b.warnings) + "</ul></section>")
    empty = [f"{esc(c)} in {month_name(m)}" for m in b.months for c in b.cats if (m, c) not in b.has_lines]
    rules = ["All amounts are in Dominican pesos (DOP). Dollars are changed with the rate of the month of the line.",
             "Corrected lines use the newest correction. Deleted lines do not count.",
             "A refund lowers the month and category in which the money came back, not the month of the purchase.",
             "“No budget set” means there is no budget for that category and month. It does not mean a budget of zero.",
             f"“Today” is {day_name(b.today)}, the date given in the data.",
             "Totals are rounded only at the end, so parts can differ from a total by 0.01 or a little more."]
    if empty:
        shown = empty[:12] + ([f"{len(empty) - 12} more"] if len(empty) > 12 else [])
        rules.append(f"“No purchases” means that the data has no line that counts. If you did buy something, it is missing from the data: {join(shown)}.")
    body.append("<section><h2>How the numbers are made</h2><ul>" + "".join(f"<li>{r}</li>" for r in rules) + "</ul></section>")
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>My spending</title>'
            f"<style>{CSS}</style></head><body><main><h1>My spending by month and category</h1>\n"
            + "\n".join(x for x in body if x) + "\n</main></body></html>\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    b = Book(a.data)
    for m in b.months:
        b.old_refunds(m)  # collects warnings before the page is written
    b.late_changes()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(make_page(b), encoding="utf-8")
    (out / "facts.json").write_text(json.dumps(make_facts(b), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
