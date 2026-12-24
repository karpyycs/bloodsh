---
name: bloodsh
description: Tips for the bloodsh run and run_batch tools (batching, long jobs, dev servers).
---

- List everything you will need, then ask for it in one `run_batch`: `{"cwd": "C:/code/app", "cmds": ["git status --short", "rg -n parseUser src", "cat package.json"]}`
- A batch runs all at once: join steps that need order with `&&`, and never write one file from two commands.
- Read-only commands (`grep`, `find`, `sed`, `awk`, loops over them) take milliseconds. Other programs start slowly: `node check.js src/*.ts`, not one per file.
- Long build or test: raise `timeout_ms`. Dev server: `run` with `keep: true` and a trailing `&`.
- Long output is cut in the middle and names the missing lines and the full file: read more with `sed -n '300,400p'`.
