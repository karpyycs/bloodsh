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

Open it again to update or remove it. Every app has its own Uninstall button.

Using some other MCP client? Grab the zip and point it at `bloodsh.exe`. No arguments needed.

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
```

## Build

You'll need Blood 0.0.21, LLVM and the Visual Studio C++ Build Tools.

```sh
sh build.sh
```

## License

MIT. The bundled `rg` and `awk` come from Blood's own versions, also MIT.
