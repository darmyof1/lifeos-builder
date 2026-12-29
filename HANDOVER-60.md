# HANDOVER 60: the Builder pilot
From the planning chat, 2026-12-29. Approved by the CEO on 2026-12-29: two projects (Records and Builder), and this pilot first.

## The question
The CEO writes one sentence to the CIO. Does he get a finished, correct result without helping? And does a team of agents do it better than one agent?

## Limits
- You run as the Linux user `builder`, in `~/lifeos-builder`. Everything outside /home/builder is not yours: no reading, no sudo, no connection to a service on this machine. The live agents and the Records test service run here.
- Invented data only. Work on branch `work60`, push only that. Before each push, scan for tokens and keys. The repo is public.
- The CEO's Claude subscription only. No API key: `ANTHROPIC_API_KEY` must be unset, and you never turn on or use paid extra usage. When a usage limit is reached, wait for the reset and go on. The dollar figure Claude Code prints is an estimate; report it as such.
- Do not change `score/`, `roles/` or `practice/`. If one of them is wrong, stop and say so. Do not improve the builders after the freeze.
- Total time: three days from your first command. Then report what you have.

## The three versions
All use `claude -p`, the same model (`claude-opus-5-6`), the same effort (medium), the same tools and limits, and a fresh session for each build.
- **alone**: `cio.md` + `house-rules.md`
- **checklist**: the same, plus the text of `cfo.md` and `cmo.md` as questions the CIO must answer before he builds and again on the draft
- **team**: the same as alone, plus two real agents, CFO and CMO, with exactly those texts. They can only read (Read, Grep, Glob). The CIO is told to ask both before he builds and again on the draft, and he decides.

## Part 1: the runner (about half a day)
1. Check the current Claude Code docs for the flags you need; do not trust memory. Use version 2.1.354 or later and turn automatic updates off, so all builds use one version.
2. Each build runs in its own box made with bubblewrap. Inside it are only: the build folder, a fresh Claude config folder, the programs of the system and the network. The repo, the scorer, the other builds, `~/sealed`, `~/.ssh` and your own `~/.claude` are not in it. The build folder has `data/` (with `data-guide.md`) and `house-rules.md`. The token comes from `~/.config/builder/claude-token`; keep it away from the shell commands of the build if the docs offer a way.
3. No web tools. One build at a time, with low priority (`nice`). Stop a build after 30 minutes and count it as not right.
4. If a build ends with `questions.md` and no result, resume that session once with the fixed answer of that request. Never write an answer yourself. Count the questions.
5. After the build, run its `make.py` yourself in a box without network, once on the data the build saw and once on a second data set it never saw. Score both with `score/score.py`. A build is **right** only when both are right.
6. Keep for each build: the folder, the full transcript, minutes, tokens, estimated cost, model used, number of questions, and for the team whether both advisers were really asked, and when.
7. A build that fails because of a usage limit, a network error or your runner is repeated and reported. Any other failure counts.

Test the runner first:
- A try from inside the box to read the repo, `~/sealed`, `~/.ssh` and another build must fail. Show the result as yes or no.
- The practice request, once per version, on `practice/data`, truth in `practice/truth.json` (request name `practice`): "CIO, show me how many workouts I did each month."
Fix the runner as needed, not the roles.

**Then freeze:** commit the hashes of the runner, roles and scorer, the versions, and the order of all 24 builds. The order is random with a seed you write down, in two rounds; each round has every request once in every version. Push, then tell the CEO: **"READY 60"**, with one line on whether the practice builds worked.

## Part 2: the 24 builds
The CEO gives you `~/sealed-60.tar.gz` (sha256 `b4d61aecaf5dbf83ada38b4d9f4eef45a3d7906861741d37d6efc5a014828d09`). Check the hash and unpack it into `~/sealed`. Never commit it before the end. It holds four requests with their fixed answers, `data-a` (given to the builds), `data-b` (never shown to them) and the right answers for both.

Run both rounds without stopping, in a way that survives a closed terminal. Do not look for improvements in between. After the first six builds, send one line: how many are done, and the time and usage they took.

## Part 3: what the CEO sees
From round 1, make `review/`: for each request the three pages (made from `data-a`) named X, Y and Z in random order, a start page with links that opens by double click, and `ratings.txt` to fill in. For each page: use it as it is, small changes, or no. For each request: the best of the three. A build without a page is shown as "no page".
Do not say which version is which, and do not say which numbers were wrong. Push `review/`, keep the key in `~/private`, and tell the CEO: **"PAGES READY"**. Push no score before his ratings are in.

## Part 4: the report
After his ratings, write `REPORT-60.md` (at most two pages) and push the results with it: a table per version (right of 8, questions, middle and slowest time, tokens, estimated cost, his ratings), every failure with its cause, and what the test cannot show. Then push the sealed files too, so the planning chat can check everything.

Rules set before the test:
- **The Builder idea passes** if at least 20 of 24 builds are right, and the chosen version has "use it as it is" or "small changes" for at least 3 of the 4 requests.
- **The chosen version** is the one with the most right builds. If the best are within one build of each other, take the simpler one: alone, then checklist, then team.
- **The team stays** only if it has at least 2 more right builds than the checklist, or is picked as best for at least 3 of 4 requests with no fewer right builds.
- With 8 builds per version, small differences prove nothing. Say so in the report.
- If it fails: no second try in this handover. The CEO decides.

## Messages to the CEO
Only these: READY 60, the line after six builds, PAGES READY, the report, or a real blocker. Simple English, short. Everything else goes into the repo; the planning chat reads it there.
