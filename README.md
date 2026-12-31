<!-- <p align="center"><img src="docs/banner.png" alt="Speed up your harness with bloodsh" width="100%"></p> -->

# bloodsh

A fast shell and MCP server for AI coding agents on Windows, written in [Blood](https://github.com/anomalyco/blood) and C.

Git Bash takes 60 to 100 ms to start per command on Windows, and much longer on recursive searches or chained checks. `bloodsh` handles common shell syntax and tools in-process (pipes, loops, arrays, regex, GNU `grep` including long flags, `find`, `diff`, `tar`/`zip`/`xz`, read-only `git` including long `git status` and `git diff` pathspecs, and `jq`) without starting Bash. Anything it cannot handle safely falls back to Git Bash, or fails with exit 199 if you turn on `--strict-nobash`.

You can use it as your agent's shell (`sh\bash.exe` / `bloodsh-sh.exe`), as a two-tool MCP server (`run` and `run_batch`), or both together. When both are active they share one process and file cache, and Git Bash is never started unless a command actually needs it.

## Install

Needs Windows 64-bit and [Git for Windows](https://git-scm.com/download/win).

### Setup app

1. Download `bloodsh-setup.exe` from [Releases](https://github.com/karpyycs/bloodsh/releases) and open it.
2. Click Install next to your apps under the MCP and/or Shell tabs.
3. Restart your app (for OpenCode, use the Restart opencode button or run `opencode service restart`).

### Scoop

```powershell
scoop bucket add bloodsh https://github.com/karpyycs/bloodsh
scoop install bloodsh
```

### Let your agent install it

Give your agent this repo URL and point it at [AGENTS.md](AGENTS.md). It has the headless install commands, config paths, and verification steps.

### Updating

```cmd
bloodsh --update
```

This checks GitHub Releases, verifies the SHA-256 of `bloodsh-setup.exe`, stops the old daemon, and installs the new version.

## Benchmarks

227-command real-session shell replay (`bloodsh 0.18.0`, Windows 11 Pro, median of 2 runs, 0 errors on all `bloodsh` runners):

| Slice | Git Bash | `bloodsh` shell | `bloodsh` MCP unbatched | `bloodsh` MCP batched |
|---|---:|---:|---:|---:|
| All 227 commands (incl. 110 `unittest` runs) | 17,861.1 ms (78.68 ms/cmd) | 7,721.0 ms (2.31x) | 7,744.1 ms (2.31x) | 5,051.4 ms (3.54x) |
| 117 non-test commands (per cmd) | 58.97 ms/cmd | 10.85 ms/cmd (5.43x) | 8.76 ms/cmd (6.73x) | 8.73 ms/cmd (6.75x) |

In `0.18.0`, compact mode runs before MCP size-cutting so ~10 KB `ls -la` and `grep -rn` outputs return uncut in 1 turn with zero disk spills, strips static `git status` hints (-54.5%), and collapses noisy passing test/build streaks (-81.7% to -96.5%) while keeping every failure, traceback, warning, and summary verbatim.

Synthetic mock-LLM repo inspection (6 commands, zero API cost, medians of 3 runs):

| Harness | Without bloodsh | Shell only | Fastest (`run_batch`) | Speedup | Git Bash started? |
|---|---:|---:|---:|---:|:---:|
| Claude Code `2.1.358` | 2206 ms (7 turns) | 570 ms (7 turns) | 378 ms (2 turns) | 5.8x | no |
| Pi `1.12.0` | 2102 ms (7 turns) | 459 ms (7 turns) | 577 ms (2 turns, -46% bytes) | 4.6x | no |
| OpenCode `v2.7.0` | 3424 ms (7 turns) | 1920 ms (7 turns) | 1183 ms (2 turns) | 2.9x | no |
| DSH `0.4.0-rc.1` | 4380 ms (pwsh) | 3211 ms (sandboxed) | 1583 ms (2 turns, -54% bytes) | 2.8x | no |

Run the built-in synthetic benchmark on your own machine (~4 seconds, no Python needed):

```cmd
bloodsh --benchmark
```

Full real-session replay breakdown, smarter compact savings, direct 10-command matrix, and per-harness tables are in [docs/benchmarks.md](docs/benchmarks.md).

## Modes

Quick mode is on by default. The setup app's Settings tab has two rows (background daemon and compact output); the rest are flags, env vars, or `--shell-*` setup switches:

- `--quick` is the default (`BLOODSH_QUICK=1`): skips extra Bash compatibility checks to run faster. Use `--exact` or `BLOODSH_QUICK=0` to run every check.
- `--strict-nobash` (`BLOODSH_NOBASH=1`): never starts Git Bash. Bash-only features (signal traps, `>(...)`, background `&`) exit 199 with a reason and log a redacted command shape to `~/.bloodsh/refused.log`.
- `--compact` (`BLOODSH_COMPACT=1`): compacts file listings (`ls`, `find`, `fd`, `git diff --name-only`/`--name-status`), `grep`/`rg` matches, long `git status`, and noisy passing test/build streaks in shell mode (always active in MCP mode unless `BLOODSH_PLAIN=1`).
- `--bloody` (`BLOODSH_BLOODY=1`, experimental): prefers bundled native [Blood](https://github.com/anomalyco/blood) tools over Git's MSYS2 binaries (`sed`/`bsed`, `diff`/`bdiff`, `sort`/`bsort`, `wc`/`bwc`, `du`/`bdu`, `fd`/`bfd`, `awk`/`gawk`, `rg`, `jq`/`bjq`, `sha256sum`, `b3sum`, `bgrep`, and friends). The installer ships only `rg`, `awk`, and `jq` (~10 MB); the rest come from the bloody pack:

```cmd
bloodsh --bloody-install
bloodsh --bloody-remove
```

That downloads the pack for this version, checks its SHA-256, and unpacks it beside `bloodsh.exe`. In-process `diff`, `tar`, `gzip`, `zstd`, `xz`, `zip`/`unzip`, read-only `git`, and everyday `jq` run in all modes regardless.

## Commands

| Command | Description |
|---|---|
| `bloodsh` | Runs the MCP server over stdio (started by your app) |
| `bloodsh --version` | Prints the installed version |
| `bloodsh --benchmark` (`--bench`) | Times Git Bash, bloodsh shell, and in-process execution (`[--runs N] [--json]`; add `--bloody` for experimental tools) |
| `bloodsh --update [--check]` | Checks GitHub Releases and installs updates after verifying SHA-256 |
| `bloodsh --bloody-install` / `--bloody-remove` | Downloads (and checks) the experimental bloody pack beside `bloodsh.exe`, or removes it |
| `bloodsh --stats [24h\|7d\|all\|--clear]` | Shows command counts, timing, turns folded, and bytes saved |
| `bloodsh --report [--clear]` | Prints top `--strict-nobash` refusal reasons and recent redacted entries |
| `bloodsh --start` / `--stop` / `--status` | Controls the background shell daemon (auto-starts on demand, idles out after 30 min) |
| `bloodsh -c "cmd"` / `bloodsh-sh -c "cmd"` | Runs one command like `bash.exe -c` (`bloodsh-sh.exe` starts faster) |

## Docs

- [AGENTS.md](AGENTS.md): setup instructions, CLI controls, exit codes, and env vars for AI agents
- [docs/reference.md](docs/reference.md): shell setup per app, compact mode rules, DSH sandbox, daemon behavior, `--strict-nobash` coverage, `--bloody` tools, env vars, and building from source
- [docs/benchmarks.md](docs/benchmarks.md): 227-command replay, compact mode savings, direct 10-command matrix, 8-command burst, and per-harness mock-LLM tables

## License

[MIT](LICENSE)
