# bloodsh

A shell for AI agents on Windows, kind of like [fastsh](https://github.com/QwinkleTee/fastsh) but built in [Blood](https://github.com/anomalyco/blood) and stripped down to the basics. Your agent sends ordinary bash commands over MCP, and bloodsh handles the common read-only ones itself instead of spinning up Bash every time. Anything it's unsure about gets handed to real Git Bash.

- **It's fast.** Bash is slow to start on Windows, so bloodsh mostly avoids starting it.
- **It batches.** The agent can fire off a pile of commands at once and get one reply back with everything.
- **It's small.** Just two tools: `run` and `run_batch`.
- **It gives the same answers as Bash.** Over 6,000 test commands are checked against real Git Bash.

## Speed

164 tool calls that AI models actually made:

| | total | typical call |
|---|---|---|
| bloodsh | 9.4 s | 40 ms |
| fastsh | 26.4 s | 100 ms |

fastsh still beats it on some of them, mostly `ls -l` and small searches.

## Install

You'll need 64-bit Windows and [Git for Windows](https://git-scm.com/download/win).

1. Grab the zip from [Releases](https://github.com/karpyycs/bloodsh/releases) and unzip it.
2. **Antigravity:** double-click `install-antigravity.cmd`.

   **opencode and Antigravity:** run this in the folder:

   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```

3. Restart the app.

Add `-App opencode` if you only want opencode, or `-Uninstall` to remove it.

Using some other MCP client? Point it at `bloodsh.exe`. No arguments needed.

## Build

You'll need Blood 0.0.21, LLVM and the Visual Studio C++ Build Tools.

```sh
sh build.sh
```

## License

MIT. The bundled `rg` and `awk` come from Blood's own versions, also MIT.
