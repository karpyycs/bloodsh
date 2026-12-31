#pragma once
// What the shell client (sh.c) and the daemon (daemon.c) say to each other over the pipe.
#include <stdint.h>
#include <wchar.h>
#include <windows.h>
// The client sends an `Ask`, and behind it the folder and the command in UTF-8 and its variables as Windows keeps them.
#define ASK_MAGIC 0x32485342u
#define ASK_MOST (8u << 20)
// A script comes as its text, with its name and its words behind that, each with a zero in front.
typedef struct { uint32_t magic, how, dir, cmd, vars, words, input; } Ask;
enum {
    ASK_TYPED = 1,    // it has input that a command may read
    ASK_MERGED = 2,   // its stdout and stderr are the same
    ASK_LOGIN = 4,    // -l
    ASK_QUICK = 8,    // BLOODSH_QUICK=quick
    ASK_COMPACT = 16, // see `compacts` in sh.c
    ASK_NO_STATS = 32,
    ASK_OFF = 64,     // BLOODSH_QUICK=off and =only, for the tests
    ASK_ONLY = 128,
    ASK_NOBASH = 256, // --strict-nobash
    ASK_SCRIPT = 512, // `words` are there
    ASK_STOP = 2048,  // no command: end once those that are here have their answer. Says SAY_CODE with one of the two below
    ASK_BIG = 4096,   // it has more to read than it could send: only programs that the caller starts can have that
    ASK_FED = 1024,   // `input` is all that it has to read
    ASK_BLOODY = 8192, // --bloody
    ASK_EXACT = 16384, // --exact, BLOODSH_QUICK=0/exact, or the file `exact`: no quick checks skipped
};
// What comes back: a byte for the kind, four for the size, and that many more.
enum {
    SAY_OUT = 1, SAY_ERR = 2,
    SAY_CODE = 3,  // it is done: four bytes with the exit code
    SAY_BASH = 4,  // nothing ran: run it with Bash yourself
    SAY_RUN = 5,   // run this yourself, see `Run`, and send back four bytes with its exit code
    SAY_BEGAN = 6, // from here on it must not run again
    SAY_FEED = 8,  // nothing ran: ask again with all that there is to read as `input`
    SAY_START = 7, // start these programs, see `bloodsh_row` in stream.c, send back four bytes with the exit code, and wait for more
};
// Behind it, each with a zero at its end: the program, its command line, the folder; then its variables.
typedef struct { uint32_t how, exe, line, dir, vars; } Run;
enum { RUN_QUIET = 1, RUN_MERGED = 2, RUN_SILENT = 4, RUN_EACH = 8 }; // 2>/dev/null, 2>&1, >/dev/null
#define NOT_STARTED 0xBAD0BAD0u
#define WILL_END 0x53544F50u  // the whole program ends
#define WILL_STAY 0x53544159u // an MCP server: it only stops answering shells

// The name of the pipe: `BLOODSH_PIPE` (`off` is none), or one for this user. A program that runs as administrator has its own.
int pipe_name(wchar_t *name, size_t room);
// The user's id as text, and whether this program runs as administrator (1) or in a sandbox (-1).
int user_sid(HANDLE process, wchar_t *sid, size_t room, int *high);

// The same as VERSION in main.blood, for what bloodsh-sh.exe writes into refused.log. tests/shell_shim.py compares them.
#define BLOODSH_VERSION "0.17.11"
// Adds one entry to `refused.log` and drops the oldest over LOG_MOST. With no entry it empties the file. Returns whether it could.
#define LOG_MOST 200
#define LOG_HEAD "--- BLOODSH ERROR "
int32_t bloodsh_log(const uint8_t *path, size_t path_len, const uint8_t *entry, size_t len);
