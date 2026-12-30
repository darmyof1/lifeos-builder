"""Makes review/ from round 1. The letters are drawn at random; the key is written only to ~/private."""
import html, json, pathlib, secrets, shutil, sys
H = pathlib.Path.home(); R = pathlib.Path("review"); K = H / "private/review-key.json"
if K.exists() or R.exists(): sys.exit("already made")
order = [b for b in json.load(open("runner/order.json"))["builds"] if b["round"] == 1]
req = json.load(open(H / "private/set.json"))["requests"]; key = {}; R.mkdir(); body = ""
rate = ["RATINGS", "Open index.html with a double click. Look at the pages, then fill in this file.", "For each page write one of: as it is / small changes / no", "For the best write X, Y or Z.", ""]
for q in sorted(req):
    v = [b for b in order if b["request"] == q]; assert len(v) == 3; secrets.SystemRandom().shuffle(v); links = ""
    rate += ["", f'{q}: "{req[q]["text"]}"']
    for letter, b in zip("XYZ", v):
        d = pathlib.Path(f"runs/part2/{b['nr']:02d}-{q}-{b['version']}"); n = json.load(open(d / "record.json"))["attempt"]
        p = d / f"attempt-{n}/check-a/out/index.html"; ok = p.is_file() and not p.is_symlink() and p.stat().st_size > 0
        key[f"{q}-{letter}"] = {"version": b["version"], "nr": b["nr"], "page": ok}
        if ok: (R / f"{q}-{letter}.html").write_bytes(p.read_bytes()); links += f'<a href="{q}-{letter}.html">Page {letter}</a>'
        else: links += f"<span>Page {letter}: no page</span>"
        rate.append(f"  Page {letter}: " + ("" if ok else "no page"))
    rate.append("  Best of the three: ")
    body += f"<section><h2>{html.escape(req[q]['text'])}</h2><p>{links}</p></section>\n"
rate += ["", "Anything you want to say (optional):", ""]
(R / "ratings.txt").write_text("\n".join(rate)); K.write_text(json.dumps(key, indent=1)); K.chmod(0o600)
(R / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Pages to review</title>
<style>body{{font:18px/1.5 system-ui,sans-serif;max-width:44rem;margin:2rem auto;padding:0 1rem;color:#1c1c1c;background:#fff}}section{{border-top:1px solid #ccc;padding:.6rem 0}}h2{{font-size:1.1rem}}
a,span{{display:inline-block;margin:.2rem .8rem .2rem 0;padding:.5rem .9rem;border:1px solid #888;border-radius:.4rem}}a{{color:#0645ad}}span{{color:#666;border-style:dashed}}</style></head><body>
<h1>Pages to review</h1><p>You asked for four things. For each one there are three pages: X, Y and Z, in random order. All data is invented.</p>
<p>For each page, decide: use it <b>as it is</b>, <b>small changes</b>, or <b>no</b>. Then choose the best of the three. Write it in <b>ratings.txt</b>, in this folder.</p>
{body}</body></html>
""")
print("pages:", sum(k["page"] for k in key.values()), "of 12")
