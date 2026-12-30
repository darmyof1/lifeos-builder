#!/usr/bin/env python3
"""Budget page. Usage: python3 make.py --data <data folder> --out <folder>"""
import argparse
import calendar
import csv
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path

ZERO = Decimal(0)
MONTHS = ("January February March April May June July August September "
          "October November December").split()


def cents(x):
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP) + ZERO  # + ZERO: no "-0.00"


def money(x):
    return "cannot be calculated" if x is None else f"{cents(x):,.2f}"


def month_name(m):
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}"


def join(words):
    words = [escape(w) for w in words]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def rows(folder, name):
    with open(folder / name, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def valid_lines(lines, problems):
    """Follow each chain of corrections; only its last line counts."""
    by_id = {r["id"]: r for r in lines}

    def root_of(r):
        depth, seen = 0, {r["id"]}
        while r["type"] in ("correction", "deleted"):
            r = by_id.get(r["refers_to"])
            if r is None or r["id"] in seen:
                return None, depth
            seen.add(r["id"])
            depth += 1
        return r["id"], depth

    chains = defaultdict(list)
    for pos, r in enumerate(lines):
        root, depth = root_of(r)
        if root is None:
            problems.append(f"Line {r['id']} changes a line that does not exist. It is not counted.")
            continue
        chains[root].append((r["recorded"], depth, pos, r))
    for root, chain in chains.items():
        last = max(chain, key=lambda c: c[:3])[3]
        if last["type"] != "deleted":
            # a corrected refund is still a refund
            yield last, (-1 if by_id[root]["type"] == "refund" else 1)


def load(folder):
    problems = []
    today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
    rates = {r["month"]: Decimal(r["usd_to_dop"]) for r in rows(folder, "rates.csv") if r["usd_to_dop"]}
    budget = {}
    for r in rows(folder, "budget.csv"):
        key = (r["month"], r["category"])
        if key in budget:
            problems.append(f"There are two budgets for {key[1]} in {month_name(key[0])}. The last one is used.")
        if r["amount_dop"]:
            budget[key] = Decimal(r["amount_dop"])
    spent = defaultdict(Decimal)   # (month, category) -> exact DOP, None if unknown
    items = defaultdict(Decimal)   # (month, category, item) -> exact DOP
    for r, sign in valid_lines(rows(folder, "purchases.csv"), problems):
        month, key = r["date"][:7], (r["date"][:7], r["category"])
        if r["date"] > today.isoformat():
            problems.append(f"Line {r['id']} has a date after today. It is not counted.")
            continue
        rate = Decimal(1) if r["currency"] == "DOP" else rates.get(month) if r["currency"] == "USD" else None
        if rate is None or not r["amount"]:
            problems.append(f"Line {r['id']} has no usable amount or exchange rate, so "
                            f"{r['category']} in {month_name(month)} cannot be calculated.")
            spent[key] = None
            continue
        value = sign * Decimal(r["amount"]) * rate
        items[(month, r["category"], r["item"])] += value
        if spent[key] is not None:
            spent[key] += value
    return today, budget, dict(spent), items, problems


CSS = """
:root{color-scheme:light}*{box-sizing:border-box}
body{margin:0;background:#f5f5f2;color:#1d2529;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.2rem;margin:0 0 6px}p{margin:6px 0}
section{background:#fff;border:1px solid #dcdeda;border-radius:8px;padding:18px;margin:16px 0}
.big{font-size:2.3rem;font-weight:700;line-height:1.15;margin:6px 0}.over{color:#a92a1b;font-weight:600}
.big.over{font-weight:700}.soft{color:#59646a;font-size:.92rem}
.row{padding:10px 0;border-top:1px solid #e8e9e5}.line{display:flex;justify-content:space-between;gap:12px;font-weight:600}
.bar{height:10px;background:#c0503f;border-radius:2px;margin:5px 0;min-width:2px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:.92rem}
th,td{text-align:right;padding:7px 8px;border-bottom:1px solid #e8e9e5;white-space:nowrap}
th:first-child,td:first-child{text-align:left}thead th{color:#59646a;font-weight:600}
tr.sum td{font-weight:700;border-top:2px solid #b9beb9}summary{cursor:pointer;padding:9px 0;font-weight:600}
ul{padding-left:20px;margin:6px 0}
"""


def build(folder):
    today, budget, spent, items, problems = load(folder)
    now = today.isoformat()[:7]
    facts = {}

    def note(measure, period, group, value):
        if value is not None:
            facts[(measure, period, group)] = float(cents(value))
        return money(value)

    def get_spent(m, c):
        return spent.get((m, c), ZERO)

    def over(m, c):
        """None when it cannot be calculated. Call only where a budget exists."""
        s = get_spent(m, c)
        if s is None:
            return None
        o = s - budget[m, c]
        return o if cents(o) > 0 else ZERO

    def total(values):
        values = list(values)
        return None if None in values else sum(values, ZERO)

    def budgeted(m):
        return sorted(c for mm, c in budget if mm == m)

    def ranked(m):
        return sorted(budgeted(m), key=lambda c: (-(over(m, c) or ZERO), c))

    def unbudgeted(m):
        return sorted(c for mm, c in spent if mm == m and (m, c) not in budget)

    months = sorted({m for m, _ in [*budget, *spent] if m <= now} | {now})
    done = [m for m in months if m < now]
    done_b = [m for m in done if budgeted(m)]
    days = calendar.monthrange(today.year, today.month)[1]
    day_name = f"{today.day} {month_name(now)}"
    out = []
    add = out.append

    # ---- this month
    add("<h1>Where you are over budget</h1>")
    add(f'<p class="soft">All amounts are in Dominican pesos (DOP). Data up to {day_name}.</p>')
    add(f"<section><h2>This month so far: {month_name(now)}</h2>")
    cats = ranked(now)
    hot = [c for c in cats if over(now, c)]
    unknown = [c for c in cats if over(now, c) is None]
    left = days - today.day
    if not cats:
        add("<p><b>No budget is set for this month</b>, so nothing can be over budget.</p>")
    else:
        t = total(over(now, c) for c in cats)
        if t is None:
            add('<p class="big">Total cannot be calculated</p>')
        elif hot:
            add(f'<p class="big over">{money(t)} over</p>')
        else:
            add('<p class="big">Not over budget</p>')
        if hot:
            add(f"<p>You are already over in <b>{join(hot)}</b>: "
                f"{len(hot)} of {plural(len(cats), 'category', 'categories')} with a budget.</p>")
        add(f'<p class="soft">The month is not finished: {today.day} of {days} days, '
            f"{plural(left, 'day', 'days')} left. The budgets are for the full month.</p>")
        top = max([over(now, c) for c in hot], default=ZERO)
        for c in hot:
            o = over(now, c)
            add(f'<div class="row"><div class="line"><span>{escape(c)}</span>'
                f'<span class="over">{note("over_budget", now, c, o)} over</span></div>'
                f'<div class="bar" style="width:{float(o / top * 100):.1f}%"></div>'
                f'<div class="soft">Spent {note("spent", now, c, get_spent(now, c))}, '
                f'budget {note("budget", now, c, budget[now, c])}.')
            best = min(((-v, i) for (m, cc, i), v in items.items() if (m, cc) == (now, c)), default=None)
            if best:
                add(f"Largest item: {escape(best[1])}, {money(-best[0])}.")
            add("</div></div>")
        for c in unknown:
            add(f'<div class="row">{escape(c)}: cannot be calculated. See the notes below.</div>')
        cool = [c for c in cats if c not in hot and c not in unknown]
        if cool:
            add('<div class="row"><b>Not over so far</b><ul>')
            for c in cool:
                note("over_budget", now, c, ZERO)
                add(f"<li>{escape(c)}: {money(budget[now, c] - get_spent(now, c))} left "
                    f'(spent {note("spent", now, c, get_spent(now, c))}, '
                    f'budget {note("budget", now, c, budget[now, c])})</li>')
            add("</ul></div>")
    if unbudgeted(now):
        add('<div class="row"><b>No budget set</b>, so it cannot be over or under<ul>')
        for c in unbudgeted(now):
            add(f'<li>{escape(c)}: spent {note("spent", now, c, get_spent(now, c))}</li>')
        add("</ul></div>")
    add("</section>")

    # ---- finished months by category
    if done_b:
        span = month_name(done_b[0]) if len(done_b) == 1 else f"{month_name(done_b[0])} to {month_name(done_b[-1])}"
        stats = []
        for c in sorted({c for m in done_b for c in budgeted(m)}):
            ms = [m for m in done_b if (m, c) in budget]
            stats.append((c, total(over(m, c) for m in ms), sum(1 for m in ms if over(m, c)), len(ms)))
        stats.sort(key=lambda s: (-(s[1] or ZERO), s[0]))
        grand = total(s[1] for s in stats)
        n = len(done_b)
        add(f"<section><h2>Finished months: {span}</h2>")
        add(f'<p class="big{" over" if grand else ""}">'
            + ("Total cannot be calculated" if grand is None else f"{money(grand)} over") + "</p>")
        add(f"<p>This is the total for {plural(n, 'finished month', 'finished months')}. This month is not in it.</p>")
        always = [s[0] for s in stats if s[2] == s[3] == n]
        if always and n > 1:
            add(f"<p><b>Over in every finished month: {join(always)}.</b> "
                "For these, the spending or the budget has to change.</p>")
        top = max((s[1] or ZERO for s in stats), default=ZERO)
        for c, o, k, of in stats:
            add(f'<div class="row"><div class="line"><span>{escape(c)}</span>'
                f'<span{" class=over" if o else ""}>{money(o)}{"" if o is None else " over"}</span></div>')
            if o:
                add(f'<div class="bar" style="width:{float(o / top * 100):.1f}%"></div>')
            add(f'<div class="soft">Over in {k} of {plural(of, "month", "months")} with a budget.</div></div>')
        add("</section>")

    # ---- month by category
    show = [m for m in reversed(months) if budgeted(m)]
    if show:
        cols = sorted({c for m in show for c in budgeted(m) + unbudgeted(m)})
        add("<section><h2>How much over, month by month</h2>")
        add('<p class="soft">0.00 means not over budget. "No budget" means no budget was set.</p>')
        add('<div class="scroll"><table><thead><tr><th>Month</th><th>Total over</th>'
            + "".join(f"<th>{escape(c)}</th>" for c in cols) + "</tr></thead><tbody>")
        for m in show:
            t = total(over(m, c) for c in budgeted(m))
            add(f"<tr><td>{month_name(m)}{' (so far)' if m == now else ''}</td><td><b>{money(t)}</b></td>")
            for c in cols:
                if (m, c) in budget:
                    o = over(m, c)
                    add(f'<td{" class=over" if o else ""}>{note("over_budget", m, c, o)}</td>')
                else:
                    add('<td class="soft">no budget</td>')
            add("</tr>")
        add("</tbody></table></div>")
        empty = [(m, c) for m in done for c in budgeted(m) if (m, c) not in spent]
        if empty:
            add("<p><b>Please check:</b> there is a budget but no purchase that counts for "
                + join([f"{c} in {month_name(m)}" for m, c in empty])
                + ". It counts as 0.00 spent. If purchases are missing, the real amount is higher.</p>")
        add("</section>")

    # ---- detail
    add("<section><h2>Spent and budget for each month</h2><p class=\"soft\">Tap a month to open it.</p>")
    for m in reversed(months):
        add(f"<details><summary>{month_name(m)}{' (so far, not finished)' if m == now else ''}</summary>"
            '<div class="scroll"><table><thead><tr><th>Category</th><th>Spent</th><th>Budget</th><th>Over</th>'
            "</tr></thead><tbody>")
        for c in ranked(m):
            o = over(m, c)
            add(f'<tr><td>{escape(c)}</td><td>{note("spent", m, c, get_spent(m, c))}</td>'
                f'<td>{note("budget", m, c, budget[m, c])}</td>'
                f'<td{" class=over" if o else ""}>{note("over_budget", m, c, o)}</td></tr>')
        for c in unbudgeted(m):
            add(f'<tr><td>{escape(c)}</td><td>{note("spent", m, c, get_spent(m, c))}</td>'
                '<td class="soft">no budget</td><td class="soft">no budget</td></tr>')
        everything = total(v for (mm, _), v in spent.items() if mm == m)
        t = total(over(m, c) for c in budgeted(m)) if budgeted(m) else None
        add(f'<tr class="sum"><td>All</td><td>{note("spent", m, "all", everything)}</td><td></td>'
            f'<td>{money(t) if budgeted(m) else "no budget"}</td></tr></tbody></table></div></details>')
    add("</section>")

    # ---- notes
    add("<section><h2>How this is calculated</h2><ul>")
    add("<li>Over budget is what you spent minus the budget. It is 0.00 when you spent less.</li>")
    add("<li>A total over budget adds only the categories that are over. "
        "Money left in one category does not pay for another.</li>")
    add("<li>Corrections replace the old line, and deleted lines do not count. "
        "A corrected purchase stays in the month of the purchase.</li>")
    add("<li>A refund lowers the spending of the month when the money came back.</li>")
    add("<li>Dollars are changed to pesos with the rate of the month of each line.</li>")
    add("<li>Amounts are rounded only at the end, so a total can differ by a few cents from its parts.</li>")
    for p in problems:
        add(f"<li><b>Problem in the data:</b> {escape(p)}</li>")
    add("</ul></section>")

    page = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Where you are over budget</title><style>{CSS}</style></head><body><main>\n"
            + "\n".join(out) + "\n</main></body></html>\n")
    listing = [{"measure": k[0], "period": k[1], "group": k[2], "value": v} for k, v in sorted(facts.items())]
    return page, listing


def main():
    ap = argparse.ArgumentParser(description="Make the budget page.")
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    page, listing = build(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page, encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(listing, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
