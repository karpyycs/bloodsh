# bloodsh Reference

Detailed behavior for the shell stand-in, compact mode, daemon, quick mode, `--strict-nobash`, `--bloody`, environment variables, and building from source.

## As Your Agent's Shell (`bloodsh-sh.exe` / `sh\bash.exe`)

Open `bloodsh-setup.exe`, go to the Shell tab, and click Install next to your app:

| App | Where `bloodsh-setup` configures it |
|---|---|
| Claude Code | `CLAUDE_CODE_SHELL` in `~/.claude/settings.json` (powers both Claude Code CLI and Claude Desktop's Code tab; Claude Desktop's regular chat app only supports MCP) |
| OpenCode | Its shell config |
| Pi | `"shellPath"` in `~/.pi/agent/settings.json` |
| DSH (DeepSeek Harness) | Small plugin in `~/.bloodsh/dsh` wired into `~/.dsh/cordis.patch.yml` (or `$DSH_HOME`) |
| Antigravity (MCP) | Writes `mcp_config.json` with `"timeoutSeconds": 600` and `"tools": {"run": {"eager": true}, "run_batch": {"eager": true}}` so both tools load eagerly on turn 1 |
| Any other app | Click "Copy path" at the bottom of the Shell tab and paste `...\sh\bash.exe` |

All shell apps point at `sh\bash.exe` (a copy of `bloodsh-sh.exe` under a name every harness accepts; Claude Code requires `bash`/`sh`, and OpenCode tells its model which shell it has from the executable name).

### DSH Low-Integrity Sandbox
DSH runs its shell plugin inside Windows's Low-integrity sandbox, where Git's MSYS2 binaries cannot start. `bloodsh` runs an isolated in-sandbox daemon per command, and because `diff`, `tar`, `gzip`, `zstd`, `xz`, `zip`/`unzip`, read-only `git`, and everyday `jq` all run in-process, they work directly inside the sandbox. Anything that truly requires an unsandboxed program is refused cleanly so DSH can prompt for permission. Agents using DSH's persistent terminal keep PowerShell.

### Windows Command-Line Quoting and `/tmp` Paths
By default, `bloodsh-sh.exe` decodes its command line using standard Windows `CommandLineToArgvW` rules (so paths like `C:\bloodsh` and Python strings ending in backslashes are not mangled by MSYS2's backslash-halving). Set `BLOODSH_MSYS_ARGV=1` to restore exact MSYS2 argv decoding. Arguments starting with `/tmp` are translated to the Windows temp directory when invoking native Windows programs.

## Compact Mode (`--compact` and MCP Default)

MCP mode compacts output automatically (disable with `BLOODSH_PLAIN=1`). Shell mode enables compaction with `--compact`, `BLOODSH_COMPACT=1`, or the `compact` flag file in `~/.bloodsh/`. Pipes and file redirects never see compacted output; only text shown back to the agent is compacted.

Behavior as of `0.18.0`:
- **Compact before fit (MCP):** `compact()` runs before the 8.9 KB inline size limiter (`fit()`) in `run`, `run_batch`, and log-cut helpers, so ~10 KB `ls -la` or `grep -rn` outputs that compact under 8.9 KB return whole in 1 turn with zero disk spills.
- **Directory and match grouping:** `ls -l` rows keep only size, timestamp, and name (`/` for dirs, `*` for executables); `grep`/`rg` line-numbered hits (`-n`/`--line-number`) group by file; path lists from `ls`, `find`, `fd`, `git ls-files`, `git diff --name-only`/`--name-status`, and `grep -l`/`rg --files` group consecutive entries sharing a folder prefix of at least 4 chars (`src/`, `tests/`, `docs/`).
- **Long `git status`:** drops static `(use "git ...")` tutorial hints, trims parenthetical hints on footer lines, and groups >=3 consecutive entries sharing a folder prefix. Short and porcelain forms (`-s`, `--short`, `--porcelain`) are left untouched.
- **Passing test streaks:** on recognized test runners (`pytest`, `python -m unittest`/`pytest`, `cargo test`, `go test`, `blood test`, `vitest`, `jest`, `npm`/`pnpm`/`yarn`/`bun test`), collapses runs of >=4 consecutive passing lines into `[N passing tests omitted]` and pure dot-progress lines (>=20 dots with zero `F`/`E`/`s`/`x`) into `[N passing tests]`. Small outputs (<12 lines without dot lines) stay untouched.
- **Build/install progress:** on `cargo build`/`check`/`clippy` and `pip`/`npm`/`pnpm`/`yarn` install, collapses runs of >=4 consecutive progress lines (`Compiling`, `Downloading`, `Checking`, `Fresh`, `Collecting`, `Using cached`, `Requirement already satisfied`) into `[N build/install steps omitted]`.
- **Safety rules:** any line containing failure, error, warning, panic, traceback, exception, assertion, `note:`, `-->`, or summary markers is never omitted. Pipelines filtered through `grep` or `rg` skip test/build compaction so filtered results remain verbatim.

## Background Daemon

When your app runs `sh\bash.exe`, it talks to a background `bloodsh.exe` over a per-user Windows named pipe:
- If an MCP `bloodsh.exe` is already running, shells share it (and its in-memory `scan.c` file cache) automatically.
- Otherwise `bloodsh-sh.exe` auto-starts `bloodsh.exe --daemon`, which exits automatically after 30 idle minutes.
- Run `bloodsh --start` (or toggle the Daemon switch in `bloodsh-setup.exe` -> Settings) to keep a persistent daemon alive outside your editor's process tree, especially helpful if your harness kills failed commands via a Windows Job Object.
- Running `bloodsh-setup.exe` or `bloodsh --update` automatically stops a running `--daemon` gracefully before replacing binaries (without touching live MCP servers in open editors), then restarts it on the new binary.

## Quick Mode (On by Default)

Quick mode is on unless you turn it off. It skips extra Bash compatibility checks so a command can run here without asking Bash first: for example, `/c/...` words are turned into `C:\...` here instead of by Bash, and in MCP mode a binary file that matches `grep` is not named. For most commands the answer is the same either way; the differences are at the edges.

To run those checks anyway, use `--exact`, or `bloodsh-setup.exe --shell-exact on` (which writes the file `exact` beside `bloodsh.exe`), or set `BLOODSH_QUICK=0` or `BLOODSH_QUICK=exact`. `BLOODSH_QUICK=1`, `BLOODSH_QUICK=quick`, and `--quick` are still accepted and change nothing, so older scripts keep working. `BLOODSH_QUICK=off` is separate: Git Bash does everything. `--strict-nobash` always runs quick, with or without `--exact`.

## No-Bash Mode (`--strict-nobash`)

With `--strict-nobash` (or `BLOODSH_NOBASH=1`, or the file `nobash` beside `bloodsh.exe`, or `bloodsh-setup.exe --shell-nobash on`), `bloodsh` never starts Git Bash. Anything only real Bash can do fails with exit code `199` (`2` for syntax errors, including unclosed `$'...'` trailing-backslash literals):

```text
bloodsh (--strict-nobash): trap INT (set BLOODSH_NOBASH=0 to allow Git Bash)
```

`BLOODSH_NOBASH=0` in the process environment overrides the flag and settings file (inline `BLOODSH_NOBASH=0 cmd` inside a strict command string is refused).

### Supported Natively (Zero Git Bash)
- Shell language: pipelines, `&&`/`||`, `;`, loops (`for`, `while`, `until`, `for ((i=0; i<n; i++))`, bounded `while read ... | ...` pipelines), functions, subshells `( ... )` and `{ ...; }`, `$(...)`, `(( ... ))` arithmetic, ANSI-C `$'...'` escapes including `\x`, `\u`, and `\U`, indexed arrays (`a=()`, `a+=()`, `${a[@]:s:l}`, `${a[-1]}`, sparse `a[5]=x`, `${!a[@]}`, `${#a[i]}`, `${a[@]/p/r}`), associative arrays (`declare -A`, `${m[k]}`, `${!m[@]}`, `[[ -v m[k] ]]`), `${x:a:b}`, `${x:=word}` / `${x:?msg}`, `[[ =~ ]]` + `BASH_REMATCH`, `[[:class:]]` and `[a-z]*` globs, `trap ... EXIT`, `PIPESTATUS`, `$BASH_VERSION`, `$BASH_SOURCE`, `$SHELL`, `$PATH`, `BLOODSH_EXE` assignment, external Windows env vars (`$LOCALAPPDATA`, `$APPDATA`, `$USERPROFILE`, `$COMSPEC`, `$PROGRAMFILES`, `$SYSTEMROOT`, `$WINDIR`, `$TEMP`/`$TMP`), CRLF stripping.
- Builtins and redirection: `export PATH=...` and inline `PATH=... cmd` (shell and MCP), `export SHELL=...`, `env [-i] [-u NAME] [KEY=VAL]... [cmd]` and `env | grep ...` (shell and MCP), `exec <cmd>`, `getopts`, `mapfile`/`readarray`, `type`, `time` / `time -p`, `set -e`/`-u`/`-x`/`-o pipefail` (with `$PS4`), `which -a`, `sleep`, `timeout` (incl. `0.5s`, and Git's GNU `timeout.exe` for options such as `-k`, `-s`, `--signal`), `` `...` `` command substitution (POSIX backslash rules, quoted ones stay text), read-only `find` fallback to Git's `find.exe` for forms ours declines (`-delete`, `-exec`, `-fprint` and their kin stay refused), `cd` with Windows paths, drive roots and `cd -`, `python3` through `python` when only the Store alias is on PATH, redirect-only steps (`> file`, `< file`), missing `< file` returning Bash's exit `1`, `< <(...)`, and `<(...)` as a file operand for read-only tools (`diff`, `comm`, `grep`, `sort`, `awk`, `sed`, `cat`, `paste`, `wc`, etc.).
- Scripts and Windows tools: `.cmd`/`.bat` arguments with `=`, `,`, `;`, and spaces (`npm ls -g --depth=0`), `/tmp` path translation for native Windows programs, `rg` with URLs/drive/`/tmp`/MSYS paths, `bash x.sh` / `sh -c "..."` / `./x.sh`, `xargs`/`find -exec sh -c`, extensionless `#!` scripts on `PATH` (`#!/bin/sh`, `#!/usr/bin/env python`, etc.), and >4 MB piped stdin to external programs.
- In-process tools: `grep` (including GNU long flags and `--`, via `scan.c` cached search + Git `grep.exe` fallback on declined forms), `ls` (with Git `ls.exe` fallback), `find`, `sed` (with Git `sed.exe` fallback), `diff` (`pkg/diff`), `tar`/`gzip`/`gunzip`/`zcat`/`zstd`/`unzstd`/`zstdcat`/`xz`/`unxz`/`xzcat`/`zip`/`unzip` (`pkg/tar`, `pkg/zip`, `pkg/xz`, `std.compress`), read-only `git` (short and long `status`, `rev-parse`, `branch`, `log`, `ls-files`, `diff` including `--stat`/`--shortstat`/pathspecs/CRLF worktrees with cached `.gitattributes` and worktree reads), everyday `jq`, `md5sum`/`sha1sum`/`sha256sum`/`sha512sum`, and read-only `usr/bin` utilities (`whoami`, `date`, `stat`, `sort`, `cut`, `uniq`, etc.).

### Still Refused in Strict Mode (Bash-Only)
- Signal traps (`trap ... INT`, etc.)
- Output process substitution `>(...)` and `<(...)` for non-whitelisted programs (`python`, `git`, `node`, `echo`, `join`)
- Background `&` jobs and `wait`
- Unbounded `while` loops piped to downstream commands (bounded `while read | ...` is supported)
- Non-ASCII regex/`[...]` classes
- >4 MB piped stdin into `read` or `$(...)`
- Unsupported bash CLI flags (`-i`, `-x`, `--version`)

### Refusal Log (`--report`)
Every strict refusal is appended to `~/.bloodsh/refused.log` (keeping the last 200 entries; disable with `BLOODSH_REFUSED_LOG=off`). It never stores arguments, paths, URLs, secrets, or quoted text, only the command shape:

```text
--- BLOODSH ERROR 199 ---
time:     2026-12-31T18:00:00Z
version:  0.18.0
source:   shell
settings: quick, compact, nobash
exit:     199
reason:   trap INT
shape:    trap <arg>
```

## Bloody Mode (`--bloody`, Experimental)

Bloody mode is turned on from the command line or environment (`--bloody`, `BLOODSH_BLOODY=1`, the file `bloody` beside `bloodsh.exe`, or `bloodsh-setup.exe --shell-bloody on`); the setup app's Settings tab has no switch for it. `bloodsh` runs its own in-process built-ins first, then prefers these [Blood](https://github.com/anomalyco/blood) native Windows apps over Git's MSYS2 programs:

- Core, in `tools/` and in the default installer: `rg`, `awk`, `jq`
- Bloody pack, in `tools/bloody/`: `sed`, `diff`, `wc`, `du`, `fd`, `bat`, `bcsv`, `btoml`, `sqlite3`, `sd`, `loc`, `fzf`, `bmd`, `bbench`, `bproto`, `bpm`, `bhash`, `b3sum`, `sort` (`bsort`), `bgrep`

Get or remove the pack with:

```sh
bloodsh --bloody-install   # downloads this version's pack, checks its SHA-256, unpacks it into tools\bloody
bloodsh --bloody-remove    # removes the pack and the bloody flag file
```

`--bloody-install` writes the `bloody` flag file too, so bloody mode is on once it finishes. With bloody mode on and no pack installed, `bloodsh --status` and `bloodsh --report` note this and point at `--bloody-install`; nothing fails, and core/Git tools are used instead.

Notes:
- `grep` stays `bloodsh`'s own search first and Git's `grep` on decline. `bgrep` is its own command: it takes `rg`'s flags and regexps, not GNU `grep`'s, so it is not used as `grep`.
- `cat` and `find` are not remapped either: `bat`'s `-n`/`-A` spellings differ from `cat`'s, and `fd`'s arguments differ from `find`'s. Forms our built-ins decline still go to Git's `cat`/`find`.
- `sort` runs `bloodsh`'s in-process sort first, falling back to `bloody/sort.exe` (`bsort`) in `--bloody` mode.
- `bhash` hashes BLAKE3 by default (`--sha256` for SHA-256). In `--bloody` mode, `b3sum` maps to `bhash` and a skipped `sha256sum` becomes `bhash --sha256`. `md5sum`/`sha1sum`/`sha512sum` stay as they are.
- `bloodsh-setup.exe` stores its core payload as a single gzip stream (`BLOODSH2` trailer, ~10 MB), while remaining backwards-compatible with `BLOODSH1`.

## Environment Variables

| Variable | Effect |
|---|---|
| `BLOODSH_NOBASH=1\|0` | Toggle `--strict-nobash` (`0` overrides flag and `nobash` file) |
| `BLOODSH_QUICK=0\|1\|exact\|off` | Quick is on by default; `0`/`exact` turn it off (`--exact` checks), `off` forces everything through Git Bash |
| `BLOODSH_COMPACT=1\|0` | Toggle `--compact` in shell mode |
| `BLOODSH_PLAIN=1` | Disable MCP output compaction |
| `BLOODSH_BLOODY=1\|0` | Toggle `--bloody` bundled Blood tools |
| `BLOODSH_MSYS_ARGV=1` | Decode `bloodsh-sh.exe` argv with MSYS2 backslash-halving rules |
| `BLOODSH_GIT=<path>` | Explicit Git for Windows directory if auto-detection fails |
| `BLOODSH_PIPE=<name>\|off` | Override the daemon named pipe (or `off` to bypass the daemon) |
| `BLOODSH_STATS=<path>\|off` | Redirect or disable stats logging |
| `BLOODSH_REFUSED_LOG=<path>\|off` | Redirect or disable strict-mode refusal logging |
| `BLOODSH_UPDATE_URL=<url>` | Override the GitHub Releases API URL used by `bloodsh --update` and `--bloody-install` |

## Building & Testing from Source

Requires Windows 64-bit, Git for Windows, LLVM/Clang (`clang.exe`), Python 3, and Blood `0.0.26` (pinned in `package.blood` / `package.lock`). For bundled tools, `BLOOD_SRC` should be a Blood checkout at the `BLOOD_COMMIT` pinned in `.github/workflows/release.yml`: a newer checkout may not build with `0.0.26`.

```sh
# Fast local build & unit tests
sh build.sh
blood test

# Full release gate: builds every tool in tools/manifest.txt, the core installer,
# runs every parity/e2e/sandbox suite, checks vcruntime140-free binaries, and
# produces dist/bloodsh-<ver>-windows-x64.zip and dist/bloodsh-bloody-<ver>-windows-x64.zip
BLOOD_SRC=/c/blood-src sh package.sh

# Full direct + 4-harness mock-LLM benchmark
python tests/bench.py
python tests/bench.py --direct
python tests/bench.py --harnesses --harness claude --harness pi

# Generate Winget v1.6 manifests for a release
python packaging/winget.py <version> <bloodsh-setup.exe-sha256> [outdir]
```
