"""Makes the second practice data set, which no build sees: other months (over a new year), other category names, fewer workouts.
usage: practice_b.py <folder>  ->  <folder>/data and <folder>/truth.json"""
import csv, json, pathlib, sys
SRC = pathlib.Path(__file__).resolve().parent.parent / "practice"
MONTH = {"2026-03": "2026-10", "2026-04": "2026-11", "2026-05": "2026-12", "2026-06": "2027-01"}
CAT = {"food": "garden", "music": "travel", "home": "books"}

def shift(v):
    if v[:7] in MONTH and (len(v) == 7 or v[7:8] == "-"): return MONTH[v[:7]] + v[7:]
    return CAT.get(v, v)

def make(out):
    out = pathlib.Path(out); (out / "data").mkdir(parents=True, exist_ok=True)
    for f in sorted((SRC / "data").glob("*.csv")):
        rows = [[shift(v) for v in r] for r in csv.reader(f.open(newline=""))]
        if f.name == "workouts.csv": rows = [r for i, r in enumerate(rows) if i == 0 or i % 5]
        with (out / "data" / f.name).open("w", newline="") as h: csv.writer(h, lineterminator="\n").writerows(rows)
        if f.name == "workouts.csv": workouts = [r[0] for r in rows[1:]]
    (out / "data/today.txt").write_text(shift((SRC / "data/today.txt").read_text().strip()) + "\n")
    t = json.loads((SRC / "truth.json").read_text())
    facts = [[m, shift(p), shift(g), v] for m, p, g, v in t["facts"] if m != "workouts" and not m.startswith("trained")]
    facts += [["workouts", m, "all", sum(d.startswith(m) for d in workouts)] for m in MONTH.values()] + [["workouts", "all", "all", len(workouts)]]
    req = {"practice": [[m, shift(p), g] for m, p, g in t["required"]["practice"]]}
    (out / "truth.json").write_text(json.dumps({"facts": facts, "required": req}, indent=1))

if __name__ == "__main__": make(sys.argv[1])
