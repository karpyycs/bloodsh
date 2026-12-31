# bloodsh Benchmarks

All numbers below were measured on Windows 11 Pro. Run `bloodsh --benchmark` on your own machine for a quick local check (add `--bloody` for the experimental tools).

## Real-Session Shell Replay (227 Commands, `bloodsh 0.17.7`)

Replayed from a recorded 73-prompt coding session on a 35-file Python repo with interleaved edits and writes applied between shell commands (median of 2 runs, 0 errors):

### All 227 bash commands (including 110 `python -m unittest` runs)

| Runner | Commands | Total (ms) | ms/cmd | Speedup vs Git Bash | Errors |
|---|---:|---:|---:|---:|---:|
| Git Bash | 227 | 18,266.1 | 80.47 | 1.00x | 0 |
| `bloodsh` shell | 227 | 7,713.1 | 33.98 | 2.37x | 0 |
| `bloodsh` MCP unbatched | 227 | 7,778.7 | 34.27 | 2.35x | 0 |
| `bloodsh` MCP batched | 227 | 5,045.0 | 22.22 | 3.62x | 0 |

### Non-test shell commands (117 commands, excluding `unittest`/`pytest`)

| Runner | Commands | Total (ms) | ms/cmd | Speedup vs Git Bash (`ms/cmd`) | Errors |
|---|---|---|---|---|---|
| Git Bash | 117 | 6,970.2 | 59.57 | 1.00x | 0 |
| `bloodsh` shell | 117 | 1,299.4 | 11.11 | 5.36x | 0 |
| `bloodsh` MCP unbatched | 117 | 1,053.8 | 9.01 | 6.61x | 0 |
| `bloodsh` MCP batched | 65* | 595.0 | 9.15 | 6.51x | 0 |

*Pure non-test batches only (52 non-test commands shared a batch with a `unittest` run; speedup uses `ms/cmd`).

Per-command breakdown on `bloodsh 0.17.7` MCP unbatched (7,744.0 ms total, 0 errors):
- 110 `unittest` runs: 6,695.6 ms (60.87 ms/cmd)
- 21 standalone Python script runs: 787.8 ms (37.51 ms/cmd)
- 96 pure shell + git commands: 260.7 ms (2.72 ms/cmd): 52 `git` commands in 191.8 ms (3.69 ms/cmd) and 44 other shell commands in 68.9 ms (1.56 ms/cmd)
- `git diff --stat`, `--shortstat`, `HEAD`, and pathspec diffs run in-process. All 10 `jq` commands run with 0 errors.

## Direct Engine Matrix

Synthetic microbenchmark from `python tests/bench.py`, medians of 7 runs after 1 warm-up, in milliseconds (lower is faster):

| command | Git Bash | PowerShell | `bloodsh` shell | `bloodsh` strict | `bloodsh` compact | `bloodsh` bloody | MCP `run` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ls -la` | 63.2 | 157.1 | 3.9 | 3.8 | 3.8 | 3.8 | 0.9 |
| `cat README.md \| head -20` | 63.0 | 101.9 | 3.4 | 3.3 | 3.3 | 3.3 | 0.3 |
| `grep -rn "TODO" .` | 1317.1 | 8212.2 | 7.9 | 7.7 | 7.7 | 7.7 | 4.4 |
| `find . -maxdepth 2 -type f \| sort` | 63.4 | 146.0 | 3.6 | 3.6 | 3.6 | 3.6 | 0.5 |
| `awk '{print $1}' README.md \| sort \| uniq -c` | 63.5 | 151.0 | 3.4 | 3.5 | 3.4 | 3.5 | 0.3 |
| `diff <(head -20 README.md) <(head -25 README.md)` | 63.0 | 132.8 | 5.0 | 4.9 | 4.9 | 5.1 | 1.8 |
| `git status --short` | 47.7 | 102.8 | 6.9 | 6.9 | 7.0 | 6.9 | 3.8 |
| `mkdir -p _b/x && touch _b/x/a && rm -rf _b` | 111.0 | 109.5 | 4.2 | 4.1 | 4.2 | 4.2 | 1.1 |
| `printf 'hello world\n' \| sed 's/world/blood/'` | 63.2 | 86.4 | 3.2 | 3.1 | 3.1 | 3.2 | 0.1 |
| `echo '{"a":7}' \| jq -c .a` | 63.8 | 119.7 | 3.8 | 3.5 | 3.7 | 3.5 | 0.1 |
| all 10 once (sum of medians) | 1919.0 | 9319.3 | 45.3 | 44.4 | 44.7 | 44.8 | 13.4 |

### 8-Command Parallel Burst (Median Wall Time)

| Mode | Wall ms | Output bytes |
|---|---:|---:|
| PowerShell | 8294.8 | - |
| Git Bash | 1321.4 | 13,549 B |
| `bloodsh` shell | 12.9 | - |
| `bloodsh` compact | 13.0 | - |
| `bloodsh` bloody | 13.2 | - |
| `bloodsh` strict | 13.4 | - |
| `bloodsh` MCP `run_batch` (all 8 in 1 call) | 10.7 | 7,144 B (-47%) |
| `bloodsh` MCP `run` (8 in parallel) | 7.5 | - |

Notes:
- Recursive `grep` scans the whole checkout (binaries included) in every shell mode via `scan.c`'s cached text/binary walk (`7.9 ms`). MCP `grep` uses `rg`, which skips binary files (`4.4 ms`).
- `diff <(...)`, read-only `git status`, and everyday `jq` all run in-process in every mode. (Git Bash and PowerShell had no `jq` installed on the test machine, so their `jq` row only measures command-not-found startup.)
- Compact listings cut `ls -la` from 3,804 B → 1,829 B and `find` from 1,711 B → 1,475 B.

## In the Harnesses (Mock LLM, Zero API Cost)

Part B of `tests/bench.py` drives the real OpenCode, Claude Code, DSH, and Pi binaries against a tiny local mock LLM server (<1 ms answers, no API key, isolated temp config dirs). The mock replays one fixed 6-step repo inspection: `ls -la`, `grep -rn "TODO" . | head -20`, `sed -n '1,40p' README.md`, `git status --short`, `git log --oneline -5`, and a `diff` of two README slices. Medians of 3 runs:

### Claude Code `2.1.358`

| Config | Wall ms | LLM turns | Tool bytes | Git Bash started? |
|---|---:|---:|---:|:---:|
| No bloodsh | 2206 | 7 | 12,107 | yes |
| `bloodsh` Shell only | 570 | 7 | 12,107 | yes |
| Shell + MCP (`run_batch`) | 378 | 2 | 9,803 | no |

### Pi `1.12.0`

| Config | Wall ms | LLM turns | Tool bytes | Git Bash started? |
|---|---:|---:|---:|:---:|
| No bloodsh | 2102 | 7 | 12,113 | yes |
| `bloodsh` Shell only | 459 | 7 | 12,113 | no |
| Shell + MCP codemode (`run_batch`) | 577 | 2 | 6,596 | no |
| Shell + MCP direct (`run` ×6) | 625 | 7 | 9,622 | no |
| Shell + MCP direct (`run_batch`) | 581 | 2 | 6,546 | no |

### OpenCode `v2.7.0`

| Config | Wall ms | LLM turns | Tool bytes | Git Bash started? |
|---|---:|---:|---:|:---:|
| No bloodsh | 3424 | 7 | 12,113 | yes |
| `bloodsh` Shell only | 1920 | 7 | 12,113 | no |
| Shell + `full_codemode` | 1344 | 2 | 12,796 | no |
| `bloodsh` MCP only (`run_batch`) | 1183 | 2 | 9,803 | no |
| Shell + MCP (`run` ×6) | 1582 | 7 | 9,622 | no |

### DSH `0.4.0-rc.1`

| Config | Wall ms | LLM turns | Tool bytes | Git Bash started? |
|---|---:|---:|---:|:---:|
| No bloodsh (`pwsh`) | 4380 | 7 | 15,451 | no |
| `bloodsh` Shell plugin (sandboxed) | 3211 | 7 | 11,297 | no |
| Shell + MCP (`run_batch`) | 1583 | 2 | 7,038 | no |

### Reading the Harness Results
- Why wall time compresses the speedup: Each row includes full cold harness startup (~1–1.2 s for OpenCode's standalone server, ~1.3 s for DSH's runtime). In an open interactive session you don't repay that startup cost on every prompt.
- Why MCP wins even bigger with real LLMs: In the mock bench, each LLM turn takes <1 ms, so Pi Shell-only (459 ms) edges out Pi Shell+MCP (577 ms) on cold process startup alone. With a real LLM where every round-trip takes seconds, collapsing 7 turns → 2 turns via `run_batch` and trimming tool output by 19% to 54% saves far more time and tokens.
- "Git Bash started?" column: Because `bloodsh` fills its Git Bash warm pool lazily, every MCP row and OpenCode's shell rows start zero Git Bash processes on native workloads. Claude Code's Shell-only row still shows `yes` because Claude Code runs a login-shell snapshot probe (`-c -l`) at startup.
