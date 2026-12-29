#!/usr/bin/env python3
"""Scores one finished build. Written by the planning chat; do not change it.
usage: score.py --truth truth.json --request R1 --out <folder with index.html and facts.json>
RIGHT = every required number is in facts.json and right, every required number can be read on the page,
and no other number that we can check is wrong. Prints JSON; ends with 0 when RIGHT, 1 when not."""
import argparse, html, json, pathlib, re, sys
TOLERANCE = {"spent": 1, "budget": 1, "over_budget": 1, "hours_slept": 0.06, "workouts": 0.01, "trained_after_bad_night": 0.6, "trained_after_other_night": 0.6}

def page_numbers(text):
    text = re.sub(r"(?is)<(script|style|template)\b.*?</\1\s*>|<!--.*?-->", " ", text)
    text = html.unescape(re.sub(r"<[^>]*>", " ", text)).replace("\u2212", "-").replace("\u00a0", " ").replace("\u202f", " ")
    found = set()
    for m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text): found.add(float(m.group().replace(",", "")))
    return found

def score(truth, request, out):
    out = pathlib.Path(out); bad = []; r = {"request": request, "right": False, "problems": bad, "checked": 0, "not_checkable": 0}
    try: facts = json.loads((out / "facts.json").read_text(encoding="utf-8")); page = page_numbers((out / "index.html").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e: bad.append(f"cannot read the result: {type(e).__name__}"); return r
    if not isinstance(facts, list): bad.append("facts.json is not a list"); return r
    right = {tuple(f[:3]): f[3] for f in truth["facts"]}; seen = set()
    for f in facts:
        try: k = tuple(str(f[x]).strip().lower() for x in ("measure", "period", "group")); v = f["value"]; assert type(v) in (int, float)
        except (KeyError, TypeError, AssertionError): bad.append("a line of facts.json has the wrong form"); continue
        if k not in right: r["not_checkable"] += 1; continue
        r["checked"] += 1; seen.add(k)
        if abs(v - right[k]) > TOLERANCE[k[0]]: bad.append(f"wrong: {' '.join(k)} is {v}, should be {right[k]}")
    for k in map(tuple, truth["required"][request]):
        if k not in seen: bad.append(f"missing: {' '.join(k)}")
        elif not any(abs(p - abs(right[k])) <= TOLERANCE[k[0]] for p in page): bad.append(f"not readable on the page: {' '.join(k)}")
    r["right"] = not bad; return r

if __name__ == "__main__":
    a = argparse.ArgumentParser(); [a.add_argument("--" + x, required=True) for x in ("truth", "request", "out")]; a = a.parse_args()
    r = score(json.loads(pathlib.Path(a.truth).read_text()), a.request, a.out); print(json.dumps(r, indent=1)); sys.exit(0 if r["right"] else 1)
