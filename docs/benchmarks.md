# bloodsh Benchmarks

All numbers below were measured on Windows 11 Pro. Run `bloodsh --benchmark` on your own machine for a quick local check (add `--bloody` for the experimental tools).

## Real-Session Shell Replay (227 Commands, `bloodsh 0.18.0`)

Replayed from a recorded 73-prompt coding session on a 35-file Python repo with interleaved edits and writes applied between shell commands (median of 2 runs):

### All 227 bash commands (including 110 `python -m unittest` runs)

| Runner | Commands | Total (ms) | ms/cmd | Speedup vs Git Bash | Errors |
|---|---:|---:|---:|---:|---:|
| Git Bash | 227 | 17,861.1 | 78.68 | 1.00x | 9* |
| `bloodsh` shell | 227 | 7,721.0 | 34.01 | 2.31x | 0 |
| `bloodsh` MCP unbatched | 227 | 7,744.1 | 34.12 | 2.31x | 0 |
| `bloodsh` MCP batched | 227 | 5,051.4 | 22.25 | 3.54x | 0 |

### Non-test shell commands (117 commands, excluding `unittest`/`pytest`)

| Runner | Commands | Total (ms) | ms/cmd | Speedup vs Git Bash (`ms/cmd`) | Errors |
|---|---:|---:|---:|---:|---:|
| Git Bash | 117 | 6,899.4 | 58.97 | 1.00x | 9* |
| `bloodsh` shell | 117 | 1,269.6 | 10.85 | 5.43x | 0 |
| `bloodsh` MCP unbatched | 117 | 1,025.4 | 8.76 | 6.73x | 0 |
| `bloodsh` MCP batched | 65** | 567.6 | 8.73 | 6.75x | 0 |

*Git Bash had no `jq` installed on this test machine, so 9 `jq` commands exited 127. All `bloodsh` runners executed every command (including `jq`, long `git status`, `git diff --stat`/`--shortstat`/pathspecs, and GNU `grep` long flags) with 0 errors.
**Pure non-test batches only (52 non-test commands shared a batch with a `unittest` run; speedup uses `ms/cmd`).

On `bloodsh 0.18.0` MCP unbatched (`7,744.1 ms` total), the 110 `unittest` runs account for `6,718.7 ms` (`61.08 ms/cmd`), while the 117 non-test commands finish in `1,025.4 ms` (`8.76 ms/cmd`, `6.73x` faster than Git Bash).

## Smarter Compact Mode (`0.18.0`)

In `0.18.0`, MCP runs `compact()` before `fit()` so outputs that shrink below the 8.9 KB inline limit return whole in 1 turn with zero disk spills, and compact mode handles short directory prefixes (`src/`, `tests/`, `docs/`), long `git status`, and noisy passing test/build streaks while preserving failures, tracebacks, warnings, and summaries verbatim:

| Workload | Byte Reduction | Notes |
|---|---:|---|
| 227-command real-session replay | -6.6% | Total output bytes across the full replay |
| Verbose `git status` | -54.5% | Drops static `(use "git ...")` hints, groups same-dir entries |
| `find src tests` | -23.1% | 4-char minimum dir prefix grouping (`src/`, `tests/`) |
| 100-test passing `pytest -v` | -95.9% | Collapses passing streaks into `[N passing tests omitted]` |
| 100-test `pytest -v` (2 failures) | -81.7% | Preserves 100% of failure lines, tracebacks, and summary |
| `cargo test` | -96.5% | Collapses passing test lines, keeps `test result:` summary |
| `cargo build` | -95.1% | Collapses `Compiling`/`Downloading` streaks, keeps warnings/errors |
| ~10 KB `ls -la` / `grep -rn` | 0 disk spills | Compacts under 8.9 KB before `fit()`, returns uncut in 1 turn |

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
- `diff <(...)`, read-only `git status` (short and long), and everyday `jq` all run in-process in every mode. (Git Bash and PowerShell had no `jq` installed on the test machine, so their `jq` row only measures command-not-found startup.)
- Compact listings cut `ls -la` from 3,804 B -> 1,829 B and `find` from 1,711 B -> 1,475 B.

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
| Shell + MCP direct (`run` x6) | 625 | 7 | 9,622 | no |
| Shell + MCP direct (`run_batch`) | 581 | 2 | 6,546 | no |

### OpenCode `v2.7.0`

| Config | Wall ms | LLM turns | Tool bytes | Git Bash started? |
|---|---:|---:|---:|:---:|
| No bloodsh | 3424 | 7 | 12,113 | yes |
| `bloodsh` Shell only | 1920 | 7 | 12,113 | no |
| Shell + `full_codemode` | 1344 | 2 | 12,796 | no |
| `bloodsh` MCP only (`run_batch`) | 1183 | 2 | 9,803 | no |
| Shell + MCP (`run` x6) | 1582 | 7 | 9,622 | no |

### DSH `0.4.0-rc.1`

| Config | Wall ms | LLM turns | Tool bytes | Git Bash started? |
|---|---:|---:|---:|:---:|
| No bloodsh (`pwsh`) | 4380 | 7 | 15,451 | no |
| `bloodsh` Shell plugin (sandboxed) | 3211 | 7 | 11,297 | no |
| Shell + MCP (`run_batch`) | 1583 | 2 | 7,038 | no |

### Reading the Harness Results
- Why wall time compresses the speedup: Each row includes full cold harness startup (~1.0 to 1.2 s for OpenCode's standalone server, ~1.3 s for DSH's runtime). In an open interactive session you do not repay that startup cost on every prompt.
- Why MCP wins even bigger with real LLMs: In the mock bench, each LLM turn takes <1 ms, so Pi Shell-only (459 ms) edges out Pi Shell+MCP (577 ms) on cold process startup alone. With a real LLM where every round-trip takes seconds, collapsing 7 turns -> 2 turns via `run_batch` and trimming tool output by 19% to 54% saves far more time and tokens.
- "Git Bash started?" column: Because `bloodsh` fills its Git Bash warm pool lazily, every MCP row and OpenCode's shell rows start zero Git Bash processes on native workloads. Claude Code's Shell-only row still shows `yes` because Claude Code runs a login-shell snapshot probe (`-c -l`) at startup.
