# bloodsh

A shell for AI agents on Windows, kind of like [fastsh](https://github.com/QwinkleTee/fastsh) but built in [Blood](https://github.com/anomalyco/blood) and stripped down to the basics. Your agent sends ordinary bash commands over MCP, and bloodsh handles the common ones itself instead of spinning up Bash every time. Anything it's unsure about gets handed to real Git Bash.

- **It's fast.** Bash is slow to start on Windows, so bloodsh mostly avoids starting it.
- **It batches.** The agent can fire off a pile of commands at once and get one reply back with everything.
- **It's small.** Just two tools: `run` and `run_batch`.
- **It's light on tokens.** Lists name each folder once, `ls -l` drops the columns nobody reads, and long output gets cut, with the full thing saved to a file. About 25% fewer tokens than fastsh over 82 real calls.
- **It gives the same answers as Bash.** Over 14,000 test commands are checked against real Git Bash.

## Speed

These numbers are measured fresh by `python tests/bench.py` on Windows 11 Pro (Intel Core i5-14400F, 32 GB RAM): median milliseconds over 7 runs after 1 warm-up, in this repo. The shell modes talk to a warm daemon on its own pipe, so no other bloodsh is involved.

| command | Git Bash | PowerShell | bloodsh shell | bloodsh strict | bloodsh compact | MCP `run` |
|---|---|---|---|---|---|---|
| `ls -la` | 62.9 | 155.0 | 3.9 | 3.8 | 3.9 | 0.7 |
| `cat README.md \| head -20` | 62.4 | 102.4 | 3.6 | 3.6 | 3.5 | 0.3 |
| `grep -rn "TODO" .` | 553.2 | 3747.9 | 808.9 | 776.3 | 805.6 | 3.6 |
| `find . -maxdepth 2 -type f \| sort` | 62.8 | 142.6 | 3.8 | 3.8 | 3.8 | 0.5 |
| `awk '{print $1}' README.md \| sort \| uniq -c` | 94.7 | 149.5 | 3.7 | 3.6 | 3.6 | 0.3 |
| `diff <(head -20 README.md) <(head -25 README.md)` | 63.2 | 134.0 | 32.4 | 31.6 | 31.7 | 31.7 |
| `git status --short` | 47.5 | 100.9 | 25.5 | 25.6 | 25.5 | 22.4 |
| `mkdir -p _b/x && touch _b/x/a && rm -rf _b` | 110.9 | 105.1 | 4.4 | 4.5 | 4.4 | 1.0 |
| all 8 once (sum of medians) | 1057.6 | 4637.4 | 886.1 | 852.8 | 881.9 | 60.4 |

8 independent commands at once (median wall time): Git Bash 570.0 ms, PowerShell 3819.2 ms, bloodsh shell 822.2 ms, strict 786.4 ms, compact 809.3 ms, MCP `run` in parallel 31.7 ms, and MCP `run_batch` (all 8 in one call) 47.5 ms. That one call sent 6540 bytes back instead of the 10816 bytes Git Bash printed for the same 8. Compact listings are smaller too: `ls -la` comes back as 1577 bytes instead of the raw 3219, and the `find` listing as 1298 instead of 1527.

Two rows deserve a note. The recursive `grep` scans the whole checkout: MCP grep (ripgrep, respecting `.gitignore` and skipping binaries and `.git`) takes 3.6 ms, while Git Bash and the shell form scan everything in the tree, `.git` and binaries included. And `diff` with `<(...)` and `git status` are dominated by the child programs themselves (`head`, `git`), so every mode pays roughly the same there; what bloodsh saves is the shell start around them.

Older context, from 164 tool calls that AI models actually made: bloodsh totalled 7.5 s (typical call 36 ms) against fastsh's 26.3 s (94 ms). fastsh still wins on searching big folders, but it leaves binary files out and bloodsh doesn't.

Try it yourself (needs Python and Git for Windows):

```sh
python tests/bench.py            # the matrix above, plus the harnesses below
python tests/bench.py --direct   # only the direct matrix
python tests/speed.py            # the quick two-way version: Git Bash against MCP
```

### In the harnesses, with a mock LLM (zero API cost)

Part B of the bench drives the real opencode, Claude Code and DSH binaries against a tiny local mock LLM server that answers in under a millisecond, so no API key or network is involved and wall time is harness overhead plus tool execution only. The mock replays one fixed repo inspection: list the files, grep for TODOs, read the first 40 lines of the README, check `git status` and the last 5 commits, and diff two slices of the README. Medians of 3 runs; "turns" are LLM calls and "tool bytes" are the tool output handed back to the model. Configs are isolated in temp homes (`XDG_CONFIG_HOME`, `CLAUDE_CONFIG_DIR`, `DSH_HOME`), so your real settings are never touched.

opencode v2.7.0:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh | 2650 | 7 | 7796 | yes |
| bloodsh Shell only | 2730 | 7 | 7796 | yes |
| Shell + `full_codemode` | 2173 | 2 | 8477 | yes |
| bloodsh MCP only (`run_batch`) | 1860 | 2 | 5946 | yes |
| Shell + MCP (`run` x6) | 2309 | 7 | 5765 | yes |

Claude Code 2.1.358:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh | 1467 | 7 | 7790 | yes |
| bloodsh Shell only | 1715 | 7 | 7790 | yes |
| Shell + MCP (`run_batch`) | 1133 | 2 | 5946 | yes |

DSH 0.4.0-rc.1:

| config | wall ms | LLM turns | tool bytes | Git Bash started? |
|---|---|---|---|---|
| No bloodsh (pwsh) | 7682 | 7 | 11975 | no |
| bloodsh Shell plugin | 3666 | 7 | 5649 | no |
| Shell + MCP (`run_batch`) | 3024 | 2 | 5946 | yes |

How to read these: the scripted choices are one shell call at a time (7 turns), one Code Mode `execute` running all 6 checks in parallel with `Promise.all` (2 turns), one MCP `run_batch` (2 turns), and for opencode's Shell + MCP row, six single MCP `run` calls to show that path (a model may batch there too). Batching is what cuts turns from 7 to 2; MCP compacting is what cuts the bytes (7796 down to 5946), while Code Mode's JSON-wrapped results make its bytes slightly higher (8477) even though it is faster. Wall time includes each harness starting up (about 1-2 s for opencode's standalone server), which compresses the differences next to the direct table; DSH, whose default is PowerShell, shows the plainest before/after. In opencode and Claude Code the shell-only wall time is about the same as no bloodsh on this PC, because startup dominates and the whole-tree `grep` check above is slower in shell form. "Git Bash started?" only says a Git `bash.exe` process appeared during the run (harnesses snapshot their shell at startup, and bloodsh keeps a warm Git Bash pool for fallbacks); it does not mean the commands ran in Git Bash.

## Install

You'll need 64-bit Windows and [Git for Windows](https://git-scm.com/download/win).

1. Grab `bloodsh-setup.exe` from [Releases](https://github.com/karpyycs/bloodsh/releases) and open it.
2. Hit Install next to the apps you want it in.
3. Restart the app. opencode keeps running in the background, so use the Restart opencode button or run `opencode service restart`.

The MCP tab gives your agent a new tool. The Shell tab makes bloodsh the shell that opencode, Claude Code, DSH or Pi starts by itself. They work alone or together. The Settings tab has the switches for both.

Open it again to update or remove it. Every app has its own Uninstall button.

Using some other MCP client? Grab the zip and point it at `bloodsh.exe`. No arguments needed.

## As your agent's shell

Your agent already has a shell tool of its own, and it starts Bash for every command. bloodsh can be that shell, so everything the agent runs gets faster without a new tool. It takes `-c "command"` or a script just like Git's `bash.exe`, gives back the same output, errors and exit code, and gets the answer from a bloodsh that's already running.

Open `bloodsh-setup.exe`, go to the Shell tab and hit Install next to your app. Remove puts back the shell you had. It's never changed unless you ask.

| App | What the installer sets |
|---|---|
| opencode | `"shell"` in `opencode.json` |
| Claude Code | `CLAUDE_CODE_GIT_BASH_PATH` under `"env"` in `~/.claude/settings.json` |
| Pi | `"shellPath"` in its `settings.json` |
| DSH (DeepSeek Harness) | two rows in `~/.dsh/cordis.patch.yml` (or `$DSH_HOME`), for all of its profiles |

DSH has no setting for its shell, so it gets a small plugin, `~/.bloodsh/dsh`. Each agent that had the `pwsh` tool has `bash` instead, and those without a shell still have none. Restart DSH after installing or removing it. DSH's sandbox stays on, and Git Bash can't start inside it. What bloodsh can't do by itself is refused there, and DSH offers to ask you for a run without the sandbox. That includes Git's own `tar` and `perl`. Agents with DSH's persistent terminal, like its Minimal preset, keep PowerShell.

They all get `sh\bash.exe`. That's the same program as `bloodsh-sh.exe`, under a name every app accepts: Claude Code only takes a shell called `bash` or `sh`, and opencode tells its model which shell it has by the file's name. For another app, hit Copy path at the bottom and paste it where that app asks for its shell.

In milliseconds, in this repo (`python tests/bench.py --direct`, median of 7 after a warm-up):

| | Git's `bash.exe -c` | `bloodsh-sh.exe -c` |
|---|---|---|
| `ls -la` | 62.9 | 3.9 |
| `cat README.md \| head -20` | 62.4 | 3.6 |
| `grep -rn "TODO" .` | 553.2 | 808.9 |
| `find . -maxdepth 2 -type f \| sort` | 62.8 | 3.8 |
| `awk '{print $1}' README.md \| sort \| uniq -c` | 94.7 | 3.7 |
| `mkdir`, `touch` and `rm` in one go | 110.9 | 4.4 |
| 8 different commands at once | 570.0 | 822.2 |

The `grep` row scans the whole tree, `.git` and binaries included, like GNU grep does; see the [Speed](#speed) notes.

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
bloodsh (--strict-nobash): associative arrays (set BLOODSH_NOBASH=0 to allow Git Bash)
```

It's off unless you turn it on: with the flag, with `BLOODSH_NOBASH=1`, or with No-Bash mode in the Settings tab. `BLOODSH_NOBASH=0` beats all of them.

- Works without Bash: pipes, loops, functions, `$(...)` with any program in it, `sleep`, `timeout` (also `timeout 0.5`), `$SHELL`, and Bash's own errors and exit codes for things like a command that isn't there or `cd` into nothing.
- Bash's own syntax works too: `(( i++ ))`, `for ((i=0; i<9; i++))`, indexed arrays with all their forms (`${a[@]:1:2}`, `${a[-1]}`, `a[5]=x`, `a+=(y)`), `${x:0:3}`, `[[ $x =~ ^v([0-9]+) ]]` with `BASH_REMATCH`, `[[:alpha:]]` and `[a-z]*` in patterns, `PIPESTATUS` and `$BASH_VERSION`.
- Tools that come with Git, like `tar`, `gzip`, `perl`, `diff` and `ssh`, are started directly.
- Only real Bash can: associative arrays (`declare -A`), `trap`, `>(...)`, background jobs with `&` and `getopts`. `<(...)` works as the input of a command (`< <(...)`) and as a file for `diff`, `comm`, `grep`, `sort`, `awk`, `cat` and others that only read it; what is in it runs to its end first. In No-Bash mode `bash x.sh` and `sh -c "..."` run in bloodsh's own shell. Regular expressions and `[...]` on text beyond ASCII need it too.
- Piped input can be any size when a program reads it, like `sed`, `awk`, `grep`, `sort` or `python`. For `read` and `$(...)` it's 4 MB at most.
- Claude Code works with it, but starts without its snapshot of your aliases and functions: only Bash can make that.
- It takes the shortcuts of `--quick`, and a login shell (`-lc`) doesn't read your profile.
- You still need Git for Windows: some of its tools are used directly.
- bloodsh itself never starts Bash. A program you run still can, like `git commit` with a hook.

## Bloody mode: Blood tools first

With `--bloody` bloodsh still answers with its own built-ins first, but wherever a command falls back to an external program it prefers the bundled native Blood tools over Git's MSYS2 ones, and their folder goes first in PATH. `jq` needs no flag: `tools/jq.exe` is always at the end of PATH, so your own `jq` still wins. Turn it on with the flag, with `BLOODSH_BLOODY=1`, or with Bloody mode in the Settings tab; `BLOODSH_BLOODY=0` beats all of them. It combines with `--strict-nobash`: no Git Bash, and no Git tools where a Blood one does the job.

Bundled, as `tools/bloody/<name>.exe` (plus `rg` and `awk` where they already were): `jq`, `sed`, `diff`, `wc`, `du`, `fd`, `bat`, `bcsv`, `btoml`, `sqlite3`, `sd`, `loc`, `fzf`, `bmd`, `bbench`, `bproto`, `bpm`, `bhash` and `bsort`, all built from [Blood](https://github.com/anomalyco/blood)'s apps. Two honest exceptions: `grep` stays bloodsh's own search (bgrep as `grep` does not keep grep's output bytes), and `sort` stays bloodsh's own sort with Git's as fallback (`bsort` will not start where the write path starts its programs, so it ships under its own name). `bhash` hashes BLAKE3 by default and SHA-256 with `--sha256`; there is no md5 or sha1 in it.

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
reason:   associative arrays
shape:    declare -A <var>=( <arg> ) ; echo <arg>
```

It never holds your command, only its shape: common program names and Bash's own signs. Arguments, variables, paths, URLs and everything in quotes are left out, and a program that isn't a common one is `<cmd>`. It keeps the last 200, nothing leaves your PC by itself, and `BLOODSH_REFUSED_LOG=off` turns it off.

## Commands

`bloodsh.exe`:

| | |
|---|---|
| no arguments | the MCP server; your app starts it |
| `--version` | the version |
| `--help`, `-h` | a short version of this |
| `--stats [24h\|7d\|all]` | what it did and how much output it saved |
| `--report [--clear]` | what `--strict-nobash` refused, ready for an issue; `--clear` empties that log |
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
