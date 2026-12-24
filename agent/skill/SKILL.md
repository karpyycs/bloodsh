---
name: bloodsh
description: How to run shell commands fast with bloodsh's run and run_batch tools. Use when running commands, searching code, reading several files, running builds or tests, or starting a dev server.
---

# bloodsh

Two tools run Git Bash commands. Names may carry a prefix such as `bloodsh_`.

- `run_batch`: independent commands, all at once, one reply. This is the default.
- `run`: one command, when its result decides the next one.

## Batch

Every call costs a model turn, which takes far longer than the command. Before calling, list what you will need and ask for all of it:

```json
{"cwd": "C:/code/app", "cmds": ["git status --short", "rg -n 'parseUser' src", "sed -n '1,80p' src/user.ts", "cat package.json"]}
```

- Commands in a batch run at the same time. Join steps that need order with `&&` inside one command.
- Never let two commands in a batch write the same file.
- Each command starts fresh: `cd` and variables do not carry over. Pass `cwd` as an absolute path.
- One solid check is enough. Do not count the same thing three ways.

## Searching

`rg` and `grep -r` are both fast (they use Blood's grep). `rg` skips ignored and hidden files, `grep -r` does not.

Everyday read-only commands (`grep`, `find`, `sed`, `awk`, `sort`, `wc`, `git log`, and loops over them) answer in milliseconds. Any other program is slow to start on Windows, so do not start one per file:

- Slow: `for f in src/*.ts; do node check.js "$f"; done`
- Fast: `node check.js src/*.ts`

## Long jobs and servers

- Builds and tests: raise `timeout_ms` (default 120000). On a timeout you still get the output so far.
- Dev servers: `run` with `keep: true`, a trailing `&` and a short `timeout_ms`. Without `keep`, everything a command started ends when its time runs out.

## Reading results

- Only failures print a status line: `[exit 1]`. `[no output]` means it worked and printed nothing.
- Long output shows its start and end, with the path of the full file between. Read more with `sed -n`.
- There is no keyboard input. Pass flags such as `-y`.
