---
name: bloodsh
description: Only for trouble with the bloodsh tools, a build or test over 2 minutes, a dev server or a login. Everyday commands don't need it.
---

- Batch: put every independent command in one `run_batch` call; each item can also be `{cmd, cwd, timeout_ms}` for its own folder or limit. Chain steps that need order with `&&` inside one command.
- Over 2 minutes: raise `timeout_ms` (default 120000). `[stopped after ...]` means it ran out.
- Dev server: `run` with `keep: true` and a short `timeout_ms` (no trailing `&`; it stays on after `timeout_ms` and `&` trips `--strict-nobash`).
- Login (`gh auth login --web`): `run` with `keep: true, timeout_ms: 5000`, give the user the code and link, then check with `gh auth status`.
- Cut output names the missing lines and the full file: read more with `sed -n '300,400p' file`.
- Slow loop: give a program all its files at once (`node check.js src/*.ts`), not one start per file.
