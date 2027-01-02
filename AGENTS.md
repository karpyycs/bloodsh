# AGENTS.md - bloodsh

`bloodsh` is a fast Windows shell and MCP server for AI coding agents. It handles common shell commands, pipes, loops, arrays, regex, and searches natively without spawning slow Git Bash processes on Windows.

## Installing bloodsh for Yourself (Windows 64-bit + Git for Windows)

Download `bloodsh-setup.exe` from the latest GitHub Release (`karpyycs/bloodsh`) and run it silently from the CLI, no GUI clicks needed:

```sh
bloodsh-setup.exe --list                    # see detected MCP apps
bloodsh-setup.exe --install                 # install MCP in all detected apps (or pass app name)
bloodsh-setup.exe --shell-list              # see detected shell-shim apps (opencode, Claude Code, DSH, Pi)
bloodsh-setup.exe --shell-install           # point their built-in shell to ~/.bloodsh/sh/bash.exe
bloodsh-setup.exe --shell-path              # print ~/.bloodsh/sh/bash.exe for unlisted apps & protect it from cleanup
bloodsh-setup.exe --shell-clear-manual      # remove the manual-path marker once unlisted apps stop using it
```

Settings (written as empty flag files in `~/.bloodsh/`, shared by MCP and shell):

```sh
bloodsh-setup.exe --shell-exact on|off      # run every Bash compatibility check (quick is on by default; BLOODSH_QUICK=0 does the same)
bloodsh-setup.exe --shell-quick on|off      # kept as the inverse of --shell-exact, so older scripts still work
bloodsh-setup.exe --shell-nobash on|off     # strict mode: never spawn Git Bash (unsupported syntax -> exit 199)
bloodsh-setup.exe --shell-compact on|off    # compact listings, grep, git status, and passing test/build output in shell mode (turn OFF for Code Mode JS scripts); the one mode switch in setup Settings beside Daemon
bloodsh-setup.exe --shell-bloody on|off     # experimental: prefer bundled Blood tools (jq, sed, diff, ...) over Git MSYS2 tools; BLOODSH_BLOODY=0 beats flag/file. Install the pack via `bloodsh --bloody-install`
```

After installing:
- **opencode:** `--install opencode` also writes a native plugin (`~/.config/opencode/plugins/bloodsh.js`, from `agent/opencode/`) that adds `bloodsh_run` and `bloodsh_run_batch` backed by one persistent `bloodsh.exe`, with no shell process spawned per tool call. The plugin hides the duplicate `bloodsh` MCP entry from the live config; the entry in `opencode.json` stays as a fallback. Run `opencode service restart`, and run `bloodsh --start` before coding so the daemon lives outside opencode's per-command Windows Job. For Code Mode, set `OPENCODE_EXPERIMENTAL_CODE_MODE=1` (older builds: `"experimental": { "full_codemode": true }`); code scripts call `tools.bloodsh.run` / `tools.bloodsh.run_batch`.
- **Claude Code:** restart Claude Code. Works with both standard Bash and `CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1`.
- **DSH (DeepSeek Harness):** `--shell-install dsh` adds a plugin (`~/.bloodsh/dsh`) through `$DSH_HOME/cordis.patch.yml` (default `~/.dsh`); restart DSH. The `pwsh` tool becomes `bash`. In DSH's sandbox, commands always run in strict mode (Git Bash cannot start there): on exit `199`, rewrite the command or retry it with `sandbox_permissions`. MCP (`--install dsh`) is separate and works alone or together with it.
- **Antigravity:** built-in `run_command` is hardcoded to PowerShell 5.1 on Windows; install MCP (`--install antigravity`) and use `bloodsh` MCP tools (`run`, `run_batch`) instead of `run_command`. `bloodsh-setup.exe` writes `"timeoutSeconds": 600` and marks both `run` and `run_batch` as `"eager": true` so they load on turn 1 without extra schema reads.

## Daemon & CLI Controls

Nothing auto-starts with Windows. Commands use `~/.bloodsh/bloodsh.exe` (on `PATH`):

```sh
bloodsh --start                 # start background daemon (stays alive until --stop)
bloodsh --status                # show daemon PID and active settings files (quick, compact, bloody, nobash, exact), plus a note when bloody is on without its pack
bloodsh --stop                  # drain in-flight commands (up to 10s) and stop daemon + child processes
bloodsh --version               # print installed version
bloodsh --stats [24h|7d|all|--clear] # show command counts, timing, token savings, and bundled-Blood-tool (bloody) use when > 0; --clear empties that log
bloodsh --report                # print top strict-mode refusal reasons + last 20 redacted entries for GitHub issues
bloodsh --report --clear        # empty ~/.bloodsh/refused.log
bloodsh --benchmark [--runs N] [--json] # --bench: Git Bash vs bloodsh shell (private daemon) vs in-process, median ms + burst; own temp fixture/daemon, removed after. Add --bloody to time the experimental tools
bloodsh --update [--check]      # check GitHub Releases; without --check download bloodsh-setup.exe, verify its SHA-256, run --install (BLOODSH_UPDATE_URL overrides)
bloodsh --bloody-install        # download this version's bloody pack zip, verify its SHA-256 (asset digest or SHA256SUMS.txt), unpack into ~/.bloodsh/tools/bloody, turn bloody on
bloodsh --bloody-remove         # remove the bloody pack and the bloody flag file
```

## Using bloodsh Effectively

- **MCP mode (`run` / `run_batch`):** batch 2+ independent reads, searches, or checks into one `run_batch` call; join dependent steps with `&&` in one command. Always pass `cwd` (absolute path).
- **Compact output (default in MCP, opt-in via `--compact` in shell):** MCP compacts output before applying the 8.9 KB inline cutoff, so ~10 KB `ls -la`/`grep -rn` outputs return whole in 1 turn with zero disk spills. Long `git status` drops static `(use "git ...")` hints and groups same-dir entries; `find`/`fd`/`git diff --name-only`/`--name-status` group prefixes >=4 chars (`src/`, `tests/`); noisy passing test/build streaks collapse while keeping 100% of failures, tracebacks, warnings, summaries, and `grep`/`rg`-filtered pipelines verbatim. Set `BLOODSH_PLAIN=1` (MCP) or `BLOODSH_COMPACT=0` (shell) for raw bytes.
- **Long builds/tests (>2 min):** raise `timeout_ms` (default `120000`).
- **Dev servers or interactive web logins (`gh auth login --web`):** call `run` with `keep: true` and a short `timeout_ms` (e.g. `5000`); read continued output from the log path printed in `[still running ...]`.
- **Cut MCP output:** the reply names the saved file path in `%TEMP%\bloodsh`; inspect ranges with `sed -n '300,400p' file`.
- **Shell mode (`sh\bash.exe`):** avoid spawning a program once per file inside a loop; pass all files at once (e.g. `node check.js src/*.ts`).

## Error Codes & Troubleshooting

- **Exit `199` (`bloodsh (--strict-nobash): <reason> (set BLOODSH_NOBASH=0 to allow Git Bash)`):**
  Strict No-Bash mode is active and the command used a Bash-only feature. Every strict refusal is also automatically logged (redacted, zero command text or secrets) to `~/.bloodsh/refused.log` and summarized by `bloodsh --report`.
  - **Supported natively (no Bash):** pipes, loops (incl. bounded `while read ... | ...`), functions, `$(...)`, `(( ... ))`, `for ((i=0; i<n; i++))`, ANSI-C `$'...'` escapes (`\x`, `\u`, `\U`), indexed arrays (`a=()`, `a+=()`, `${a[@]:s:l}`, `${a[-1]}`, sparse `a[5]=x`, `${!a[@]}`, `a[i]+=x`, `${#a[i]}`), associative arrays (`declare -A m`, `m[key]=v`, `${m[key]}`, `${!m[@]}`, `[[ -v m[key] ]]`), `trap ... EXIT`, `${x:a:b}`, `${x:=word}` / `${x=word}`, `[[ =~ ]]` + `BASH_REMATCH`, `[[:class:]]` and `[a-z]*` globs, `PIPESTATUS`, `$BASH_VERSION`, `$SHELL`, `exec <cmd>`, reading/changing `$PATH` (`export PATH="/c/dir:$PATH"`, inline `PATH=... cmd`, in MCP mode too), `BLOODSH_EXE` assignment, `env` / `env -u ...` / `env | grep ...` in MCP mode too, missing `< file` returning Bash's exit 1, Windows variables (`$LOCALAPPDATA`, `$APPDATA`, `$USERPROFILE`, `$TEMP`, ...), `export SHELL=...`, `sleep`, `timeout` (incl. `0.5s`, and Git's own `timeout.exe` for its options such as `-k` and `--signal`), `` `...` `` command substitution (with `\$`, `` \` `` and `\\` inside, and only where unquoted or in double quotes), read-only `find` forms ours declines (through Git's `find.exe`; `-delete`, `-exec`, `-fprint` and their kin stay refused), `cd` with Windows paths, drive roots (`/c`, `C:`, `cd ..` to one), `-L`/`-P`/`-e` and `cd -`, and `python3` where PATH has only the Microsoft Store alias (through `python`), `getopts`, `mapfile`/`readarray`, `type`, `time`, `set -x`, redirect-only steps (`> file`), `$BASH_SOURCE`, array transforms (`${a[@]/p/r}`), `.cmd` words containing `=`/`,`/`;`, `/tmp` path translation for native Windows programs, `rg` with URLs/drive/`/tmp`/MSYS paths, GNU `grep` long flags and `--`, in-process `tar`/`gzip`/`gunzip`/`zcat`/`zstd`/`unzstd`/`zstdcat`/`xz`/`unxz`/`xzcat` (incl. `tar -J`), `zip` (`-r`/`-q`/`-j`/`-0`) and `unzip` (`-l`/`-p`/`-q`/`-o`/`-d`, member filters; `..`/absolute members refused), in-process read-only `git` (short and long `status`, `rev-parse`, `branch`, `log`, `ls-files`, `diff` incl. `--stat`/`--shortstat`/pathspecs/CRLF worktrees), everyday `jq`, in-process `diff` and `md5sum`/`sha1sum`/`sha256sum`/`sha512sum`, Git `usr/bin` tools, `< <(...)` and `<(...)` as a file operand for read-only tools, `bash x.sh` / `sh -c "..."` / `./x.sh`, `timeout 5 $prog`, and >4 MB piped stdin to external programs.
  - **Refused in strict mode:** signal traps (`trap ... INT`, etc.), `>(...)`, `<(...)` for non-whitelisted programs (`python`, `git`, `node`, `echo`, `join`, ...), unbounded `while` loops piped downstream, background `&` jobs, non-ASCII regex/`[...]`, >4 MB piped stdin into `read`/`$(...)`, and unsupported bash flags (`-i`, `-x`, `--version`).
  - **How to recover:** rewrite the command using supported syntax (e.g., use a temp file where `<(...)` is refused), or, only if the user allows Git Bash, set `BLOODSH_NOBASH=0` in the process environment before launching `bash`/`bloodsh` (inline `BLOODSH_NOBASH=0 cmd` inside a strict-mode command string is refused) or turn strict mode off (`bloodsh-setup.exe --shell-nobash off`).
- **Exit `2` (`syntax error ...`):** malformed shell syntax (unclosed quote, unclosed `$'...'` trailing backslash, `if` without `fi`, etc.). Fix the command syntax.
- **Exit `255` (`lost the connection`):** the background daemon exited mid-command, usually because opencode terminated a failed command's Windows Job Object that had auto-started the daemon. Fix: run `bloodsh --start` outside opencode (or turn on the daemon in `bloodsh-setup.exe` -> Settings), then re-run if safe.
- **Exit `124`:** `timeout` limit expired. Raise the duration.
- **Exit `126` / `127`:** path is a directory (`126`) or command not found (`127`), matching Git Bash.
- **Unexpected compacted `ls`/`find`/`grep`/`git status`/test lines in scripts:** `compact` mode is on (`~/.bloodsh/compact`). Set `BLOODSH_COMPACT=0` in the process environment before launching `bash`/`bloodsh`, or disable Compact shell output in Settings.

## Environment Overrides (Always Beat Setting Files)

Set these in the process environment before launching `bash`/`bloodsh` (not as inline assignments inside a strict-mode command string):

- `BLOODSH_BLOODY=0|1` - disable (`0`) or enable (`1`) bloody mode (bundled Blood tools first; the pack itself comes from `bloodsh --bloody-install`)
- `BLOODSH_NOBASH=0|1` - force-allow Git Bash (`0`) or force strict mode (`1`)
- `BLOODSH_QUICK=0|1|exact|off` - quick mode is on by default: `0`/`exact` (like `--exact` or the file `exact`) turn it off and run every Bash compatibility check, `1`/`quick` keep it on, and `off` bypasses bloodsh and sends everything to Git Bash. `--quick` alone is still accepted
- `BLOODSH_COMPACT=0|1` - disable (`0`) or enable (`1`) compact shell output
- `BLOODSH_PLAIN=1` - disable MCP output compaction
- `BLOODSH_MSYS_ARGV=1` - read `bloodsh-sh.exe`'s command line the MSYS2 way Git Bash does (halve `\\` in quotes); the default is standard Windows quoting, so backslashes in paths and `python -c "print('C:\')"` survive
- `BLOODSH_STATS=off|<path>` - disable or redirect stats logging
- `BLOODSH_REFUSED_LOG=off|<path>` - disable or redirect strict-mode refusal logging (default `~/.bloodsh/refused.log`)
- `BLOODSH_GIT=<path>` - explicit Git for Windows folder if auto-detection fails
- `BLOODSH_UPDATE_URL=<url>` - where `bloodsh --update` and `--bloody-install` read releases from, instead of GitHub's latest-release API
