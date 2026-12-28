# bloodsh

A shell for AI agents on Windows, kind of like [fastsh](https://github.com/QwinkleTee/fastsh) but built in [Blood](https://github.com/anomalyco/blood) and stripped down to the basics. Your agent sends ordinary bash commands over MCP, and bloodsh handles the common ones itself instead of spinning up Bash every time. Anything it's unsure about gets handed to real Git Bash.

- **It's fast.** Bash is slow to start on Windows, so bloodsh mostly avoids starting it.
- **It batches.** The agent can fire off a pile of commands at once and get one reply back with everything.
- **It's small.** Just two tools: `run` and `run_batch`.
- **It's light on tokens.** Lists name each folder once, `ls -l` drops the columns nobody reads, and long output gets cut, with the full thing saved to a file. About 25% fewer tokens than fastsh over 82 real calls.
- **It gives the same answers as Bash.** Over 14,000 test commands are checked against real Git Bash.

## Speed

164 tool calls that AI models actually made:

| | total | typical call |
|---|---|---|
| bloodsh | 7.5 s | 36 ms |
| fastsh | 26.3 s | 94 ms |

Some everyday ones, in milliseconds:

| | Git Bash | fastsh | bloodsh |
|---|---|---|---|
| `ls -la` | 49 | 0.4 | 0.5 |
| `cat file \| head -20` | 57 | 0.6 | 0.2 |
| `awk '{print $1}' file` | 51 | 0.5 | 0.2 |
| `mkdir`, `touch` and `rm` in one go | 103 | 1.5 | 1.0 |
| `find` piped to `xargs wc -l` | 149 | 14 | 15 |
| `git status --short` | 64 | 35 | 34 |
| `grep -rn` through this repo | 1465 | 3 | 9 |

fastsh still wins on searching big folders, but it leaves binary files out and bloodsh doesn't. bloodsh wins on longer scripts, mostly `awk` and pipes.

Try it yourself against opencode's default shell (needs Python):

```sh
python tests/speed.py
```

## Install

You'll need 64-bit Windows and [Git for Windows](https://git-scm.com/download/win).

1. Grab `bloodsh-setup.exe` from [Releases](https://github.com/karpyycs/bloodsh/releases) and open it.
2. Hit Install next to the apps you want it in.
3. Restart the app. opencode keeps running in the background, so use the Restart opencode button or run `opencode service restart`.

The MCP tab gives your agent a new tool. The Shell tab makes bloodsh the shell that opencode or Pi starts by itself. They work alone or together.

Open it again to update or remove it. Every app has its own Uninstall button.

Using some other MCP client? Grab the zip and point it at `bloodsh.exe`. No arguments needed.

## As your agent's shell

Some agents don't call tools one by one but write scripts that start lots of shell commands, like opencode's Code Mode. For those there's `bloodsh-sh.exe`. It takes `-c "command"` just like Git's `bash.exe`, gives back the same output, errors and exit code, and gets the answer from a bloodsh that's already running.

Open `bloodsh-setup.exe`, go to the Shell tab and hit Install next to opencode or Pi. Remove puts back the shell you had. It's never changed unless you ask.

For another app, hit Copy path at the bottom and paste it where that app asks for its shell. Claude Code only takes a shell whose file is named `bash` or `sh`, so it isn't in the list.

In milliseconds, in this repo:

| | Git's `bash.exe -c` | `bloodsh-sh.exe -c` |
|---|---|---|
| `echo hi` | 30 | 4 |
| `ls -la` | 53 | 4 |
| `awk '{print $1}' README.md \| sort \| uniq -c` | 66 | 4 |
| `grep -rn "TODO" .` | 1122 | 36 |
| 8 different commands at once | 1143 | 56 |

Good to know:

- Anything else you could give `bash.exe`, like a script, `-i` or `-e -c`, goes straight to real Git Bash. So does everything if bloodsh can't be reached.
- Output is never shortened or changed. If you do want the shorter lists of files and matches from MCP mode, start it with `--compact`, set `BLOODSH_COMPACT=1`, or turn it on in the Shell tab (that puts a file named `compact` beside `bloodsh-sh.exe`). Leave it off for scripts that read the output. `BLOODSH_COMPACT=0` always wins.
- `BLOODSH_QUICK=1` skips the extra checks, like `--quick`.
- The first command starts a small background program, `bloodsh.exe --daemon`, unless an MCP bloodsh is running that can do the job. Only your own Windows user can talk to it, and it closes after 30 minutes without a command (`BLOODSH_IDLE_MS` changes that).
- `bloodsh -c "command"` does the same, just a little slower to start.

## Commands

See what it did and how much output it kept away from your agent:

```sh
bloodsh --stats        # everything
bloodsh --stats 24h    # or 7d
```

It keeps numbers, the app and the project folder's name, never your commands, and nothing leaves your PC.

The installer works without the window too:

```sh
bloodsh-setup.exe --list                 # apps it found
bloodsh-setup.exe --install opencode     # leave the name out for all of them
bloodsh-setup.exe --uninstall opencode
bloodsh-setup.exe --shell-list           # and the same for the Shell tab
bloodsh-setup.exe --shell-install opencode
bloodsh-setup.exe --shell-remove opencode
bloodsh-setup.exe --shell-compact on     # or off
```

## Build

You'll need Blood 0.0.21, LLVM and the Visual Studio C++ Build Tools.

```sh
sh build.sh
```

## License

MIT. The bundled `rg` and `awk` come from Blood's own versions, also MIT.
