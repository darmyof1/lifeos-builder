#!/usr/bin/env python3
"""Budget page. Usage: python3 make.py --data <data folder> --out <folder>"""
import argparse
import calendar
import csv
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from pathlib import Path

ZERO = Decimal(0)
CENT = Decimal("0.01")


def rnd(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP) + ZERO


def money(x):
    return "unknown" if x is None else f"{rnd(x):,.2f}"


def number(text):
    try:
        value = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k}
                for r in csv.DictReader(f)]


def month_name(m):
    return f"{calendar.month_name[int(m[5:7])]} {m[:4]}"


def day_name(d):
    return f"{d.day} {calendar.month_name[d.month]} {d.year}"


def plural(n, word, many=None):
    return f"{n} {word if n == 1 else many or word + 's'}"


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ---------------------------------------------------------------- data
def effective_lines(purchases, warn):
    """Return (sign, line) for each line that counts."""
    by_id = {}
    for r in purchases:
        if r["id"] in by_id:
            warn.append(f"Line {r['id']} is in the file more than once. Only the first one counts.")
        else:
            by_id[r["id"]] = r

    out = set()           # lines that are replaced or deleted
    replaced_by = {}      # line -> the correction that replaces it
    for r in by_id.values():
        if r["type"] not in ("correction", "deleted"):
            continue
        target = r["refers_to"]
        if target not in by_id:
            warn.append(f"Line {r['id']} points to a line that does not exist ({target or 'empty'}).")
            continue
        if r["type"] == "correction":
            old = replaced_by.get(target)
            if old is not None:      # two corrections of one line: the later one wins
                loser, winner = sorted((old, r), key=lambda x: x["recorded"])
                out.add(loser["id"])
                replaced_by[target] = winner
                warn.append(f"Line {target} was corrected twice. The later correction counts.")
            else:
                replaced_by[target] = r
        out.add(target)
    for r in by_id.values():
        if r["type"] == "deleted" and r["refers_to"] in replaced_by:
            warn.append(f"Line {r['refers_to']} was both corrected and deleted. "
                        "The correction still counts.")

    def sign(r):          # a corrected refund is still a refund
        seen = set()
        while r["type"] == "correction" and r["refers_to"] in by_id and r["id"] not in seen:
            seen.add(r["id"])
            r = by_id[r["refers_to"]]
        return -1 if r["type"] == "refund" else 1

    result = []
    for r in by_id.values():
        if r["type"] not in ("purchase", "correction", "refund", "deleted"):
            warn.append(f"Line {r['id']} has an unknown type and is not counted.")
        elif r["type"] != "deleted" and r["id"] not in out:
            result.append((sign(r), r))
    return result


def load(folder):
    warn = []
    today = date.fromisoformat((folder / "today.txt").read_text(encoding="utf-8-sig").strip())
    now = today.isoformat()[:7]
    rates = {r["month"]: number(r["usd_to_dop"]) for r in rows(folder / "rates.csv")}

    budget = {}
    for r in rows(folder / "budget.csv"):
        key, value = (r["month"], r["category"]), number(r["amount_dop"])
        if value is None:
            warn.append(f"The budget for {key[1]} in {key[0]} is not a number. It is shown as not set.")
            continue
        if key in budget:
            warn.append(f"The budget for {key[1]} in {key[0]} is in the file twice. The last one is used.")
        if key[0] <= now:
            budget[key] = value

    spent, broken = defaultdict(lambda: ZERO), set()
    purchases = rows(folder / "purchases.csv")
    for sign, r in effective_lines(purchases, warn):
        if r["date"] > today.isoformat():
            warn.append(f"Line {r['id']} has a date after today and is not counted.")
            continue
        key = (r["date"][:7], r["category"])
        amount, rate = number(r["amount"]), None
        if r["currency"] == "DOP":
            rate = Decimal(1)
        elif r["currency"] == "USD":
            rate = rates.get(key[0])
        if amount is None or rate is None:
            broken.add(key)
            why = "amount" if amount is None else "exchange rate"
            warn.append(f"Line {r['id']} has no usable {why}, so spending for {key[1]} "
                        f"in {key[0]} is unknown.")
        else:
            spent[key] += sign * amount * rate
    counts = defaultdict(int)
    for r in purchases:
        counts[r["type"]] += 1
    return today, now, budget, spent, broken, counts, warn


# ---------------------------------------------------------------- page
CSS = """
:root{--ink:#1c2430;--soft:#5b6675;--line:#dde2e8;--red:#b3261e;--pale:#fdeceb;--bg:#f5f6f8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:860px;margin:0 auto;padding:20px 16px 48px}
h1{font-size:1.6rem;margin:0 0 4px}h2{font-size:1.2rem;margin:0 0 8px}h3{font-size:1rem;margin:18px 0 4px}
section{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px;margin:16px 0}
.soft{color:var(--soft);font-size:.92rem}p{margin:6px 0}
.big{font-size:1.3rem;line-height:1.35;font-weight:600}
.answer{border-left:6px solid var(--red)}.answer.ok{border-left-color:#3b7a57}
.over{color:var(--red);font-weight:600}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.95rem}
th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
th:first-child,td:first-child{text-align:left}th{color:var(--soft);font-weight:600}
td.hit{background:var(--pale)}tr.sum td{font-weight:600;border-top:2px solid var(--ink)}
.bar{margin:10px 0}.bar div.t{height:12px;background:#edf0f3;border-radius:3px}
.bar div.f{height:12px;background:var(--red);border-radius:3px}
.bar p{margin:0;display:flex;justify-content:space-between;gap:12px}
ul{padding-left:20px;margin:6px 0}summary{cursor:pointer;font-weight:600}
"""


def table(head, body, last_is_sum=False):
    h = "".join(f'<th scope="col">{escape(c)}</th>' for c in head)
    lines = []
    for i, row in enumerate(body):
        cells = []
        for c in row:
            text, hit = c if isinstance(c, tuple) else (c, False)
            cells.append(f'<td class="hit over">{escape(text)}</td>' if hit else f"<td>{escape(text)}</td>")
        cls = ' class="sum"' if last_is_sum and i == len(body) - 1 else ""
        lines.append(f"<tr{cls}>{''.join(cells)}</tr>")
    return (f'<div class="scroll"><table><thead><tr>{h}</tr></thead>'
            f"<tbody>{''.join(lines)}</tbody></table></div>")


def build(folder):
    today, now, budget, spent, broken, counts, warn = load(folder)
    keys = set(budget) | set(spent) | broken
    months = sorted({m for m, _ in keys})
    full = [m for m in months if m < now]
    cats = sorted({c for _, c in keys})
    budgeted = [c for c in cats if any((m, c) in budget for m in months)]

    def sp(m, c):
        return None if (m, c) in broken else spent.get((m, c), ZERO)

    def over(m, c):
        """None = no budget, or spending unknown."""
        if (m, c) not in budget or sp(m, c) is None:
            return None
        return max(sp(m, c) - budget[m, c], ZERO)

    def add(values):
        values = list(values)
        return None if None in values else sum(values, ZERO)

    def span(ms):
        return month_name(ms[0]) if len(ms) == 1 else f"{month_name(ms[0])} to {month_name(ms[-1])}"

    facts = []

    def fact(measure, period, group, value):
        if value is not None:
            facts.append({"measure": measure, "period": period, "group": group,
                          "value": float(rnd(value))})

    for m in months:
        for c in cats:
            if (m, c) in keys:
                fact("spent", m, c, sp(m, c))
                fact("budget", m, c, budget.get((m, c)))
                fact("over_budget", m, c, over(m, c))
        fact("spent", m, "all", add(sp(m, c) for c in cats))
    for c in cats:
        fact("spent", "all", c, add(sp(m, c) for m in months))
    fact("spent", "all", "all", add(sp(m, c) for m in months for c in cats))

    html = []
    # ---- the answer: this month
    left_days = calendar.monthrange(today.year, today.month)[1] - today.day
    days_text = f"{plural(left_days, 'day')} left" if left_days else "last day of the month"
    known = [c for c in cats if over(now, c) is not None]
    unknown_now = [c for c in cats if (now, c) in budget and over(now, c) is None]
    hits = sorted((c for c in known if over(now, c) > 0), key=lambda c: (-over(now, c), c))
    total_now = add(over(now, c) for c in hits)
    if hits:
        names = join(f'{escape(c)} by <span class="over">{money(over(now, c))} DOP</span>' for c in hits)
        big = f"You are over budget in {names}."
        if len(hits) > 1:
            big += f' Together: <span class="over">{money(total_now)} DOP</span>.'
        note = (f"That is {len(hits)} of {plural(len(known), 'budget')} for {month_name(now)}, "
                f"measured against the budget for the whole month. ")
    elif known:
        big = "You are not over budget in any category so far."
        note = f"Checked: {plural(len(known), 'budget')} for {month_name(now)}. "
    else:
        big, note = f"Nothing can be checked for {month_name(now)}: no usable budget.", ""
    if unknown_now:
        note += f"Not known: {escape(join(unknown_now))}. "
    html.append(f'<section class="answer{"" if hits else " ok"}"><h2>This month so far</h2>'
                f'<p class="big">{big}</p><p class="soft">{note}The month is not finished: '
                f"this is up to {day_name(today)}, {days_text}.</p></section>")

    # ---- the answer: finished months
    done = [(m, c) for m in full for c in budgeted if over(m, c) is not None]
    done_hits = [k for k in done if over(*k) > 0]
    per_cat = []
    for c in budgeted:
        cells = [m for m in full if over(m, c) is not None]
        if cells:
            bad = [m for m in cells if over(m, c) > 0]
            worst = max(bad, key=lambda m: over(m, c)) if bad else None
            per_cat.append((c, len(cells), len(bad), add(over(m, c) for m in bad), worst))
    per_cat.sort(key=lambda r: (-r[3], r[0]))
    total_over = add(over(*k) for k in done_hits)
    if done:
        b, s = add(budget[k] for k in done), add(sp(*k) for k in done)
        gap = s - b
        if done_hits:
            top = per_cat[0]
            big = (f'You went over by <span class="over">{money(total_over)} DOP</span> in total. '
                   f"The largest part is {escape(top[0])}: "
                   f'<span class="over">{money(top[3])} DOP</span>, over in {top[2]} of '
                   f"{plural(top[1], 'month')}.")
        else:
            big = "You did not go over budget in any category."
        verdict = (f"{money(abs(gap))} DOP {'above' if gap > 0 else 'below'} budget" if rnd(gap)
                   else "exactly on budget")
        html.append(
            f'<section class="answer{"" if done_hits else " ok"}"><h2>Finished months: {span(full)}</h2>'
            f'<p class="big">{big}</p>'
            f'<p class="soft">Spending was above budget {len(done_hits)} of {len(done)} times '
            f"(one category in one month counts as one time). "
            f"The total adds only the amounts above budget. If money left in some budgets is set against it, "
            f"you spent {money(s)} DOP with budgets of {money(b)} DOP: {verdict}.</p></section>")
    else:
        html.append("<section><h2>Finished months</h2><p>There is no finished month with a budget yet.</p></section>")

    # ---- this month by category
    now_cats = [c for c in cats if (now, c) in keys]
    if now_cats:
        order = sorted(now_cats, key=lambda c: ((now, c) not in budget, -(over(now, c) or ZERO), c))
        body = []
        for c in order:
            o, bud = over(now, c), budget.get((now, c))
            if bud is None:
                body.append([c, "no budget set", money(sp(now, c)), "cannot say", ""])
            elif o is None:
                body.append([c, money(bud), "unknown", "unknown", "unknown"])
            else:
                body.append([c, money(bud), money(sp(now, c)),
                             (money(o), True) if o > 0 else "not over so far",
                             money(max(bud - sp(now, c), ZERO))])
        html.append(f"<section><h2>{month_name(now)} by category, up to {day_name(today)}</h2>"
                    + table(["Category", "Budget, whole month", "Spent so far", "Over by", "Left"], body)
                    + '<p class="soft">All amounts in DOP.</p></section>')

    # ---- finished months by category
    if done_hits:
        biggest = per_cat[0][3]
        bars = "".join(
            f'<div class="bar"><p><span><b>{escape(c)}</b>, over in {bad} of {plural(n, "month")}</span>'
            f"<span>{money(t)}</span></p><div class=\"t\"><div class=\"f\" "
            f'style="width:{float(t / biggest * 100):.1f}%"></div></div>'
            + (f'<p class="soft">Worst: {month_name(w)}, over by {money(over(w, c))}</p>' if w else "")
            + "</div>" for c, n, bad, t, w in per_cat)
        html.append(f"<section><h2>Where it went over: {span(full)}</h2>"
                    '<p class="soft">Total amount above budget for each category, in DOP. '
                    f"The current month is not included.</p>{bars}</section>")

    # ---- month by month
    if budgeted:
        body = []
        for m in reversed(months):
            row = [month_name(m) + (" (so far)" if m == now else "")]
            for c in budgeted:
                o = over(m, c)
                row.append("no budget" if (m, c) not in budget else "unknown" if o is None
                           else (money(o), True) if o > 0 else "–")
            values = [over(m, c) for c in budgeted if (m, c) in budget]
            row.append(money(add(values)) if values else "no budget")
            body.append(row)
        html.append("<section><h2>Month by month: over by how much</h2>"
                    + table(["Month"] + budgeted + ["Total over"], body)
                    + '<p class="soft">In DOP. A dash (–) means not over budget. '
                      '"So far" is an unfinished month: do not compare it with the others.</p></section>')
        silent = [k for k in sorted(budget) if k[0] in full and k not in spent and k not in broken]
        if silent:
            html[-1] = html[-1].replace(
                "</section>", "<p>Please note: there is a budget but no recorded spending for "
                + escape(join(f"{c} in {month_name(m)}" for m, c in silent))
                + ". Either nothing was bought or it was not recorded.</p></section>")

    # ---- spending without a budget
    loose = defaultdict(list)
    for m, c in sorted(keys):
        if (m, c) not in budget:
            loose[c].append(m)
    if loose:
        items = []
        for c, ms in sorted(loose.items()):
            parts = "; ".join(f"{month_name(m)}{' (so far)' if m == now else ''} {money(sp(m, c))}" for m in ms)
            items.append(f"<li><b>{escape(c)}</b>: {money(add(sp(m, c) for m in ms))} DOP in total. {parts}.</li>")
        html.append("<section><h2>Spending with no budget</h2><p>No budget was set here, so nobody can say "
                    f"if it is over. It is not part of the amounts above.</p><ul>{''.join(items)}</ul></section>")

    # ---- all numbers
    blocks = []
    for m in reversed(months):
        body = []
        for c in cats:
            if (m, c) in keys:
                o = over(m, c)
                body.append([c, money(budget[m, c]) if (m, c) in budget else "no budget set", money(sp(m, c)),
                             "cannot say" if o is None else (money(o), o > 0)])
        ovs = [over(m, c) for c in cats if (m, c) in budget]
        buds = [budget[m, c] for c in cats if (m, c) in budget]
        body.append(["all", money(add(buds)) if buds else "no budget set", money(add(sp(m, c) for c in cats)),
                     money(add(ovs)) if ovs else "cannot say"])
        blocks.append(f"<h3>{month_name(m)}{' (so far, not finished)' if m == now else ''}</h3>"
                      + table(["Category", "Budget", "Spent", "Over by"], body, True))
    if months:
        body = [[c, money(add(sp(m, c) for m in months))] for c in cats]
        body.append(["all", money(add(sp(m, c) for m in months for c in cats))])
        blocks.append(f"<h3>All spending, {span(months)}"
                      f"{' (last month not finished)' if months[-1] == now else ''}</h3>"
                      + table(["Category", "Spent"], body, True))
        html.append("<section><details><summary>All numbers: budget, spent and over, for each month</summary>"
                    '<p class="soft">In DOP. "All" for spent also includes categories with no budget, so it cannot '
                    f"be compared directly with the budget total.</p>{''.join(blocks)}</details></section>")

    # ---- assumptions
    notes = [
        "Over budget means: spent minus budget, for one category in one month. Money left in another category "
        "or month does not make it smaller.",
        "Dollars are changed to pesos (DOP) with the rate of the month of each line.",
        "A corrected line counts once, in its latest form. Deleted lines do not count.",
        "A refund lowers spending in the month the money came back, not in the month of the purchase. "
        "So a month can look higher or lower because of a purchase from another month.",
        "A missing budget is shown as missing, not as zero.",
        "Only recorded purchases are counted. A purchase that was not recorded cannot be seen here.",
        "Amounts are rounded only at the end, so a sum can differ by a cent or two.",
    ]
    read = (f"Read: {plural(counts['purchase'], 'purchase')}, {plural(counts['correction'], 'correction')}, "
            f"{plural(counts['deleted'], 'deletion')}, {plural(counts['refund'], 'refund')}.")
    html.append("<section><h2>How this is counted</h2><ul>" + "".join(f"<li>{n}</li>" for n in notes)
                + f'</ul><p class="soft">{read}</p></section>')
    if warn:
        html.append("<section class=\"answer\"><h2>Problems in the data</h2><ul>"
                    + "".join(f"<li>{escape(w)}</li>" for w in warn) + "</ul></section>")

    page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Where you are over budget</title><style>{CSS}</style></head><body><main>"
            f'<h1>Where you are over budget</h1><p class="soft">As of {day_name(today)}. '
            "All amounts in Dominican pesos (DOP)."
            + (" Some data has problems: see the end of the page." if warn else "")
            + "</p>\n" + "\n".join(html) + "\n</main></body></html>\n")
    return page, facts


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    page, facts = build(a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(page, encoding="utf-8")
    (a.out / "facts.json").write_text(
        "[\n" + ",\n".join(json.dumps(f, ensure_ascii=False) for f in facts) + "\n]\n", encoding="utf-8")


if __name__ == "__main__":
    main()
