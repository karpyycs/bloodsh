# bloodsh

A shell for AI agents on Windows, kind of like [fastsh](https://github.com/QwinkleTee/fastsh) but built in [Blood](https://github.com/anomalyco/blood) and stripped down to the basics. Your agent sends ordinary bash commands over MCP, and bloodsh handles the common ones itself instead of spinning up Bash every time. Anything it's unsure about gets handed to real Git Bash.

- **It's fast.** Bash is slow to start on Windows, so bloodsh mostly avoids starting it.
- **It batches.** The agent can fire off a pile of commands at once and get one reply back with everything.
- **It's small.** Just two tools: `run` and `run_batch`.
- **It's light on tokens.** Lists name each folder once, `ls -l` drops the columns nobody reads, and long output gets cut, with the full thing saved to a file. About 25% fewer tokens than fastsh over 82 real calls.
- **It gives the same answers as Bash.** Over 14,000 test commands are checked against real Git Bash.

## Speed

These numbers are measured fresh by `python tests/bench.py` on Windows 11 Pro (Intel Core i5-14400F, 32 GB RAM): median milliseconds over 7 runs after 1 warm-up, in this repo. The shell modes talk to a warm daemon on its own pipe, so no other bloodsh is involved.

| command | Git Bash | PowerShell | bloodsh shell | bloodsh strict | bloodsh compact | bloodsh bloody | MCP `run` |
|---|---|---|---|---|---|---|---|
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

8 independent commands at once (median wall time): Git Bash 1321.4 ms, PowerShell 8294.8 ms, bloodsh shell 12.9 ms, strict 13.4 ms, compact 13.0 ms, bloody 13.2 ms, MCP `run` in parallel 7.5 ms, and MCP `run_batch` (all 8 in one call) 10.7 ms. That one call sent 7144 bytes back instead of the 13549 bytes Git Bash printed for the same 8. Compact listings are smaller too: `ls -la` comes back as 1829 bytes instead of the raw 3804, and the `find` listing as 1475 instead of 1711.

Two rows deserve a note. The recursive `grep` scans the whole checkout, binaries included, in every mode. The shell's own search (`scan.c`) keeps text files in memory and sieves binary ones, so after the first look it answers straight from there, binary matches included: it collects every matching binary file and says so in grep's own words instead of handing the search to Git's grep (7.9 ms in the shell modes, one walk for text and binary hits alike). MCP grep (ripgrep) takes 4.4 ms because it skips binary files outright. `diff` with `<(...)` runs in-process in every mode (5.0 ms in the shell modes, 1.8 ms over MCP; it was 32.0 ms spawning Git's diff and 14.3 ms in bloody mode spawning `bdiff`). `git status` and `jq` also run in-process now: read-only git via `pkg/git` (6.9 ms in the shell modes, 3.8 ms over MCP) and the everyday `jq` subset (3.8 ms in the shell, 0.1 ms over MCP), with anything they cannot do exactly falling back to the real programs. The `jq` row is that subset answering in the bloodsh columns; Git Bash and PowerShell have no `jq` here and pay only for saying so.

Older context, from 164 tool calls that AI models actually made: bloodsh totalled 7.5 s (typical call 36 ms) against fastsh's 26.3 s (94 ms). fastsh still wins on searching big folders it has not seen yet, but it leaves binary files out and bloodsh doesn't.

Try it yourself (needs Python and Git for Windows):

```sh
python tests/bench.py            # the matrix above, plus the harnesses below
python tests/bench.py --direct   # only the direct matrix
python tests/speed.py            # the quick two-way version: Git Bash against MCP
```

### In the harnesses, with a mock LLM (zero API cost)

Part B of the bench drives the real opencode, Claude Code, DSH and Pi binaries against a tiny local mock LLM server that answers in under a millisecond, so no API key or network is involved and wall time is harness overhead plus tool execution only. The mock replays one fixed repo inspection: list the files, grep for TODOs, read the first 40 lines of the README, check `git status` and the last 5 commits, and diff two slices of the README. Medians of 3 runs; "turns" are LLM calls and "tool bytes" are the tool output handed back to the model. Configs are isolated in temp homes (`XDG_CONFIG_HOME`, `CLAUDE_CONFIG_DIR`, `DSH_HOME`, `--agent-dir` for Pi), so your real settings are never touched.

opencode v2.7.0:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh | 3424 | 7 | 12113 | yes |
| bloodsh Shell only | 1920 | 7 | 12113 | no |
| Shell + `full_codemode` | 1344 | 2 | 12796 | no |
| bloodsh MCP only (`run_batch`) | 1183 | 2 | 9803 | no |
| Shell + MCP (`run` x6) | 1582 | 7 | 9622 | no |

Claude Code 2.1.358:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh | 2206 | 7 | 12107 | yes |
| bloodsh Shell only | 570 | 7 | 12107 | yes |
| Shell + MCP (`run_batch`) | 378 | 2 | 9803 | no |

DSH 0.4.0-rc.1:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh (pwsh) | 4380 | 7 | 15451 | no |
| bloodsh Shell plugin | 3211 | 7 | 11297 | no |
| Shell + MCP (`run_batch`) | 1583 | 2 | 7038 | no |

Pi 1.12.0:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh | 2102 | 7 | 12113 | yes |
| bloodsh Shell only | 459 | 7 | 12113 | no |
| Shell + MCP codemode (`run_batch`) | 577 | 2 | 6596 | no |
| Shell + MCP direct (`run` x6) | 625 | 7 | 9622 | no |
| Shell + MCP direct (`run_batch`) | 581 | 2 | 6546 | no |

How to read these: the scripted choices are one shell call at a time (7 turns), one Code Mode `execute` running all 6 checks in parallel with `Promise.all` (2 turns), one MCP `run_batch` (2 turns), and for opencode's and Pi's Shell + MCP rows, six single MCP `run` calls to show that path (a model may batch there too). Pi offers MCP tools in two ways: inside its built-in `codemode` sandbox (its default exposure, as installed by bloodsh-setup; the bench calls `tools.mcp__bloodsh__run_batch` there) or as top-level `mcp__bloodsh__run` tools with `direct` exposure. Batching is what cuts turns from 7 to 2; MCP compacting is what cuts the bytes (12113 down to 9803 for opencode), while Code Mode's JSON-wrapped results make its bytes slightly higher (12796) even though it is faster. Wall time includes each harness starting up (about 1-2 s for opencode's standalone server), which compresses the differences next to the direct table; DSH, whose default is PowerShell, shows the plainest before/after. Shell-only still pays harness startup, but it is well ahead of no bloodsh now: Claude Code 570 ms against 2206 ms, OpenCode 1920 ms against 3424 ms, and Pi 459 ms against 2102 ms with no Git Bash started at all (the named-PWD wrapper and the in-process git and jq runs are part of that). "Git Bash started?" only says a Git `bash.exe` process appeared during the run; it does not mean the commands ran in Git Bash. Bloodsh fills its warm Git Bash pool lazily now: an MCP server or daemon whose commands all run natively never starts Git Bash at all — every MCP row above says no, as do OpenCode's shell rows — and the pool starts filling only after the first command that actually falls back to Git Bash. Claude Code's shell-only row still says yes, so a Git Bash starts somewhere in that configuration even though the same script over MCP starts none.

## Install

You'll need 64-bit Windows and [Git for Windows](https://git-scm.com/download/win).

1. Grab `bloodsh-setup.exe` from [Releases](https://github.com/karpyycs/bloodsh/releases) and open it.
2. Hit Install next to the apps you want it in.
3. Restart the app. opencode keeps running in the background, so use the Restart opencode button or run `opencode service restart`.

The MCP tab gives your agent a new tool. The Shell tab makes bloodsh the shell that opencode, Claude Code, DSH or Pi starts by itself. They work alone or together. The Settings tab has the switches for both.

Open it again to update or remove it. Every app has its own Uninstall button.

Using some other MCP client? Grab the zip and point it at `bloodsh.exe`. No arguments needed.

With [Scoop](https://scoop.sh) the zip installs straight from this repo:

```sh
scoop bucket add bloodsh https://github.com/karpyycs/bloodsh
scoop install bloodsh
```

`bloodsh --update` checks GitHub Releases for a newer version and installs it (verifying the installer's SHA-256 first); `bloodsh --update --check` only says whether one is there.

## As your agent's shell

Your agent already has a shell tool of its own, and it starts Bash for every command. bloodsh can be that shell, so everything the agent runs gets faster without a new tool. It takes `-c "command"` or a script just like Git's `bash.exe`, gives back the same output, errors and exit code, and gets the answer from a bloodsh that's already running.

Open `bloodsh-setup.exe`, go to the Shell tab and hit Install next to your app. Remove puts back the shell you had. It's never changed unless you ask.

| App | What the installer sets |
|---|---|
| opencode | `"shell"` in `opencode.json` |
| Claude Code | `CLAUDE_CODE_GIT_BASH_PATH` under `"env"` in `~/.claude/settings.json` |
| Pi | `"shellPath"` in its `settings.json` |
| DSH (DeepSeek Harness) | two rows in `~/.dsh/cordis.patch.yml` (or `$DSH_HOME`), for all of its profiles |

DSH has no setting for its shell, so it gets a small plugin, `~/.bloodsh/dsh`. Each agent that had the `pwsh` tool has `bash` instead, and those without a shell still have none. Restart DSH after installing or removing it. DSH's sandbox stays on, and Git Bash can't start inside it. What bloodsh can't do by itself is refused there, and DSH offers to ask you for a run without the sandbox. That includes Git's own `perl` (but not `tar`, `gzip` or `zstd`: those run in-process now, with no program to start). Agents with DSH's persistent terminal, like its Minimal preset, keep PowerShell.

They all get `sh\bash.exe`. That's the same program as `bloodsh-sh.exe`, under a name every app accepts: Claude Code only takes a shell called `bash` or `sh`, and opencode tells its model which shell it has by the file's name. For another app, hit Copy path at the bottom and paste it where that app asks for its shell. Claude Code's Shell setting (`~/.claude/settings.json`) powers both the Claude Code CLI and Claude Desktop's Code tab, while the Claude Desktop chat app only supports MCP.

In milliseconds, in this repo (`python tests/bench.py --direct`, median of 7 after a warm-up):

| | Git's `bash.exe -c` | `bloodsh-sh.exe -c` |
|---|---|---|
| `ls -la` | 63.6 | 4.5 |
| `cat README.md \| head -20` | 62.8 | 3.4 |
| `grep -rn "TODO" .` | 982.1 | 7.4 |
| `find . -maxdepth 2 -type f \| sort` | 63.5 | 3.7 |
| `awk '{print $1}' README.md \| sort \| uniq -c` | 63.8 | 3.6 |
| `mkdir`, `touch` and `rm` in one go | 110.8 | 4.1 |
| 8 different commands at once | 998.1 | 12.7 |

The `grep` row scans the whole tree, binaries included, and the shell answers it from its own cached search (see the [Speed](#speed) notes).

Good to know:

- Scripts for `sh` or `bash` up to 256 KB run in bloodsh too: `bash.exe build.sh a b`.
- What bloodsh can't do goes to real Git Bash, often to one that's already waiting. So does anything else you could give `bash.exe`, like `-i` or `-e -c`, and everything if bloodsh can't be reached.
- opencode's Code Mode, `"experimental": { "full_codemode": true }` in `opencode.json`, works with `sh\bash.exe` too: a script can start many commands at once with `Promise.all` and `tools.shell(...)`. Leave Compact shell output off with it, because scripts read that output.
- Don't want Bash at all? See [No Bash at all](#no-bash-at-all).
- Output is never shortened or changed. If you do want the shorter lists of files and matches from MCP mode, start it with `--compact`, set `BLOODSH_COMPACT=1`, or turn it on in the Settings tab (that puts a file named `compact` beside `bloodsh-sh.exe`). Leave it off if scripts read the output. `BLOODSH_COMPACT=0` always wins.
- Quick mode skips the extra checks, like `--quick`. Turn it on in the Settings tab (that puts a file named `quick` beside `bloodsh.exe`, usually `~/.bloodsh/quick`) or set `BLOODSH_QUICK=1`.
- The first command starts a small background program, `bloodsh.exe --daemon`, unless an MCP bloodsh is running that can do the job. Only your own Windows user can talk to it, and it closes after 30 minutes without a command (`BLOODSH_IDLE_MS` changes that). [You can start and stop it yourself.](#starting-and-stopping-it)
- opencode ends everything a failed command started. If that command had just started the background program, commands running at that moment lose it: most are run again by themselves, but one that may have changed something ends with `lost the connection` and exit code 255. Run that one again if it's safe to.
- `bloodsh -c "command"` does the same, just a little slower to start.
- `bloodsh-sh.exe` reads the command line it is given as Windows wrote it, with standard quoting: a backslash stands unless it runs up to a quote, so `C:\path` and `python -c "print('C:\')"` keep their backslashes, exactly as a command through MCP mode does. Git Bash, through MSYS2, halves every `\\` in quotes before Bash sees it; set `BLOODSH_MSYS_ARGV=1` for that older reading, if a script of yours relies on it.

## Starting and stopping it

Nothing starts with Windows. The background program only runs once a shell needs it, or when you start it:

```sh
bloodsh --start     # runs until you stop it
bloodsh --status    # whether it runs, and which settings are on
bloodsh --stop      # ends it and all that it started
```

The Settings tab has the same as Start and Stop buttons. Two times it helps:

- opencode: start it first. Then no failed command can take it down.
- Before a game or a PC check: stop it, and close the agents. `--stop` waits for the commands that still run, for up to 10 seconds. The next command an agent runs starts it again.

## No Bash at all

With `--strict-nobash` bloodsh never starts Git Bash. What it can't do itself ends with an error that says why, and exit code 199 (2 for a syntax error):

```
bloodsh (--strict-nobash): trap INT (set BLOODSH_NOBASH=0 to allow Git Bash)
```

It's off unless you turn it on: with the flag, with `BLOODSH_NOBASH=1`, or with No-Bash mode in the Settings tab. `BLOODSH_NOBASH=0` beats all of them.

- Works without Bash: pipes, loops, functions, `$(...)` with any program in it, `sleep`, `timeout` (also `timeout 0.5`), `$SHELL`, `exec <cmd>`, reading `$PATH` and the Windows variables Bash starts with (`$LOCALAPPDATA`, `$TEMP`, …), setting or exporting `SHELL`, changing `PATH` (`export PATH=...` and `PATH=... cmd`, over MCP too), `env` and `env | grep …`, and a `< file` that is not there ending the step with Bash's own message and exit code 1 instead of a refusal, and Bash's own errors and exit codes for things like a command that isn't there or `cd` into nothing. `env -u NAME KEY=VAL cmd`, `getopts`, `mapfile`, `type`, `time`, `set -x`, redirect-only steps (`> file`), `$BASH_SOURCE`, array transforms (`${a[@]/p/r}` and friends) and `.cmd` words containing `=` work too.
- Bash's own syntax works too: `(( i++ ))`, `for ((i=0; i<9; i++))`, indexed arrays with all their forms (`${a[@]:1:2}`, `${a[-1]}`, `a[5]=x`, `a+=(y)`), `${x:0:3}`, `[[ $x =~ ^v([0-9]+) ]]` with `BASH_REMATCH`, `[[:alpha:]]` and `[a-z]*` in patterns, `PIPESTATUS` and `$BASH_VERSION`, associative arrays (`declare -A`, `${m[key]}`, `${!m[@]}`, `[[ -v m[key] ]]`) and `trap … EXIT`.
- Tools that come with Git, like `perl` and `ssh`, are started directly, and so is `ls` where ours declines a form (`-t`, `-S`, `--time-style`, …). `tar`, `gzip`, `xz`, `zip`/`unzip` and friends and `diff` mostly are not: they run in-process first (see Bloody mode below). Read-only `git` (`status`, `rev-parse`, `branch`, `log`, `ls-files`, `diff`) and the everyday `jq` subset run in-process too; anything they cannot do exactly goes to the real program.
- Only real Bash can: signal traps (`trap … INT`), `>(...)`, background jobs with `&`. `<(...)` works as the input of a command (`< <(...)`) and as a file for `diff`, `comm`, `grep`, `sort`, `awk`, `cat` and others that only read it; what is in it runs to its end first. In No-Bash mode `bash x.sh`, `sh -c "..."` and `./x.sh` scripts run in bloodsh's own shell. Regular expressions and `[...]` on text beyond ASCII need it too.
- Piped input can be any size when a program reads it, like `sed`, `awk`, `grep`, `sort` or `python`. For `read` and `$(...)` it's 4 MB at most.
- Claude Code works with it, but starts without its snapshot of your aliases and functions: only Bash can make that.
- It takes the shortcuts of `--quick`, and a login shell (`-lc`) doesn't read your profile.
- You still need Git for Windows: some of its tools are used directly.
- bloodsh itself never starts Bash. A program you run still can, like `git commit` with a hook.

## Bloody mode: Blood tools first

With `--bloody` bloodsh still answers with its own built-ins first, but wherever a command falls back to an external program it prefers the bundled native Blood tools over Git's MSYS2 ones, and their folder goes first in PATH. `jq` needs no flag: `tools/jq.exe` is always at the end of PATH, so your own `jq` still wins. Turn it on with the flag, with `BLOODSH_BLOODY=1`, or with Bloody mode in the Settings tab; `BLOODSH_BLOODY=0` beats all of them. It combines with `--strict-nobash`: no Git Bash, and no Git tools where a Blood one does the job.

Bundled, as `tools/bloody/<name>.exe` (plus `rg` and `awk` where they already were): `jq`, `sed`, `diff`, `wc`, `du`, `fd`, `bat`, `bcsv`, `btoml`, `sqlite3`, `sd`, `loc`, `fzf`, `bmd`, `bbench`, `bproto`, `bpm`, `bhash` and `sort` (bsort), all built from [Blood](https://github.com/anomalyco/blood)'s apps. One honest exception: `grep` stays bloodsh's own search (bgrep as `grep` does not keep grep's output bytes). `sort` is bloodsh's own in-process sort first, and `bsort` as `bloody/sort.exe` where that declines (in `--bloody` mode only; without it Git's sort answers). `bhash` hashes BLAKE3 by default and SHA-256 with `--sha256`; there is no md5 or sha1 in it (bloodsh's own `md5sum`/`sha1sum`/`sha256sum`/`sha512sum` answer in-process, and a skipped `sha256sum` remaps to `bhash --sha256` in bloody mode). `bloodsh --stats` counts commands that ran via a bundled Blood tool and shows the count when it is above zero.

Some commands need no flag at all: `diff` runs in-process (Blood's `pkg/diff`) for the normal and unified formats, `-q`, `-i`, `-b`, `-w` and `-B`, and `tar`, `gzip`, `gunzip`, `zcat`, `zstd`, `unzstd`, `zstdcat`, `xz`, `unxz` and `xzcat` (including `tar -J`) run in-process with `pkg/tar`, `std.compress` and `pkg/xz`, while `zip` (`-r`/`-q`/`-j`/`-0`) and `unzip` (`-l`/`-p`/`-q`/`-o`/`-d`, member filters; members with `..` or absolute paths are refused before anything is written) run in-process with `pkg/zip` — archives and compression without starting Git's MSYS2 programs, which also means they work inside DSH's Low-integrity sandbox where those programs cannot start. Forms outside those sets fall back to the bundled tool in `--bloody` mode and to Git's otherwise.

`bloodsh-setup.exe` packs what it installs as one gzip member (the `BLOODSH2` trailer), roughly halving its size compared with the uncompressed payload; the older uncompressed (`BLOODSH1`) packing is still read.

### Reporting what it refused

Every refusal is written to `refused.log` beside `bloodsh.exe`, usually `~/.bloodsh/refused.log`. Something should have worked? Run this and paste it into an [issue](https://github.com/karpyycs/bloodsh/issues):

```sh
bloodsh --report            # the top reasons and the last 20 refusals
bloodsh --report --clear    # empties the log
```

```
--- BLOODSH ERROR 199 ---
time:     2026-01-02T03:04:05Z
version:  0.8.0
source:   shell
settings: quick, nobash
exit:     199
reason:   trap INT
shape:    trap <arg>
```

It never holds your command, only its shape: common program names and Bash's own signs. Arguments, variables, paths, URLs and everything in quotes are left out, and a program that isn't a common one is `<cmd>`. It keeps the last 200, nothing leaves your PC by itself, and `BLOODSH_REFUSED_LOG=off` turns it off.

## Commands

`bloodsh.exe`:

| | |
|---|---|
| no arguments | the MCP server; your app starts it |
| `--version` | the version |
| `--help`, `-h` | a short version of this |
| `--stats [24h\|7d\|all\|--clear]` | what it did and how much output it saved; `--clear` empties that log |
| `--report [--clear]` | what `--strict-nobash` refused, ready for an issue; `--clear` empties that log |
| `--benchmark [--runs N] [--json]`, `--bench` | times Git Bash, this shell (on its own private daemon) and the in-process runner on a small fixture of its own; the fixture and daemon are removed when it ends |
| `--update [--check]` | when a newer release is there, downloads `bloodsh-setup.exe`, verifies its SHA-256, and installs it; `--check` only says whether one is there |
| `--quick` | skips extra Bash compatibility checks for speed |
| `--strict-nobash` | never starts Git Bash |
| `-c "command"` | runs one command, like `bloodsh-sh.exe` but a little slower to start |
| `--compact` | in front of `-c`: shorter lists of files and matches |
| `--bloody` | prefer the bundled Blood tools over Git's MSYS2 tools |
| `--start` | starts the background program, which then runs until `--stop` |
| `--stop` | ends it and all that it started |
| `--status` | whether it runs, and which settings are on |
| `--daemon` | is that program itself; shells start it when they need it |

`sh\bash.exe` and `bloodsh-sh.exe`:

| | |
|---|---|
| `-c "command"` | runs a command |
| `-lc "command"` | the same with your Bash profile, so it's real Bash |
| `script.sh a b` | runs a script |
| `--compact` | goes first: shorter lists of files and matches |
| `--strict-nobash` | goes first: never starts Git Bash |
| `--quick` | goes first: skips extra checks |

`bloodsh-setup.exe`, to do it without the window. Leave out the app's name for all of them:

| | |
|---|---|
| `--list` | apps it found for MCP |
| `--install [app]`, `--uninstall [app]` | adds or removes the MCP server |
| `--shell-list` | apps it found for the shell |
| `--shell-install [app]`, `--shell-remove [app]` | makes bloodsh their shell, or puts the old one back |
| `--shell-path` | Copy path: prints the path to give any other app, and keeps that shell when you remove bloodsh from your apps |
| `--shell-clear-manual` | takes that back, once no other app uses the path |
| `--shell-quick on\|off` | Quick mode for MCP and every shell |
| `--shell-compact on\|off` | shorter lists for every shell |
| `--shell-nobash on\|off` | No-Bash mode for every shell |

Variables:

| | |
|---|---|
| `BLOODSH_QUICK` | `1` is `--quick`, `off` has Git Bash do everything |
| `BLOODSH_NOBASH` | `1` is `--strict-nobash`, `0` turns it off whatever else says |
| `BLOODSH_COMPACT` | `1` is `--compact`, `0` turns it off whatever else says |
| `BLOODSH_BLOODY` | `1` is `--bloody`, `0` turns it off whatever else says |
| `BLOODSH_GIT` | the folder of Git for Windows, if it isn't found |
| `BLOODSH_IDLE_MS` | how long the background program waits for the next command, 30 minutes if not set |
| `BLOODSH_PIPE` | another name for the pipe that shells use, or `off` to use none |
| `BLOODSH_STATS` | a file for the numbers, or `off` |
| `BLOODSH_REFUSED_LOG` | a file for what `--strict-nobash` refused, or `off` |
| `BLOODSH_PLAIN` | `1` leaves MCP output as it is instead of making it shorter |
| `BLOODSH_MSYS_ARGV` | `1` has `bloodsh-sh.exe` read its command line as Git Bash does, halving `\\` in quotes; unset (the default) is standard Windows quoting, so backslashes in paths survive |
| `BLOOD_THREADS` | how many threads it may use; the installer sets 16 |

### Stats

See what it did and how much output it kept away from your agent:

```sh
bloodsh --stats        # everything
bloodsh --stats 24h    # or 7d
```

It keeps numbers, the app and the project folder's name, never your commands, and nothing leaves your PC.

## Build

You'll need Blood 0.0.21, LLVM and the Visual Studio C++ Build Tools.

```sh
sh build.sh
```

## License

MIT. The bundled `rg` and `awk` come from Blood's own versions, also MIT.
