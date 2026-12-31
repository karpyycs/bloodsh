<!-- <p align="center"><img src="docs/banner.png" alt="Speed up your harness with bloodsh" width="100%"></p> -->

# bloodsh

A fast shell and MCP server for AI coding agents on Windows, written in [Blood](https://github.com/anomalyco/blood) and C.

Git Bash takes 60-100 ms to start per command on Windows, and much longer on recursive searches or chained checks. bloodsh handles the common shell syntax and tools in-process (pipes, loops, arrays, regex, grep, find, diff, tar/zip/xz, read-only git, and jq) without starting Bash. Anything it cannot handle safely falls back to Git Bash, or fails with exit 199 if you turn on `--strict-nobash`.

You can use it as your agent's shell (`sh\bash.exe` / `bloodsh-sh.exe`), as a two-tool MCP server (`run` and `run_batch`), or both together. When both are active they share one process and file cache, and Git Bash is never started at all unless a command actually needs it.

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

227-command real-session shell replay (`bloodsh 0.17.7`, Windows 11 Pro, median of 2 runs, 0 errors):

| Slice | Git Bash | `bloodsh` shell | `bloodsh` MCP unbatched | `bloodsh` MCP batched |
|---|---:|---:|---:|---:|
| All 227 commands (incl. 110 `unittest` runs) | 18,266.1 ms (80.47 ms/cmd) | 7,713.1 ms (2.37x) | 7,778.7 ms (2.35x) | 5,045.0 ms (3.62x) |
| 117 non-test commands (per cmd) | 59.57 ms/cmd | 11.11 ms/cmd (5.36x) | 9.01 ms/cmd (6.61x) | 9.15 ms/cmd (6.51x) |

On the 96 pure shell and git commands (excluding the 110 `unittest` runs and 21 standalone Python script calls), `bloodsh` MCP unbatched averages 2.72 ms/cmd (260.7 ms total).

Synthetic mock-LLM repo inspection (6 commands, zero API cost, medians of 3 runs):

| Harness | Without bloodsh | Shell only | Fastest (`run_batch`) | Speedup | Git Bash started? |
|---|---:|---:|---:|---:|:---:|
| Claude Code `2.1.358` | 2206 ms (7 turns) | 570 ms (7 turns) | 378 ms (2 turns) | 5.8x | no |
| Pi `1.12.0` | 2102 ms (7 turns) | 459 ms (7 turns) | 577 ms (2 turns, -46% bytes) | 4.6x | no |
| OpenCode `v2.7.0` | 3424 ms (7 turns) | 1920 ms (7 turns) | 1183 ms (2 turns) | 2.9x | no |
| DSH `0.4.0-rc.1` | 4380 ms (pwsh) | 3211 ms (sandboxed) | 1583 ms (2 turns, -54% bytes) | 2.8x | no |

Run the built-in synthetic benchmark on your own machine (takes ~4 seconds, no Python needed):

```cmd
bloodsh --benchmark
```

Full real-session replay breakdown, direct 10-command matrix, and per-harness tables are in [docs/benchmarks.md](docs/benchmarks.md).

## Modes

Quick mode is on by default. The setup app's Settings tab has just two rows (the background daemon and compact output); the rest are flags, env vars, or the setup app's `--shell-*` CLI switches:

- `--quick` is the default (`BLOODSH_QUICK=1`): skips extra Bash compatibility checks to run faster. Use `--exact` or `BLOODSH_QUICK=0` to run every check. `--quick` is still accepted, so older scripts keep working.
- `--strict-nobash` (`BLOODSH_NOBASH=1`): never starts Git Bash. Bash-only features (signal traps, `>(...)`, background `&`) exit 199 with a reason and log a redacted command shape to `~/.bloodsh/refused.log`.
- `--compact` (`BLOODSH_COMPACT=1`): trims noisy file listings and grep output in shell mode. This is the one mode switch left in the setup app's Settings tab.
- `--bloody` (`BLOODSH_BLOODY=1`, experimental): prefers bundled native [Blood](https://github.com/anomalyco/blood) tools over Git's MSYS2 binaries (`sed`/`bsed`, `diff`/`bdiff`, `sort`/`bsort`, `wc`/`bwc`, `du`/`bdu`, `fd`/`bfd`, `awk`/`gawk`, `rg`, `jq`/`bjq`, `sha256sum`, `b3sum`, `bgrep`, and friends). The installer ships only `rg`, `awk` and `jq` (about 10 MB); the rest come from the bloody pack:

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
| `bloodsh --benchmark` (`--bench`) | Times Git Bash, bloodsh shell, and in-process execution (`[--runs N] [--json]`; add `--bloody` for the experimental tools) |
| `bloodsh --update [--check]` | Checks GitHub Releases and installs updates after verifying SHA-256 |
| `bloodsh --bloody-install` / `--bloody-remove` | Downloads (and checks) the experimental bloody pack beside `bloodsh.exe`, or takes it out again |
| `bloodsh --stats [24h\|7d\|all\|--clear]` | Shows command counts, timing, turns folded, and bytes saved |
| `bloodsh --report [--clear]` | Prints top `--strict-nobash` refusal reasons and recent redacted entries |
| `bloodsh --start` / `--stop` / `--status` | Controls the background shell daemon (auto-starts on demand, idles out after 30 min) |
| `bloodsh -c "cmd"` / `bloodsh-sh -c "cmd"` | Runs one command like `bash.exe -c` (`bloodsh-sh.exe` starts faster) |

## Docs

- [AGENTS.md](AGENTS.md): setup instructions, CLI controls, exit codes, and env vars for AI agents
- [docs/reference.md](docs/reference.md): shell setup per app, DSH sandbox, daemon behavior, `--strict-nobash` coverage, `--bloody` tools, env vars, and building from source
- [docs/benchmarks.md](docs/benchmarks.md): full 10-command direct matrix, 8-command burst, and per-harness mock-LLM tables

## License

[MIT](LICENSE)
