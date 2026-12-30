<!-- Banner slot: drop your banner image at docs/banner.png and uncomment the line below -->
<!-- <p align="center"><img src="docs/banner.png" alt="Speed up your harness with bloodsh" width="100%"></p> -->

# bloodsh

**A fast native shell and MCP server for AI coding agents on Windows.**

Starting Git Bash on Windows costs ~60–100 ms per command—and seconds on recursive searches or multi-command inspections. `bloodsh` (written in [Blood](https://github.com/anomalyco/blood) + C) handles everyday shell commands, pipes, loops, arrays, regex, `grep`, `find`, `diff`, archives, read-only `git`, and `jq` **in-process** with zero Bash startup, falling back to Git Bash only when a command genuinely needs it (or refusing cleanly in `--strict-nobash` mode).

- **Drop-in `bash.exe` replacement:** Speeds up your agent's built-in terminal (`Claude Code`, `Pi`, `OpenCode`, `DSH`, or any app that takes a shell path).
- **Two-tool MCP server (`run` & `run_batch`):** Runs independent commands in parallel in one turn, compacts verbose listings, and keeps replies under client size limits.
- **Zero idle overhead:** Lazy Git Bash warm-pooling starts **zero** Git Bash processes on native-only sessions.

---

## Install

Requires **Windows 64-bit** and [Git for Windows](https://git-scm.com/download/win).

### 1. Installer (recommended — registers your apps automatically)
1. Download **`bloodsh-setup.exe`** from [Releases](https://github.com/karpyycs/bloodsh/releases) and open it.
2. Click **Install** next to your apps in the **MCP** and/or **Shell** tabs.
3. Restart your app (for OpenCode, click **Restart opencode** or run `opencode service restart`).

### 2. Scoop
```powershell
scoop bucket add bloodsh https://github.com/karpyycs/bloodsh
scoop install bloodsh
```

### 3. Let your agent install it
Drop this repo link into your coding agent—[**`AGENTS.md`**](AGENTS.md) has the exact non-interactive install, configuration, and verification instructions.

### Updating
Once installed, update straight from your terminal (downloads `bloodsh-setup.exe`, verifies SHA-256, stops the old daemon cleanly, and updates in place):
```cmd
bloodsh --update
```

---

## Speed

### In real harnesses (6-command repo inspection, mock LLM, zero API cost)

| Harness | Default (No bloodsh) | bloodsh Shell only | Fastest config (`run_batch`) | Speedup | Git Bash started? |
|---|---:|---:|---:|---:|:---:|
| **Claude Code** `2.1.358` | 2206 ms (7 turns) | 570 ms (7 turns) | **378 ms** (2 turns) | **5.8×** | **no** |
| **Pi** `1.12.0` | 2102 ms (7 turns) | **459 ms** (7 turns) | **577 ms** (2 turns, -46% bytes) | **4.6×** | **no** |
| **OpenCode** `v2.7.0` | 3424 ms (7 turns) | 1920 ms (7 turns) | **1183 ms** (2 turns) | **2.9×** | **no** |
| **DSH** `0.4.0-rc.1` | 4380 ms (`pwsh`) | 3211 ms (sandboxed) | **1583 ms** (2 turns, -54% bytes) | **2.8×** | **no** |

### Direct engine (10 everyday commands, sum of medians)

| Git Bash | PowerShell | `bloodsh` shell | `bloodsh` strict | `bloodsh` MCP `run` |
|---:|---:|---:|---:|---:|
| 1919.0 ms | 9319.3 ms | **45.3 ms** (42×) | **44.4 ms** (43×) | **13.4 ms** (143×) |

**Test it on your own machine** (built-in, ~4 seconds, no Python or repo required):
```cmd
bloodsh --benchmark
```

Full per-command and per-harness tables live in [**`docs/benchmarks.md`**](docs/benchmarks.md).

---

## Modes & Settings

Toggle these in **`bloodsh-setup.exe` → Settings**, via CLI flags, or via `BLOODSH_*` environment variables:

- **`--strict-nobash`** (`BLOODSH_NOBASH=1`): Guarantees Git Bash is **never** spawned. Unsupported Bash-only syntax (signal traps, `>(...)`, background `&`) exits `199` with an exact reason and logs a redacted shape to `~/.bloodsh/refused.log` (inspect with `bloodsh --report`).
- **`--bloody`** (`BLOODSH_BLOODY=1`): Prefers 21 bundled native [Blood](https://github.com/anomalyco/blood) tools (`rg`, `awk`, `jq`, `sed`, `diff`, `wc`, `du`, `fd`, `bat`, `sort`, `sqlite3`, `bhash`, and more) over Git's MSYS2 binaries. In-process `diff`, `tar`, `gzip`, `zstd`, `xz`, `zip`/`unzip`, read-only `git`, and everyday `jq` run automatically in every mode.
- **`--quick`** (`BLOODSH_QUICK=1`): Skips extra compatibility checks for maximum speed.
- **`--compact`** (`BLOODSH_COMPACT=1`): Trims repetitive file listings and grep output in shell mode to save tokens.

---

## Commands

| Command | What it does |
|---|---|
| `bloodsh` | Starts the MCP server over stdio (your AI app launches this automatically) |
| `bloodsh --version` | Prints the installed version |
| `bloodsh --benchmark` (`--bench`) | Runs a self-contained speed test (`[--runs N] [--json]`) on a temp fixture & private daemon |
| `bloodsh --update [--check]` | Checks GitHub Releases, verifies SHA-256, and runs `bloodsh-setup.exe --install` |
| `bloodsh --stats [24h\|7d\|all\|--clear]` | Shows command counts, timing, turns folded, and bytes saved (`--clear` resets logs) |
| `bloodsh --report [--clear]` | Shows top `--strict-nobash` refusal reasons + redacted shapes (`--clear` resets log) |
| `bloodsh --start` / `--stop` / `--status` | Controls the background shell daemon (auto-starts on demand, idles out after 30 min) |
| `bloodsh -c "cmd"` / `bloodsh-sh -c "cmd"` | Runs a single command like `bash.exe -c` (`bloodsh-sh.exe` starts faster) |

---

## Documentation

- [**`AGENTS.md`**](AGENTS.md) — Quick-start guide for AI agents (auto-install, tool tips, exit codes, env vars)
- [**`docs/reference.md`**](docs/reference.md) — Deep dive: Shell stand-in, DSH sandbox, `--strict-nobash` matrix, `--bloody` bundled tools, daemon details, env vars, and building from source
- [**`docs/benchmarks.md`**](docs/benchmarks.md) — Full 10-command direct matrix, 8-command burst numbers, and all 4 harness tables

## License

[MIT](LICENSE)
