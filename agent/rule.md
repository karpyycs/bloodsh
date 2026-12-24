# Commands
Use the bloodsh tools (run_batch, run) for every shell command instead of the built-in terminal. Put all independent commands, searches and file reads in ONE run_batch call. Use run only when one result decides the next command. Always pass cwd: the absolute path of the project folder. For a server that must stay up, use run with keep: true and a trailing &.
