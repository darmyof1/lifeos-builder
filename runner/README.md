# The runner
- `run.py`: starts each build, keeps everything, repeats only what is not the build's fault, runs `make.py` again and scores it
- `box.py`: the closed box and the one door to the network (only api.anthropic.com). `inner.py` is the inside of that door
- `prompts/`: the few lines that make the versions "checklist" and "team". The rest comes from `roles/`
- `selftest.py`, `test_run.py`: tests of the box and of the rules. `practice_b.py`: the second practice data set
- `order.json`: the order of the 24 builds, with its seed. `freeze.py`: hashes and versions

Start Part 2, in a way that survives a closed terminal and goes on after a stop:
`python3 runner/freeze.py check && setsid nohup python3 runner/run.py all --set ~/private/set.json --order runner/order.json --out runs/part2 >> runs/part2.log 2>&1 &`

`set.json` only holds the paths of the sealed data and right answers, and the requests with their fixed answers, copied word for word.

Decisions, made before the test:
- The text of the version goes after the normal system prompt of Claude Code. The message is only the sentence of the CEO.
- All versions have Bash, Read, Write, Edit, Glob and Grep. The team also has the tool to ask its two advisers. Nobody can work in the background.
- 30 minutes is the time of the build including the part after an answer.
- Usage limit, network and service errors are repeated, at most 8 times. So is a timeout when more than 3 minutes were waiting for the service. A build that would use paid extra usage is stopped at once.
- The credential scrub of Claude Code keeps the token out of shell commands. It needs `socat`, which the VM does not have. A copy from the Ubuntu package lies in the builder's own folder. The scrub leaves some empty files (`.env`, `package.json` and others) in each build folder, the same for all versions.
