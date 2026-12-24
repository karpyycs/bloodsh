---
name: bloodsh
description: Only for trouble with the bloodsh tools, a build or test over 2 minutes, or a dev server. Everyday commands don't need it.
---

- Over 2 minutes: raise `timeout_ms` (default 120000). `[stopped after ...]` means it ran out.
- Dev server: `run` with `keep: true` and a trailing `&`. It stays on after the call.
- A batch runs all at once, so a command can't see what another one writes: join them with `&&`.
- Cut output names the missing lines and the full file: read more with `sed -n '300,400p' file`.
- Slow loop: give a program all its files at once (`node check.js src/*.ts`), not one start per file.
