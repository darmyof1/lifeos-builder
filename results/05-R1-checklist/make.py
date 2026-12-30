#!/usr/bin/env python3
"""Spending dashboard: python3 make.py --data <data folder> --out <folder>"""
import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path

NAMES = ("January February March April May June July August September "
         "October November December").split()
CENT = Decimal("0.01")
ZERO = Decimal(0)


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def cents(x):
    return x.quantize(CENT, ROUND_HALF_UP) + ZERO  # + ZERO turns -0.00 into 0.00


def money(x):
    return "not known" if x is None else f"{cents(x):,.2f}"


def long_month(m):
    return f"{NAMES[int(m[5:7]) - 1]} {m[:4]}"


def short_month(m):
    return f"{NAMES[int(m[5:7]) - 1][:3]} {m[:4]}"


def next_month(m):
    y, n = int(m[:4]), int(m[5:7])
    return f"{y + n // 12:04d}-{n % 12 + 1:02d}"


def listing(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def total(values):
    """Sum, or None (not known) when one part is not known."""
    values = list(values)
    return None if None in values else sum(values, ZERO)


def valid_lines(lines, notes):
    """The lines that count, each with sign +1 (purchase) or -1 (refund)."""
    by_id = {}
    for r in lines:
        if r["id"] in by_id:
            notes.append(f"The id {r['id']} is there more than once. Only the first line counts.")
        else:
            by_id[r["id"]] = r

    def root(r):
        seen = set()
        while r["type"] in ("correction", "deleted") and r["id"] not in seen:
            seen.add(r["id"])
            if r["refers_to"] not in by_id:
                break
            r = by_id[r["refers_to"]]
        return r

    chains = defaultdict(list)
    for r in by_id.values():
        if r["type"] not in ("purchase", "refund", "correction", "deleted"):
            notes.append(f"Line {r['id']} has an unknown type and is not counted.")
            continue
        if r["type"] in ("correction", "deleted") and r["refers_to"] not in by_id:
            notes.append(f"Line {r['id']} refers to a line that is not in the data.")
        chains[root(r)["id"]].append(r)

    result = []
    for first, chain in chains.items():
        if any(r["type"] == "deleted" for r in chain):
            continue
        replaced = {r["refers_to"] for r in chain if r["type"] == "correction"}
        ends = [r for r in chain if r["id"] not in replaced]
        if not ends:
            notes.append(f"The corrections of line {first} go in a circle. It is not counted.")
            continue
        if len(ends) > 1:
            notes.append(f"Line {first} was corrected more than once. The newest correction counts.")
        last = max(enumerate(ends), key=lambda e: (e[1]["recorded"], e[0]))[1]
        result.append((last, -1 if by_id[first]["type"] == "refund" else 1))
    return result


def compute(data):
    notes = []
    today = (data / "today.txt").read_text(encoding="utf-8-sig").strip()
    now, day = today[:7], int(today[8:10])
    rates = {r["month"]: Decimal(r["usd_to_dop"]) for r in rows(data / "rates.csv") if r["usd_to_dop"]}
    budget = {(r["month"], r["category"]): Decimal(r["amount_dop"])
              for r in rows(data / "budget.csv") if r["amount_dop"] and r["month"] <= now}
    spent, early = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    unknown, unknown_early = set(), set()
    for r, sign in valid_lines(rows(data / "purchases.csv"), notes):
        if r["date"] > today:
            notes.append(f"Line {r['id']} has a date after today and is not counted.")
            continue
        month, cat = r["date"][:7], r["category"] or "no category"
        rate = Decimal(1) if r["currency"] == "DOP" else rates.get(month) if r["currency"] == "USD" else None
        spent[month, cat] += ZERO
        in_days = int(r["date"][8:10]) <= day
        if rate is None or not r["amount"]:
            what = "no amount" if not r["amount"] else f"no exchange rate for {r['currency'] or 'its currency'}"
            notes.append(f"Line {r['id']} ({cat}, {long_month(month)}) has {what}. "
                         "The totals that need it are shown as not known.")
            unknown.add((month, cat))
            if in_days:
                unknown_early.add(month)
            continue
        value = sign * Decimal(r["amount"]) * rate
        spent[month, cat] += value
        if in_days:
            early[month] += value
    recorded = set(spent)
    keys = recorded | set(budget)
    months, m = [], min([k[0] for k in keys] + [now])
    while m <= now:
        months.append(m)
        m = next_month(m)
    cats = {c for _, c in keys}
    cell = {(m, c): None if (m, c) in unknown else spent[m, c] for m in months for c in cats}
    by_cat = {c: total(cell[m, c] for m in months) for c in cats}
    cats = sorted(cats, key=lambda c: (by_cat[c] is None, -(by_cat[c] or 0), c))
    by_month = {m: total(cell[m, c] for c in cats) for m in months}
    over = {k: None if cell[k] is None else max(cell[k] - budget[k], ZERO) for k in budget}
    return dict(today=today, now=now, day=day, months=months, cats=cats, cell=cell,
                by_cat=by_cat, by_month=by_month, all=total(by_month.values()),
                budget=budget, over=over, notes=notes, recorded=recorded,
                early={m: None if m in unknown_early else early[m] for m in months})


def facts(d):
    out = []

    def add(measure, period, group, value):
        if value is not None:
            out.append({"measure": measure, "period": period, "group": group, "value": float(cents(value))})

    for m in d["months"]:
        for c in d["cats"]:
            add("spent", m, c, d["cell"][m, c])
            if (m, c) in d["budget"]:
                add("budget", m, c, d["budget"][m, c])
                add("over_budget", m, c, d["over"][m, c])
        add("spent", m, "all", d["by_month"][m])
    for c in d["cats"]:
        add("spent", "all", c, d["by_cat"][c])
    add("spent", "all", "all", d["all"])
    return out


CSS = """
:root{--ink:#1d2733;--soft:#5b6875;--line:#dde3e9;--bar:#4a7fb0;--over:#b93a2b}
*{box-sizing:border-box}
body{margin:0;background:#f4f6f8;color:var(--ink);font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1020px;margin:0 auto;padding:20px 14px 40px}
h1{font-size:1.6rem;margin:0}h2{font-size:1.2rem;margin:32px 0 4px}h3{margin:0;font-size:1.05rem}
p{margin:4px 0}.soft{color:var(--soft);font-size:.9rem}.bad{color:var(--over);font-weight:600}
.box{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px;min-width:0}
.top{display:grid;grid-template-columns:repeat(auto-fit,minmax(265px,1fr));gap:12px;margin-top:16px}
.top h2{margin:0;font-size:.95rem;color:var(--soft);font-weight:600}
.big{font-size:1.65rem;font-weight:700;line-height:1.25}.big small{font-size:.9rem;font-weight:400}
.top ul{margin:6px 0 0;padding:0;list-style:none}
.top li{display:flex;justify-content:space-between;gap:10px;border-top:1px solid var(--line);padding:3px 0}
.scroll{overflow-x:auto;padding:0;margin-top:10px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:7px 9px;text-align:right;white-space:nowrap;border-top:1px solid var(--line)}
thead th{border-top:0;color:var(--soft);font-size:.85rem}
th:first-child{text-align:left}.grid th:first-child{position:sticky;left:0;background:#fff}
.sum{font-weight:700}tr.now>*{background:#f7f1df!important}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,430px),1fr));gap:12px;margin-top:10px}
.row{border-top:1px solid var(--line);padding:6px 0}.row:first-of-type{margin-top:8px}
.words{display:flex;flex-wrap:wrap;justify-content:space-between;column-gap:12px;font-size:.92rem;font-variant-numeric:tabular-nums}
.track{position:relative;height:12px;margin:4px 0;background:#eef1f4}
.fill{height:100%;background:var(--bar)}.fill.over{background:var(--over)}
.fill.open{background-image:repeating-linear-gradient(45deg,#fff8 0 4px,transparent 4px 8px)}
.mark{position:absolute;top:-3px;bottom:-3px;width:3px;margin-left:-1px;background:var(--ink)}
ul.plain{margin:6px 0;padding-left:20px}
"""


def bar(value, top, over=False, is_open=False, mark=None):
    def pct(x):
        return f"{max(ZERO, min(Decimal(100), x * 100 / top)):.2f}%" if top > 0 else "0%"
    kind = "fill" + (" over" if over else "") + (" open" if is_open else "")
    tick = f'<div class="mark" style="left:{pct(mark)}"></div>' if mark is not None else ""
    return (f'<div class="track" aria-hidden="true"><div class="{kind}" '
            f'style="width:{pct(value or ZERO)}"></div>{tick}</div>')


def page(d):
    now, day, months, cats = d["now"], d["day"], d["months"], d["cats"]
    full = months[:-1]
    cell, budget, over = d["cell"], d["budget"], d["over"]
    span = f"{long_month(months[0])} to {day} {long_month(now)}"
    first_days = "the first day" if day == 1 else f"the first {day} days"
    H = []
    w = H.append

    def label(m):
        return short_month(m) + (" so far" if m == now else "")

    w(f'<h1>My spending</h1><p class="soft">{span}. All amounts are in Dominican pesos (DOP). '
      f'{long_month(now)} is not finished.</p><div class="top">')

    # Box 1: the current month, compared only over the same days
    w(f'<section class="box"><h2>{long_month(now)} so far (day 1 to {day})</h2>'
      f'<p class="big">{money(d["by_month"][now])} <small>DOP</small></p>')
    base = total(d["early"][m] for m in full)
    if full and base is not None and d["early"][now] is not None:
        mean = base / len(full)
        diff = d["early"][now] - mean
        word = "more" if diff >= 0 else "less"
        who = (f"the average for {first_days} of the {len(full)} earlier months"
               if len(full) > 1 else f"{first_days} of {long_month(full[0])}")
        w(f'<p>{money(abs(diff))} {word} than {who} ({money(mean)}).</p>')
    w("</section>")

    # Box 2: budgets of the current month
    here = [c for c in cats if (now, c) in budget]
    passed = sorted((c for c in here if over[now, c]), key=lambda c: (-over[now, c], c))
    w(f'<section class="box"><h2>Budgets already passed in {long_month(now)}</h2>')
    if here:
        w(f'<p class="big">{len(passed)} <small>of {len(here)} budgets</small></p><ul>')
        for c in passed:
            w(f'<li><span>{escape(c)}</span><span class="bad">over by {money(over[now, c])}</span></li>')
        for c in here:
            if c not in passed:
                left = "not known" if cell[now, c] is None else money(budget[now, c] - cell[now, c]) + " left"
                w(f'<li><span>{escape(c)}</span><span>{left}</span></li>')
        w("</ul>")
    else:
        w("<p>No budget was set for this month.</p>")
    none_set = [escape(c) for c in cats if (now, c) not in budget]
    if here and none_set:
        w(f'<p class="soft">No budget set: {listing(none_set)}.</p>')
    w("</section>")

    # Box 3: where the money goes
    w('<section class="box"><h2>Where the money goes, all months</h2>')
    if cats and d["all"] is not None and d["all"] > 0:
        w(f'<p class="big">{escape(cats[0])} <small>is the biggest category</small></p><ul>')
        for c in cats[:3]:
            w(f'<li><span>{escape(c)}</span><span>{money(d["by_cat"][c])} '
              f'({d["by_cat"][c] * 100 / d["all"]:.1f}%)</span></li>')
        w(f'<li class="sum"><span>all categories</span><span>{money(d["all"])}</span></li></ul>')
    else:
        w(f'<p>Total: {money(d["all"])}</p>')
    w("</section></div>")

    # Month totals
    top = max([v for v in d["by_month"].values() if v is not None] + [ZERO])
    w('<h2>Total for each month</h2>')
    if full:
        w(f'<p class="soft">{long_month(now)} (striped bar) has only {day} '
          f'{"day" if day == 1 else "days"}. To compare it fairly, use the numbers for {first_days}.</p>')
    w('<div class="box">')
    for m in months:
        w(f'<div class="row"><div class="words"><b>{label(m)}</b><span><b>{money(d["by_month"][m])}</b></span></div>'
          f'{bar(d["by_month"][m], top, is_open=m == now)}'
          + (f'<div class="soft">{first_days}: {money(d["early"][m])}</div>' if m != now else "") + "</div>")
    w("</div>")

    # Month x category
    w('<h2>Spent by month and category</h2><p class="soft">DOP. On a small screen, move the table sideways.</p>'
      '<div class="box scroll"><table class="grid"><thead><tr><th scope="col">Month</th>'
      + "".join(f'<th scope="col">{escape(c)}</th>' for c in cats) + '<th scope="col">Total</th></tr></thead><tbody>')
    for m in months:
        w(f'<tr{" class=now" if m == now else ""}><th scope="row">{label(m)}</th>'
          + "".join(f"<td>{money(cell[m, c])}</td>" for c in cats)
          + f'<td class="sum">{money(d["by_month"][m])}</td></tr>')
    w('<tr class="sum"><th scope="row">All months</th>'
      + "".join(f'<td>{money(d["by_cat"][c])}</td>' for c in cats) + f'<td>{money(d["all"])}</td></tr></tbody></table></div>')

    gaps = [f"{escape(c)} in {long_month(m)}" for m in months for c in cats if (m, c) not in d["recorded"]]
    if gaps:
        w(f'<p><b>No purchase in the data:</b> {listing(gaps)}. It is shown as 0.00. '
          'Please check that nothing was forgotten.</p>')

    # Category against budget
    w('<h2>Each category against its budget</h2><p class="soft">The dark mark is the budget. A red bar is over it. '
      'All bars use the same scale.</p><div class="cards">')
    top = max([v for v in cell.values() if v is not None] + list(budget.values()) + [ZERO])
    for c in cats:
        w(f'<section class="box"><h3>{escape(c)}</h3>')
        done = [m for m in full if over.get((m, c)) is not None]
        if done:
            n = sum(over[m, c] > 0 for m in done)
            w(f'<p class="soft">Over budget in {n} of {len(done)} full '
              f'{"month" if len(done) == 1 else "months"} with a budget.</p>')
        for m in months:
            k = (m, c)
            if k not in budget:
                text = "no budget set"
            elif over[k] is None:
                text = f"budget {money(budget[k])}"
            elif over[k] > 0:
                text = f'budget {money(budget[k])}, <span class="bad">over by {money(over[k])}</span>'
            else:
                text = f"budget {money(budget[k])}, not over"
            if k not in d["recorded"]:
                text += " (no purchase in the data)"
            w(f'<div class="row"><div class="words"><span>{label(m)}: <b>{money(cell[k])}</b></span><span>{text}</span></div>'
              f'{bar(cell[k], top, bool(over.get(k)), m == now, budget.get(k))}</div>')
        w("</section>")
    w("</div>")

    if d["notes"]:
        w('<h2>Please check</h2><ul class="plain">' + "".join(f"<li>{escape(n)}</li>" for n in d["notes"]) + "</ul>")
    w('<h2>How the numbers are made</h2><ul class="plain soft">'
      "<li>Spent is what is left after corrections, deleted lines and refunds.</li>"
      "<li>A refund counts in the month the money came back, not in the month of the purchase. "
      "So a category can be below zero in a month.</li>"
      "<li>Dollars are changed to pesos with the rate of the month of each purchase or refund.</li>"
      "<li>A month without a budget is shown as “no budget set”, not as zero.</li>"
      "<li>A day without a purchase counts as no spending. The data cannot show a purchase that was not written down.</li>"
      "<li>Sums use exact amounts and are rounded only when shown, so the last cent can differ.</li></ul>")
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>My spending</title>'
            f"<style>{CSS}</style></head><body><main>\n" + "\n".join(H) + "\n</main></body></html>\n")


def main():
    p = argparse.ArgumentParser(description="Make the spending dashboard.")
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    d = compute(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page(d), encoding="utf-8")
    (a.out / "facts.json").write_text(json.dumps(facts(d), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
