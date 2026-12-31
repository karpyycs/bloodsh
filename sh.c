// `bloodsh-sh.exe -c "command"` and `bloodsh-sh.exe script.sh words`, for apps that let you choose their shell. Some take only a file named bash, so it is
// there as `sh\bash.exe` too: not beside bloodsh.exe, whose folder is on PATH, where others would find it. It hands the command to a bloodsh that
// is running (daemon.c) and passes on what that says. All else, and whatever goes wrong before the command has
// begun, is real Bash with the same words and the same input and output.
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wire.h"

static HANDLE in, out, err;
// The daemon counts what ran, also when that was Bash in here.
static HANDLE tell;

static int put(HANDLE h, const void *b, DWORD n) {
    DWORD did;
    for (const char *p = b; n; p += did, n -= did) if (!WriteFile(h, p, n, &did, NULL) || !did) return 0;
    return 1;
}
// --strict-nobash: Bash never starts. What it would be needed for is said instead.
static int strict;
static char why[400];
// The same for refused.log, without what is the user's.
static char safe[120];
// A fixed text (the `""` lets nothing else through), or one with a word of the user's: then what to log comes first.
#define BECAUSE(text) BECAUSE_OF("" text "", "%s", "" text "")
#define BECAUSE_OF(log, ...) (snprintf(why, sizeof why, __VA_ARGS__), snprintf(safe, sizeof safe, "%s", log), 0)

static int root_folder(wchar_t *dir, DWORD room);
static int has_file(const wchar_t *name);
static int compacts(int flag);
static int bloody_on(int flag);
static int quick_on(int flag);
static int exact_on(int flag);
// `--compact`, `--quick`, `--exact` and `--bloody` were there.
static int asked_compact, asked_quick, asked_exact, asked_bloody;

// Tells refused.log, as `log_refused` in refused.blood does.
static void log_refusal(int code) {
    wchar_t p[1000];
    uint8_t path[3000];
    char t[700];
    SYSTEMTIME at;
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_REFUSED_LOG", p, 1000);
    if (n >= 1000 || (n && !wcscmp(p, L"off"))) return;
    if (!n) {
        if (!root_folder(p, 600) || wcslen(p) + wcslen(L"refused.log") >= sizeof p / sizeof *p) return;
        wcscat(p, L"refused.log");
    }
    int len = WideCharToMultiByte(CP_UTF8, 0, p, -1, (char *)path, sizeof path, NULL, NULL);
    GetSystemTime(&at);
    int k = snprintf(t, sizeof t, LOG_HEAD "%d ---\ntime:     %04d-%02d-%02dT%02d:%02d:%02dZ\nversion:  " BLOODSH_VERSION "\nsource:   sh-client\nsettings: %s%s%snobash\nexit:     %d\nreason:   %s\n\n",
                     code, at.wYear, at.wMonth, at.wDay, at.wHour, at.wMinute, at.wSecond, quick_on(asked_quick) ? "quick, " : "", compacts(asked_compact) ? "compact, " : "", bloody_on(asked_bloody) ? "bloody, " : "", code, *safe ? safe : "bloodsh.exe did not answer");
    if (len > 1 && k > 0 && k < (int)sizeof t) bloodsh_log(path, (size_t)len - 1, (const uint8_t *)t, (size_t)k);
}

static int refuse(int code) {
    char say[600];
    log_refusal(code);
    int n = snprintf(say, sizeof say, "bloodsh (--strict-nobash): %s (set BLOODSH_NOBASH=0 to allow Git Bash)\n", *why ? why : "bloodsh.exe did not answer");
    if (n > 0) put(GetStdHandle(STD_ERROR_HANDLE), say, (DWORD)n);
    return code;
}

static int get(HANDLE h, void *b, DWORD n) {
    DWORD did;
    for (char *p = b; n; p += did, n -= did) if (!ReadFile(h, p, n, &did, NULL) || !did) return 0;
    return 1;
}

// The group of what the daemon had us start.
static HANDLE kept;

// Bash's number for how a Windows program ended.
static DWORD as_bash(DWORD c) {
    switch (c) {
    case 0xC000013A: return 130;
    case 0xC000001D: return 132;
    case 0x80000003: return 133;
    case 0xC0000409: case 0xC0000374: return 134;
    case 0xC0000005: case 0xC00000FD: return 139;
    }
    if (c >= 0xC000008E && c <= 0xC0000095) return 136;
    return c & 0xFF;
}

static uint32_t utf8(const wchar_t *s, uint8_t *to, size_t room) {
    int n = WideCharToMultiByte(CP_UTF8, 0, s, -1, (char *)to, (int)room, NULL, NULL);
    return n > 0 ? (uint32_t)n - 1 : 0;
}

static int blank(wchar_t c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r'; }
static const wchar_t *skip(const wchar_t *p) { while (blank(*p)) p++; return p; }

// What follows the program's own name.
static const wchar_t *tail_of(const wchar_t *p) {
    int in_quotes = 0;
    for (; *p && (in_quotes || !blank(*p)); p++) if (*p == '"') in_quotes = !in_quotes;
    return skip(p);
}

// Whether to read the command line as Git Bash's MSYS2 runtime rewrites it (`BLOODSH_MSYS_ARGV=1`), which halves
// every `\\` inside "..." before Bash sees it. The apps that start a shell write standard Windows quoting
// (CommandLineToArgvW), where a backslash is literal unless it runs up to a quote, and that is the default:
// `C:\\path` and `python -c "print('C:\\')"` then keep their backslashes, as they do through MCP mode.
static int msys_argv(void) {
    wchar_t v[8];
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_MSYS_ARGV", v, 8);
    return n && n < 8 && !wcscmp(v, L"1");
}

// Reads the word at `*p` into `to`. By default that is exactly the word Windows wrote (above). With
// BLOODSH_MSYS_ARGV=1 it is as Git's Bash reads it: inside "..." a backslash counts before another one and
// before a quote. Returns its length, or -1 if it may mean something else there.
static int word_of(const wchar_t **from, wchar_t *to, int is_path) {
    const wchar_t *p = *from;
    wchar_t *at = to;
    if (!msys_argv()) {
        // CommandLineToArgvW rules, written out: half of every run of backslashes before a quote stands, an
        // odd one quotes the quote, and `""` inside a quoted part is one literal quote. Outside quotes a
        // blank ends the word; the signs a Bash word may not carry unquoted are still refused, as before.
        int in_quotes = 0;
        while (*p) {
            if (*p == '\\') {
                if (!in_quotes && !is_path) return -1;
                const wchar_t *run = p;
                while (*p == '\\') p++;
                size_t bs = (size_t)(p - run);
                if (*p != '"') { while (bs--) *at++ = '\\'; continue; }
                while (bs >= 2) { *at++ = '\\'; bs -= 2; }
                if (bs) { *at++ = '"'; p++; }
                else if (in_quotes && p[1] == '"') { *at++ = '"'; p += 2; }
                else in_quotes = !in_quotes, p++;
                continue;
            }
            if (*p == '"') {
                if (in_quotes && p[1] == '"') { *at++ = '"'; p += 2; }
                else in_quotes = !in_quotes, p++;
                continue;
            }
            if (!in_quotes && blank(*p)) break;
            if (!in_quotes && wcschr(L"'?*[](){}~", *p)) return -1;
            *at++ = *p++;
        }
        if (in_quotes) return -1;
    } else if (*p == '"') {
        for (p++; *p && (*p != '"' || p[1] == '"'); p++) {
            if ((*p == '\\' && (p[1] == '"' || p[1] == '\\')) || *p == '"') p++;
            *at++ = *p;
        }
        if (*p != '"') return -1;
        p++;
    } else for (; *p && !blank(*p); p++) {
        if (wcschr(L"\"'?*[](){}~@", *p) || (*p == '\\' && !is_path)) return -1;
        *at++ = *p;
    }
    *at = 0;
    if ((*p && !blank(*p)) || (msys_argv() && *to == '@')) return -1;
    // Half of a character can't be sent as text.
    for (const wchar_t *q = to; *q; q++) {
        if (*q >= 0xD800 && *q < 0xDC00 && q[1] >= 0xDC00 && q[1] < 0xE000) q++;
        else if (*q >= 0xD800 && *q < 0xE000) return -1;
    }
    *from = skip(p);
    return (int)(at - to);
}

// The command, if this is `-c command` and nothing more. NULL when it is anything else.
static wchar_t *command_of(const wchar_t *p, int *login) {
    int c = 0;
    *login = 0;
    while (*p == '-') {
        size_t n = wcscspn(p, L" \t\r\n");
        if (n == 2 && p[1] == 'l') *login = 1;
        else if (n == 2 && p[1] == 'c') c = 1;
        else if (n == 3 && ((p[1] == 'l' && p[2] == 'c') || (p[1] == 'c' && p[2] == 'l'))) c = *login = 1;
        else if (!wcscmp(p, L"--login") || (!wcsncmp(p, L"--login", 7) && blank(p[7]))) *login = 1;
        else return NULL;
        p = skip(p + n);
        // Claude Code says `-c -l "command"`: a login flag behind `-c` is still an option, not the command.
        if (c && !((p[0] == '-' && p[1] == 'l' && (blank(p[2]) || !p[2])) || (!wcsncmp(p, L"--login", 7) && (blank(p[7]) || !p[7])))) break;
    }
    if (!c || !*p) return NULL;
    wchar_t *cmd = malloc((wcslen(p) + 1) * sizeof *cmd);
    if (cmd && (word_of(&p, cmd, 0) <= 0 || *p)) free(cmd), cmd = NULL;
    return cmd;
}

// What the daemon is asked to run: a command, or the text of a script with its name and words, each with a zero in front.
typedef struct { uint8_t *cmd, *words, *input; uint32_t cmd_len, words_len, input_len; int fed, big; } Task;

static uint8_t *text_of(const wchar_t *s, uint32_t *len) {
    size_t room = wcslen(s) * 3 + 1;
    uint8_t *b = malloc(room);
    if (b) *len = utf8(s, b, room);
    return b;
}

// Longer scripts are Bash's.
#define SCRIPT_MOST 262144

// Whether a script is text, and for `sh` or `bash` if it says what it is for.
static int is_script(const uint8_t *t, uint32_t n) {
    static const char *names[] = {"/bin/sh", "/bin/bash", "/usr/bin/sh", "/usr/bin/bash", "/usr/bin/env sh", "/usr/bin/env bash"};
    if (!n || memchr(t, 0, n) || !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, (const char *)t, (int)n, NULL, 0) || t[0] == 0xEF) return 0;
    if (n < 2 || t[0] != '#' || t[1] != '!') return 1;
    uint32_t i = 2, e;
    while (i < n && t[i] == ' ') i++;
    for (e = i; e < n && t[e] != '\n' && t[e] != '\r'; e++) {}
    while (e > i && t[e - 1] == ' ') e--;
    for (int k = 0; k < 6; k++) if (strlen(names[k]) == e - i && !memcmp(names[k], t + i, e - i)) return 1;
    return 0;
}

// The script, if this is `script.sh words...` without anything before it. 0 when it is something else, or Bash's.
static int script_of(const wchar_t *p, Task *t) {
    if (p[0] == '-' && p[1] == '-' && blank(p[2])) p = skip(p + 2);
    if (!*p || *p == '-') return 0;
    size_t room = wcslen(p) + 1;
    wchar_t *w = malloc(room * sizeof *w), path[1000];
    uint8_t *words = malloc(room * 3 + 2);
    uint32_t n = 0;
    int ok = w && words;
    for (int i = 0; ok && *p; i++) {
        int k = word_of(&p, w, 1);
        ok = k > 0 || (k == 0 && i > 0);
        if (ok && !i) {
            // As Windows finds it: `/c/x` and `/tmp/x` too. What else begins with a `/` is in Git's own folder.
            DWORD tmp = 0;
            if (k > 600) ok = 0;
            else if (w[0] != '/') wcscpy(path, w);
            else if (((w[1] >= 'a' && w[1] <= 'z') || (w[1] >= 'A' && w[1] <= 'Z')) && w[2] == '/') swprintf(path, 1000, L"%lc:%ls", w[1], w + 2);
            else if (!wcsncmp(w, L"/tmp/", 5) && (tmp = GetEnvironmentVariableW(L"TEMP", path, 300)) && tmp < 300) {
                if (tmp + wcslen(w + 4) < sizeof path / sizeof *path) wcscat(path, w + 4);
                else ok = 0;
            }
            else ok = 0;
        }
        if (ok) words[n++] = 0, n += utf8(w, words + n, room * 3 + 2 - n);
    }
    free(w);
    HANDLE f = ok ? CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL) : INVALID_HANDLE_VALUE;
    LARGE_INTEGER size = {0};
    ok = f != INVALID_HANDLE_VALUE && GetFileType(f) == FILE_TYPE_DISK && GetFileSizeEx(f, &size) && size.QuadPart > 0 && size.QuadPart <= SCRIPT_MOST;
    if (ok) ok = (t->cmd = malloc((size_t)size.QuadPart)) && get(f, t->cmd, (DWORD)size.QuadPart) && is_script(t->cmd, (uint32_t)size.QuadPart);
    if (f != INVALID_HANDLE_VALUE) CloseHandle(f);
    t->cmd_len = (uint32_t)size.QuadPart, t->words = words, t->words_len = n;
    if (!ok) free(t->cmd), free(words), *t = (Task){0};
    return ok;
}

static int there(const wchar_t *p) { DWORD a = GetFileAttributesW(p); return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY); }

static int find_bash(wchar_t *path, size_t room) {
    static const wchar_t *vars[] = {L"BLOODSH_GIT", L"ProgramFiles", L"ProgramW6432", L"LOCALAPPDATA"}, *more[] = {L"", L"\\Git", L"\\Git", L"\\Programs\\Git"};
    wchar_t dir[600];
    for (int i = 0; i < 4; i++) {
        DWORD n = GetEnvironmentVariableW(vars[i], dir, 600);
        if (!n || n >= 600) continue;
        for (int k = 0; k < 2; k++) if (swprintf(path, room, L"%ls%ls%ls", dir, more[i], k ? L"\\usr\\bin\\bash.exe" : L"\\bin\\bash.exe") > 0 && there(path)) return 1;
    }
    return 0;
}

// Ctrl+C is for the program: it ends, and then so do we.
static BOOL WINAPI stay(DWORD what) { return what == CTRL_C_EVENT || what == CTRL_BREAK_EVENT; }

static HANDLE to_pass(HANDLE h) {
    HANDLE c = NULL;
    if (!h || h == INVALID_HANDLE_VALUE) return h;
    return DuplicateHandle(GetCurrentProcess(), h, GetCurrentProcess(), &c, 0, TRUE, DUPLICATE_SAME_ACCESS) ? c : h;
}

// Runs a program in our place. If we are stopped, so is all that it started; when it ends by itself, what it
// left running stays, as it does without us. Returns 0 if it could not start.
static int run(const wchar_t *exe, const wchar_t *line, const wchar_t *dir, void *vars, uint32_t how, DWORD *code) {
    HANDLE job = CreateJobObjectW(NULL, NULL);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = {.BasicLimitInformation = {.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE}};
    PROCESS_INFORMATION p = {0};
    HANDLE pass[3] = {to_pass(in), to_pass(out), NULL};
    if (how & RUN_QUIET) {
        SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
        pass[2] = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &yes, OPEN_EXISTING, 0, NULL);
    } else if (how & RUN_MERGED) {
        pass[2] = pass[1];
    } else {
        pass[2] = to_pass(err);
    }
    STARTUPINFOEXW x = {.StartupInfo = {.cb = sizeof x, .dwFlags = STARTF_USESTDHANDLES, .hStdInput = pass[0], .hStdOutput = pass[1], .hStdError = pass[2]}};
    // It gets these three and no second copy: a program it leaves running would keep that open, and whoever reads
    // our output would wait for it.
    for (int i = 0; i < 3; i++) SetHandleInformation(i == 0 ? in : i == 1 ? out : err, HANDLE_FLAG_INHERIT, 0);
    wchar_t *cmd = _wcsdup(line);
    // It is made in the group. Put there only later, it would stay if we were stopped in between.
    SIZE_T room = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &room);
    x.lpAttributeList = malloc(room);
    int list_ok = cmd && x.lpAttributeList && InitializeProcThreadAttributeList(x.lpAttributeList, 1, 0, &room);
    int ok = list_ok;
    if (ok && job) ok = SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limit, sizeof limit) && UpdateProcThreadAttribute(x.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST, &job, sizeof job, NULL, NULL);
    SetConsoleCtrlHandler(stay, TRUE);
    ok = ok && CreateProcessW(exe, cmd, NULL, NULL, TRUE, EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | (GetConsoleCP() ? 0 : CREATE_NO_WINDOW), vars, dir, &x.StartupInfo, &p);
    if (list_ok) DeleteProcThreadAttributeList(x.lpAttributeList);
    free(cmd), free(x.lpAttributeList);
    if (!ok) return 0;
    // Our copies would keep a pipe open that the program itself has closed.
    HANDLE ours[6] = {in, out, err, pass[0], pass[1], pass[2]};
    for (int i = 0; i < 6; i++) {
        int twice = !ours[i] || ours[i] == INVALID_HANDLE_VALUE;
        for (int k = 0; k < i; k++) if (ours[k] == ours[i]) twice = 1;
        if (!twice) CloseHandle(ours[i]);
    }
    WaitForSingleObject(p.hProcess, INFINITE);
    GetExitCodeProcess(p.hProcess, code);
    limit.BasicLimitInformation.LimitFlags = 0;
    if (job) SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limit, sizeof limit);
    return 1;
}

static HANDLE file_for(const wchar_t *p, HANDLE own) {
    SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
    DWORD all = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
    if (*p == '-') return to_pass(own);
    if (*p == '!') return to_pass(err);
    if (*p == '=') return CreateFileW(p + 1, GENERIC_READ | GENERIC_WRITE, all, &yes, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (*p == '+') return CreateFileW(p + 1, FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE, all, &yes, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (*p == '&') {
        HANDLE f = CreateFileW(p + 1, GENERIC_READ | GENERIC_WRITE, all, &yes, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        LARGE_INTEGER none = {0};
        if (f != INVALID_HANDLE_VALUE) SetFilePointerEx(f, none, NULL, FILE_END);
        return f;
    }
    if (*p == '<') return CreateFileW(p + 1, GENERIC_READ, all, &yes, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (*p == '>') return CreateFileW(p + 1, GENERIC_WRITE | FILE_READ_ATTRIBUTES, 0, &yes, OPEN_EXISTING, 0, NULL);
    return CreateFileW(L"NUL", GENERIC_READ | GENERIC_WRITE, all, &yes, OPEN_EXISTING, 0, NULL);
}
static void let_go(HANDLE h) { if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h); }

// One program with these three and no other of our handles.
static HANDLE start_one(const wchar_t *exe, const wchar_t *line, const wchar_t *dir, const wchar_t *vars, HANDLE pass[3], HANDLE job, HANDLE own) {
    SIZE_T room = 0;
    HANDLE only[3], jobs[2] = {job, own};
    int n = 0;
    PROCESS_INFORMATION p = {0};
    for (int i = 0; i < 3; i++) {
        int had = !pass[i] || pass[i] == INVALID_HANDLE_VALUE;
        for (int k = 0; k < n; k++) had |= only[k] == pass[i];
        if (!had) only[n++] = pass[i];
    }
    InitializeProcThreadAttributeList(NULL, 2, 0, &room);
    LPPROC_THREAD_ATTRIBUTE_LIST list = malloc(room);
    wchar_t *cmd = _wcsdup(line);
    if (list && cmd && InitializeProcThreadAttributeList(list, 2, 0, &room)) {
        STARTUPINFOEXW x = {.StartupInfo = {.cb = sizeof x, .dwFlags = STARTF_USESTDHANDLES, .hStdInput = pass[0], .hStdOutput = pass[1], .hStdError = pass[2]}, .lpAttributeList = list};
        if (!((!n || UpdateProcThreadAttribute(list, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, only, n * sizeof *only, NULL, NULL)) &&
              UpdateProcThreadAttribute(list, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST, jobs, (own ? 2 : 1) * sizeof *jobs, NULL, NULL) &&
              CreateProcessW(exe, cmd, NULL, NULL, n > 0, EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | (GetConsoleCP() ? 0 : CREATE_NO_WINDOW), (void *)vars, dir, &x.StartupInfo, &p))) p.hProcess = NULL;
        DeleteProcThreadAttributeList(list);
    }
    free(list), free(cmd);
    if (p.hThread) CloseHandle(p.hThread);
    return p.hProcess;
}

// Starts the programs of a `SAY_START` in a row, waits for all of them and returns the exit code of the last.
static DWORD run_row(const wchar_t *t) {
    static HANDLE job;
    HANDLE proc[8], next = NULL, own = NULL;
    DWORD limit = 0;
    const wchar_t *part[3];
    DWORD code = NOT_STARTED, before = 0;
    int n = 0, each = 0;
    // One group for all of the command: if we are stopped, so is all that it started. What still runs at its end stays.
    if (!job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = {.BasicLimitInformation = {.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE}};
        job = CreateJobObjectW(NULL, NULL);
        if (!job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limit, sizeof limit)) return code;
        SetConsoleCtrlHandler(stay, TRUE);
        kept = job;
    }
    for (int i = 0; i < 3; i++) part[i] = t, t += wcslen(t) + 1;
    HANDLE read = file_for(part[0], in), said = file_for(part[2], err), none = file_for(L"", NULL);
    while (*t && n < 8) {
        int how = *t - '0';
        each |= how & RUN_EACH;
        const wchar_t *exe = t + 2, *line = exe + wcslen(exe) + 1, *dir = line + wcslen(line) + 1, *vars = dir + wcslen(dir) + 1;
        for (t = vars; *t; t += wcslen(t) + 1) {}
        t++;
        // `|500|C:\\x.exe` may take 500 milliseconds: a group of its own, so that what it started ends with it.
        if (*exe == '|') limit = wcstoul(exe + 1, (wchar_t **)&exe, 10), exe++, own = CreateJobObjectW(NULL, NULL);
        HANDLE to = NULL;
        SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
        next = NULL;
        if (*t) CreatePipe(&next, &to, &yes, 65536);
        else if (*part[1] == '&' && !wcscmp(part[1], part[2])) DuplicateHandle(GetCurrentProcess(), said, GetCurrentProcess(), &to, 0, TRUE, DUPLICATE_SAME_ACCESS);
        else to = file_for(part[1], out);
        HANDLE says = how & RUN_SILENT ? none : to, pass[3] = {read, says, how & RUN_QUIET ? none : how & RUN_MERGED ? says : said};
        proc[n] = to == INVALID_HANDLE_VALUE || read == INVALID_HANDLE_VALUE || said == INVALID_HANDLE_VALUE ? NULL : start_one(exe, line, dir, vars, pass, job, own);
        let_go(to), let_go(read);
        read = next;
        if (!proc[n]) break;
        n++;
        if (!*t) code = 0;
    }
    let_go(read), let_go(said), let_go(none);
    for (int i = 0; i < n; i++) {
        int late = WaitForSingleObject(proc[i], own ? limit : INFINITE) == WAIT_TIMEOUT;
        if (late) TerminateJobObject(own, 1), WaitForSingleObject(proc[i], 5000);
        if (code != NOT_STARTED && i == n - 1) GetExitCodeProcess(proc[i], &code), code = late ? 124 : as_bash(code);
        else if (each && i < 2) {
            // Git's own programs have the signal that ended them one byte further up.
            DWORD c = 0;
            GetExitCodeProcess(proc[i], &c);
            before |= (c && !(c & 0xFF) && c < 0x8000 ? 128 + (c >> 8) : as_bash(c)) << (8 * i);
        }
        CloseHandle(proc[i]);
    }
    let_go(own);
    // The last one's in the lowest byte, then the first and the second.
    return each && code != NOT_STARTED ? (code & 0xFF) | before << 8 : code;
}

// Our folder with a `\` at its end.
static int our_folder(wchar_t *dir, DWORD room) {
    DWORD n = GetModuleFileNameW(NULL, dir, room);
    if (!n || n >= room) return 0;
    while (n && dir[n - 1] != '\\') n--;
    dir[n] = 0;
    return n > 0;
}

// The folder with bloodsh.exe, its tools and settings: ours, or the one above when this is `sh\bash.exe`.
static int root_folder(wchar_t *dir, DWORD room) {
    wchar_t up[640];
    static wchar_t cache[640];
    static int ready;
    if (ready) { if (room <= wcslen(cache)) return 0; wcscpy(dir, cache); return 1; }
    if (room > 600 || !our_folder(dir, room)) return 0;
    if (wcslen(dir) + 12 >= sizeof up / sizeof *up) return 0;
    if (there(wcscat(wcscpy(up, dir), L"bloodsh.exe"))) { if (wcslen(dir) < 640) wcscpy(cache, dir), ready = 1; return 1; }
    size_t n = wcslen(dir) - 1;
    while (n && dir[n - 1] != '\\') n--;
    if (n && n + 12 < sizeof up / sizeof *up && there(wcscat(wcsncat(wcscpy(up, L""), dir, n), L"bloodsh.exe"))) dir[n] = 0;
    if (wcslen(dir) < 640) wcscpy(cache, dir), ready = 1;
    return 1;
}

// Whether Bash is never to start. As below, with BLOODSH_NOBASH, `--strict-nobash` and a file `nobash`.
static int no_bash(int flag) {
    wchar_t v[8], file[620];
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_NOBASH", v, 8);
    if (n && n < 8 && (!wcscmp(v, L"0") || !wcscmp(v, L"1"))) return v[0] == '1';
    (void)file;
    return flag || has_file(L"nobash");
}

// Whether lists are to be shorter. BLOODSH_COMPACT says so, or `--compact`, or a file `compact` beside bloodsh.exe:
// some apps take a path as their shell and nothing else. BLOODSH_COMPACT=0 beats them all.
// Whether the bundled Blood tools win over Git's. BLOODSH_BLOODY says so, or `--bloody`, or a file
// `bloody` beside bloodsh.exe: BLOODSH_BLOODY=0 beats them all.
static int bloody_on(int flag) {
    wchar_t v[8], file[620];
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_BLOODY", v, 8);
    if (n && n < 8 && (!wcscmp(v, L"0") || !wcscmp(v, L"1"))) return v[0] == '1';
    (void)file;
    return flag || has_file(L"bloody");
}

static int compacts(int flag) {
    wchar_t v[8], file[620];
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_COMPACT", v, 8);
    if (n && n < 8 && (!wcscmp(v, L"0") || !wcscmp(v, L"1"))) return v[0] == '1';
    (void)file;
    return flag || has_file(L"compact");
}

// Whether a path is this program under one of its names, in any spelling. `v` is in small letters.
static int is_us(const wchar_t *v) {
    static const wchar_t *names[] = {L"bloodsh-sh", L"bloodsh", L"bash"};
    wchar_t p[700], me[700], *b = p;
    if (wcslen(v) >= 690) return 0;
    // `/c/x` as Bash has it.
    if (v[0] == '/' && v[1] && v[2] == '/') swprintf(p, 700, L"%lc:%ls", v[1], v + 2);
    else wcscpy(p, v);
    for (wchar_t *q = p; *q; q++) if (*q == '/') *q = '\\';
    for (wchar_t *q = p; *q; q++) if (*q == '\\') b = q + 1;
    size_t n = wcslen(b);
    if (n > 4 && !wcscmp(b + n - 4, L".exe")) b[n -= 4] = 0;
    for (int i = 0; i < 2; i++) if (!wcscmp(b, names[i])) return 1;
    if (wcscmp(b, names[2])) return 0;
    if (wcsstr(p, L"\\.bloodsh\\")) return 1;
    n = GetModuleFileNameW(NULL, me, 690);
    if (!n || n >= 690) return 0;
    _wcslwr(me);
    if (n > 4) me[n - 4] = 0;
    return !wcscmp(p, me);
}

// `$SHELL` in a script means Bash, or it would come back here for ever. And our `rg` is there as it is for the commands that bloodsh runs.
static void set_vars(void) {
    static wchar_t v[32767], dir[600], ahead[32767];
    DWORD n = GetEnvironmentVariableW(L"SHELL", v, 32767);
    if (n && n < 32767) {
        _wcslwr(v);
        if (is_us(v)) SetEnvironmentVariableW(L"SHELL", L"/usr/bin/bash");
    }
    n = GetEnvironmentVariableW(L"PATH", v, 32767);
    if (n && root_folder(dir, 580)) {
        // In bloody mode the bundled tools come first here too, so even a command handed to Git Bash finds them there.
        int bloody = bloody_on(asked_bloody);
        size_t need = (size_t)n + wcslen(dir) + 8 + (bloody ? wcslen(dir) + 14 : 0);
        if (need < 32767) {
            if (bloody) wcscpy(ahead, dir), wcscat(ahead, L"tools\\bloody;"), wcscat(ahead, v), wcscpy(v, ahead);
            wcscat(v, L";"), wcscat(v, dir), wcscat(v, L"tools");
            SetEnvironmentVariableW(L"PATH", v);
        }
    }
}

// `cmd` written so MSYS2's runtime hands Git Bash exactly it: inside "..." it halves `\\` and `\"`, so a backslash
// in front of a backslash, a quote, or the closing quote is doubled, and every quote is escaped.
static wchar_t *msys_cmd(const wchar_t *cmd, int login) {
    wchar_t *s = malloc((wcslen(cmd) * 2 + 16) * sizeof *s);
    if (!s) return NULL;
    wchar_t *at = s;
    const wchar_t *head = login ? L"-l -c \"" : L"-c \"";
    while (*head) *at++ = *head++;
    for (size_t i = 0; cmd[i]; i++) {
        if (cmd[i] == '"') *at++ = '\\', *at++ = '"';
        else if (cmd[i] == '\\') {
            *at++ = '\\';
            if (!cmd[i + 1] || cmd[i + 1] == '\\' || cmd[i + 1] == '"') *at++ = '\\';
        } else *at++ = cmd[i];
    }
    *at++ = '"', *at = 0;
    return s;
}

// `tail` is what followed our name. When we read it as Windows wrote it and could read a plain `-c` command in
// it, hand Git Bash that command quoted for MSYS2 instead (above), or it would get a different one. What we
// could not read that way (a script, `-x -c`, stdin) goes as it came.
static int with_bash(const wchar_t *tail, const wchar_t *cmd, int login) {
    if (strict) return refuse(199);
    static wchar_t path[1300];
    DWORD code = 127;
    if (!find_bash(path, 1300)) {
        fputs("bloodsh: Git Bash not found. Install Git for Windows or set BLOODSH_GIT to its folder.\n", stderr);
        return 127;
    }
    wchar_t *again = !msys_argv() && cmd ? msys_cmd(cmd, login) : NULL;
    const wchar_t *send = again ? again : tail;
    wchar_t *line = malloc((wcslen(path) + wcslen(send) + 4) * sizeof *line);
    if (!line) { free(again); return 127; }
    wcscpy(line, L"\""), wcscat(line, path), wcscat(line, L"\" "), wcscat(line, send);
    free(again);
    set_vars();
    if (!run(path, line, NULL, NULL, 0, &code)) { fputs("bloodsh: could not start Git Bash.\n", stderr); return 126; }
    if (tell) put(tell, &code, 4);
    return (int)code;
}

// Whoever answers has to be this user: another could have made a pipe of that name first.
static int is_mine(HANDLE pipe) {
    wchar_t mine[200], theirs[200];
    int a = 0, b = 0, ok = 0;
    ULONG id;
    HANDLE p = GetNamedPipeServerProcessId(pipe, &id) ? OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, id) : NULL;
    if (p) ok = user_sid(p, theirs, 200, &b) && user_sid(GetCurrentProcess(), mine, 200, &a) && !wcscmp(mine, theirs) && a == b, CloseHandle(p);
    return ok;
}

// Starts a daemon that has nothing of ours: not the output, which would never end, nor the folder, which nobody
// could remove.
static int to_stay; // `--start`: one that doesn't end when nobody calls
static HANDLE start_daemon(void) {
    wchar_t dir[600], exe[620], line[640], home[300];
    if (!root_folder(dir, 600) || !GetSystemDirectoryW(home, 300)) return NULL;
    swprintf(exe, 620, L"%lsbloodsh.exe", dir), swprintf(line, 640, L"\"%ls\" --daemon%ls", exe, to_stay ? L" --stay" : L"");
    if (!there(exe)) return NULL;
    STARTUPINFOW s = {.cb = sizeof s};
    PROCESS_INFORMATION p;
    SetEnvironmentVariableW(L"BLOOD_THREADS", L"16");
    // Without a window, and with one to give to what it starts. It outlives the caller's group if that lets it.
    for (DWORD away = CREATE_BREAKAWAY_FROM_JOB;; away = 0) {
        if (CreateProcessW(exe, line, NULL, NULL, FALSE, CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | away, NULL, home, &s, &p)) { CloseHandle(p.hThread); return p.hProcess; }
        if (!away) return NULL;
    }
}

static HANDLE call_daemon(void) {
    wchar_t name[256], one[300], threads[20];
    HANDLE turn = NULL, started = NULL, pipe;
    int mine = 0, tried = 0;
    if (!pipe_name(name, 256)) return NULL;
    DWORD had = GetEnvironmentVariableW(L"BLOOD_THREADS", threads, 20);
    ULONGLONG end = GetTickCount64() + 4000, gone = 0;
    for (;;) {
        pipe = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, NULL);
        if (pipe != INVALID_HANDLE_VALUE) break;
        DWORD why = GetLastError();
        ULONGLONG t = GetTickCount64();
        if (t >= end || (why != ERROR_PIPE_BUSY && why != ERROR_FILE_NOT_FOUND)) break;
        if (why == ERROR_PIPE_BUSY) { WaitNamedPipeW(name, 200); continue; }
        // One of those that call now starts it, the others wait for that.
        if (!turn && swprintf(one, 300, L"Local\\start-%ls", name + 9) > 0) turn = CreateMutexW(NULL, FALSE, one);
        if (!mine && turn) { DWORD w = WaitForSingleObject(turn, 0); mine = w == WAIT_OBJECT_0 || w == WAIT_ABANDONED; if (mine) continue; }
        if (mine && !tried) { tried = 1, started = start_daemon(); if (!started) break; }
        // It ended without a pipe, so it can't be had.
        if (started && !gone && WaitForSingleObject(started, 0) == WAIT_OBJECT_0) gone = t + 100;
        if (gone && t >= gone) break;
        Sleep(3);
    }
    if (tried) SetEnvironmentVariableW(L"BLOOD_THREADS", had && had < 20 ? threads : NULL);
    if (started) CloseHandle(started);
    if (mine) ReleaseMutex(turn);
    if (turn) CloseHandle(turn);
    if (pipe != INVALID_HANDLE_VALUE && !is_mine(pipe)) CloseHandle(pipe), pipe = INVALID_HANDLE_VALUE;
    return pipe == INVALID_HANDLE_VALUE ? NULL : pipe;
}

static int is_console(HANDLE h) { DWORD m; return GetFileType(h) == FILE_TYPE_CHAR && GetConsoleMode(h, &m); }

// Whether there is something to read, or may come.
static int has_input(void) {
    if (!in || in == INVALID_HANDLE_VALUE) return 0;
    LARGE_INTEGER size, at, zero = {0};
    switch (GetFileType(in)) {
    case FILE_TYPE_CHAR: return is_console(in);
    case FILE_TYPE_PIPE: return PeekNamedPipe(in, NULL, 0, NULL, NULL, NULL) || GetLastError() != ERROR_BROKEN_PIPE;
    case FILE_TYPE_DISK: return !(GetFileSizeEx(in, &size) && SetFilePointerEx(in, zero, &at, FILE_CURRENT) && at.QuadPart >= size.QuadPart);
    }
    return 1;
}

static int same_file(HANDLE a, HANDLE b) {
    typedef BOOL(WINAPI * Same)(HANDLE, HANDLE);
    if (a == b) return 1;
    Same same = (Same)(void *)GetProcAddress(GetModuleHandleW(L"kernelbase.dll"), "CompareObjectHandles");
    if (same && same(a, b)) return 1;
    // Opened twice, it is still the same file.
    BY_HANDLE_FILE_INFORMATION x, y;
    return GetFileType(a) == FILE_TYPE_DISK && GetFileType(b) == FILE_TYPE_DISK && GetFileInformationByHandle(a, &x) && GetFileInformationByHandle(b, &y) &&
           x.dwVolumeSerialNumber == y.dwVolumeSerialNumber && x.nFileIndexHigh == y.nFileIndexHigh && x.nFileIndexLow == y.nFileIndexLow;
}

// Whether a file of this name beside bloodsh.exe turns something on: see `bloodsh-setup.exe`. The
// settings are asked about by name in every invocation, so each is statted once per process.
static int has_file(const wchar_t *name) {
    static const wchar_t *settings[] = {L"quick", L"compact", L"bloody", L"nobash", L"exact"};
    static int seen[5];
    for (int i = 0; i < 5; i++) {
        if (wcscmp(name, settings[i])) continue;
        if (!seen[i]) {
            wchar_t file[640];
            seen[i] = root_folder(file, 600) && wcslen(file) + wcslen(name) < sizeof file / sizeof *file && there(wcscat(file, name)) ? 1 : -1;
        }
        return seen[i] > 0;
    }
    wchar_t file[640];
    return root_folder(file, 600) && wcslen(file) + wcslen(name) < sizeof file / sizeof *file && there(wcscat(file, name));
}

static int is_set(const wchar_t *name, const wchar_t *to) { wchar_t v[20]; DWORD n = GetEnvironmentVariableW(name, v, 20); return n && n < 20 && !wcscmp(v, to); }

// Whether any bloody tool is beside this program: --bloody without the pack finds only Git's tools.
static int bloody_packed(void) {
    wchar_t file[640];
    WIN32_FIND_DATAW found;
    if (!root_folder(file, 600) || wcslen(file) + wcslen(L"tools\\bloody\\*.exe") >= sizeof file / sizeof *file) return 0;
    HANDLE h = FindFirstFileW(wcscat(file, L"tools\\bloody\\*.exe"), &found);
    if (h == INVALID_HANDLE_VALUE) return 0;
    FindClose(h);
    return 1;
}

// Whether every check runs. BLOODSH_QUICK beats the flag and the files, as in main.blood:
// 0 and `exact` say so, 1, `quick` and `true` say the opposite, and `off`/`only` are their
// own modes. Unset (or empty) is --exact or the file `exact`.
static int exact_on(int flag) {
    if (is_set(L"BLOODSH_QUICK", L"off") || is_set(L"BLOODSH_QUICK", L"only")) return 0;
    if (is_set(L"BLOODSH_QUICK", L"quick") || is_set(L"BLOODSH_QUICK", L"1") || is_set(L"BLOODSH_QUICK", L"true")) return 0;
    if (is_set(L"BLOODSH_QUICK", L"0") || is_set(L"BLOODSH_QUICK", L"exact")) return 1;
    wchar_t v[20];
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_QUICK", v, 20);
    if (n && v[0]) return 1;
    return flag || has_file(L"exact");
}

// Whether checks are skipped. On by default, as in main.blood: --quick is still accepted
// and decides nothing on its own any more.
static int quick_on(int flag) {
    (void)flag;
    if (is_set(L"BLOODSH_QUICK", L"off") || is_set(L"BLOODSH_QUICK", L"only")) return 0;
    return !exact_on(asked_exact);
}

static uint8_t *question(const Task *t, int login, int flag, int quick, DWORD *size) {
    static wchar_t dir[2000];
    DWORD d = GetCurrentDirectoryW(2000, dir);
    wchar_t *vars = GetEnvironmentStringsW();
    // A folder on another PC has a name of its own in Bash.
    if (!d || d >= 2000 || !vars || dir[1] != ':') return BECAUSE("a folder on another PC"), NULL;
    size_t v = 0;
    while (vars[v]) v += wcslen(vars + v) + 1;
    size_t room = sizeof(Ask) + 6000 + t->cmd_len + v * 2 + t->words_len + t->input_len;
    uint8_t *b = malloc(room);
    if (b) {
        Ask *a = (Ask *)b;
        *a = (Ask){.magic = ASK_MAGIC};
        if (t->fed) a->how |= ASK_FED;
        else if (t->big) a->how |= ASK_TYPED | ASK_BIG;
        else if (has_input()) a->how |= ASK_TYPED;
        if (strict) a->how |= ASK_NOBASH;
        if (same_file(out, err)) a->how |= ASK_MERGED;
        if (login) a->how |= ASK_LOGIN;
        if (quick_on(quick)) a->how |= ASK_QUICK;
        if (exact_on(asked_exact)) a->how |= ASK_EXACT;
        if (is_set(L"BLOODSH_QUICK", L"off")) a->how |= ASK_OFF;
        if (is_set(L"BLOODSH_QUICK", L"only")) a->how |= ASK_ONLY;
        if (compacts(flag)) a->how |= ASK_COMPACT;
        if (bloody_on(asked_bloody)) a->how |= ASK_BLOODY;
        if (is_set(L"BLOODSH_STATS", L"off")) a->how |= ASK_NO_STATS;
        uint8_t *p = b + sizeof *a;
        a->dir = utf8(dir, p, 6000), p += a->dir;
        a->cmd = t->cmd_len, memcpy(p, t->cmd, t->cmd_len), p += t->cmd_len;
        a->vars = (uint32_t)v * 2, memcpy(p, vars, v * 2), p += v * 2;
        if (t->words_len) a->how |= ASK_SCRIPT, a->words = t->words_len, memcpy(p, t->words, t->words_len), p += t->words_len;
        if (t->input_len && !t->big) a->input = t->input_len, memcpy(p, t->input, t->input_len), p += t->input_len;
        *size = (DWORD)(p - b);
        if (!a->dir || !a->cmd) free(b), b = NULL;
    }
    FreeEnvironmentStringsW(vars);
    return b;
}

// What our programs left running stays, now that we end by ourselves.
static void let_stay(void) {
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = {0};
    if (kept) SetInformationJobObject(kept, JobObjectExtendedLimitInformation, &limit, sizeof limit);
}

// How much of its input it may have in one piece.
#define INPUT_MOST (4u << 20)

// What was read so far, and then what still comes.
static HANDLE rest_in, rest_to;
static DWORD WINAPI hand_on(void *a) {
    static uint8_t buf[65536];
    const Task *t = a;
    DWORD n = t->input_len;
    int ok = put(rest_to, t->input, n);
    while (ok && ReadFile(rest_in, buf, sizeof buf, &n, NULL) && n) ok = put(rest_to, buf, n);
    CloseHandle(rest_to);
    return 0;
}

// Reads all that there is for the command. When that is too much, the programs that read it get it from us as it comes.
static int feed(Task *t) {
    DWORD n = 0;
    if (!(t->input = malloc(INPUT_MOST + 1))) return 0;
    while (t->input_len <= INPUT_MOST && ReadFile(in, t->input + t->input_len, INPUT_MOST + 1 - t->input_len, &n, NULL) && n) t->input_len += n;
    if (t->input_len > INPUT_MOST) {
        HANDLE from, thread;
        rest_in = in;
        if (!CreatePipe(&from, &rest_to, NULL, 1u << 20)) return 0;
        if (!(thread = CreateThread(NULL, 0, hand_on, t, 0, NULL))) return 0;
        CloseHandle(thread), in = from;
        return t->big = 1;
    }
    return t->fed = 1;
}

// Has the daemon run it. -1 if it did not, and Bash can.
static int ask(Task *t, int login, int flag, int quick) {
    static uint8_t buf[65536];
    DWORD size = 0;
    uint8_t *b = question(t, login, flag, quick, &size);
    int began = 0;
    // One that is just closing down hangs up before it says anything: the next one is new.
    for (int go = 0; b && go < 3; go++) {
        HANDLE pipe = call_daemon();
        if (!pipe) break;
        int heard = 0;
        if (put(pipe, b, size)) for (;;) {
            uint8_t head[5];
            uint32_t n, code;
            if (!get(pipe, head, 5)) break;
            memcpy(&n, head + 1, 4);
            heard = 1;
            if (head[0] == SAY_BEGAN && !n) { began = 1; continue; }
            if (head[0] == SAY_OUT || head[0] == SAY_ERR) {
                began = 1;
                while (n) {
                    DWORD k = n > sizeof buf ? sizeof buf : n;
                    if (!get(pipe, buf, k)) break;
                    // Nobody reads it any more: the command ends too, once we have.
                    if (!put(head[0] == SAY_OUT ? out : err, buf, k)) return 141;
                    n -= k;
                }
                if (n) break;
                continue;
            }
            if (head[0] == SAY_CODE && n == 4 && get(pipe, &code, 4)) { let_stay(); return (int)code; }
            if (head[0] == SAY_FEED && !n && !t->fed && !t->big) {
                CloseHandle(pipe), free(b);
                return feed(t) ? ask(t, login, flag, quick) : -1;
            }
            if (head[0] == SAY_BASH && !n) { free(b); tell = pipe; return -1; }
            if (head[0] == SAY_START && n && n < ASK_MOST) {
                uint8_t *row = calloc(n + 8, 1);
                began = 1;
                if (!row || !get(pipe, row, n)) break;
                code = run_row((wchar_t *)row);
                free(row);
                if (!put(pipe, &code, 4)) break;
                continue;
            }
            uint8_t *r = head[0] == SAY_RUN && n >= sizeof(Run) && n < ASK_MOST ? malloc(n + 4) : NULL;
            if (!r || !get(pipe, r, n)) break;
            memset(r + n, 0, 4);
            Run *w = (Run *)r;
            uint8_t *exe = r + sizeof *w, *line = exe + w->exe, *dir = line + w->line, *vars = dir + w->dir;
            DWORD end = 127;
            let_stay();
            if ((uint64_t)w->exe + w->line + w->dir + w->vars + sizeof *w != n) break;
            if (!run((wchar_t *)exe, (wchar_t *)line, (wchar_t *)dir, w->vars ? vars : NULL, w->how, &end)) fprintf(stderr, "bloodsh: could not start %ls\n", (wchar_t *)exe), end = 126;
            end = as_bash(end);
            put(pipe, &end, 4);
            // It counts what ran, and then hangs up itself.
            get(pipe, head, 1);
            return (int)end;
        }
        CloseHandle(pipe);
        if (heard) break;
    }
    free(b);
    let_stay();
    if (!began) return -1;
    fputs("bloodsh: lost the connection while the command ran. It was not started again.\n", stderr);
    return 255;
}

// For --strict-nobash: more ways to say it than those that Bash surely reads the same way, or what is wrong with this one.
static int more_of(const wchar_t *p, Task *t) {
    char sets[200] = "";
    size_t room = wcslen(p) + 1;
    wchar_t *w = malloc(room * sizeof *w);
    int is_cmd = 0;
    if (!w || !*p) return BECAUSE("commands from stdin or a terminal"), -1;
    // Those behind `-c` count too: Claude Code says `-c -l "command"`.
    while (*p == '-') {
        if (word_of(&p, w, 1) < 0) return BECAUSE("quotes of this kind in the command line"), -1;
        if (!wcscmp(w, L"--login") || !wcscmp(w, L"--noprofile") || !wcscmp(w, L"--norc")) continue;
        if (!wcscmp(w, L"--")) break;
        for (const wchar_t *f = w + 1; *f; f++) {
            if (*f == 'c') is_cmd = 1;
            else if (*f == 'e' || *f == 'u') { if (strlen(sets) < 150) sprintf(sets + strlen(sets), "set -%c; ", (char)*f); }
            else if (*f == 'o' && !f[1] && !wcsncmp(p, L"pipefail", 8) && (!p[8] || blank(p[8]))) { if (strlen(sets) < 150) strcat(sets, "set -o pipefail; "); p = skip(p + 8); }
            else if (*f != 'l') {
                // Only a flag that Bash has is logged by its name.
                static const wchar_t *longs[] = {L"--version", L"--help", L"--posix", L"--restricted", L"--verbose", L"--debugger", L"--rcfile", L"--init-file", L"--noediting", L"--dump-strings", L"--dump-po-strings", L"--pretty-print"};
                char log[60] = "unsupported flag: <flag>";
                if (w[1] != '-') w[1] = *f, w[2] = 0;
                int bashs = w[1] != '-' && *f < 128 && strchr("abhikmnoprstvxBCDEHOPT", (char)*f);
                for (int i = 0; i < 12; i++) bashs |= !wcscmp(w, longs[i]);
                if (bashs) snprintf(log, sizeof log, "unsupported flag: %ls", w);
                return BECAUSE_OF(log, "unsupported flag: %ls", w), -1;
            }
        }
    }
    if (!*p) return is_cmd ? BECAUSE("-c without a command") : BECAUSE("commands from stdin or a terminal"), -1;
    uint32_t n = 0;
    if (!is_cmd) {
        const wchar_t *q = p;
        if (!script_of(p, t)) {
            char name[200] = "";
            if (word_of(&q, w, 1) > 0) utf8(w, (uint8_t *)name, sizeof name);
            return BECAUSE_OF("cannot run this as a script (it has to be there, text, up to 256 KB, for sh or bash)", "cannot run this as a script: %s (it has to be there, text, up to 256 KB, for sh or bash)", *name ? name : "a path that only Bash understands"), -1;
        }
    } else {
        // What stands in a word without quotes is meant as it is.
        if (*p == '"' ? word_of(&p, w, 0) < 0 : 1) {
            wchar_t *to = w;
            if (*p == '"') return BECAUSE("quotes of this kind in the command line"), -1;
            for (; *p && !blank(*p); *to++ = *p++) if (wcschr(L"\"'\\", *p)) return BECAUSE("quotes of this kind in the command line"), -1;
            *to = 0, p = skip(p);
        }
        if (!(t->cmd = text_of(w, &t->cmd_len))) return -1;
        // `-c command name words`
        if (*p && !(t->words = malloc(room * 3 + 2))) return -1;
        while (*p) {
            if (word_of(&p, w, 1) < 0) return BECAUSE("quotes of this kind in the command line"), -1;
            t->words[n++] = 0, n += utf8(w, t->words + n, room * 3 + 2 - n), t->words_len = n;
        }
    }
    free(w);
    size_t more = strlen(sets);
    uint8_t *all = malloc(more + t->cmd_len + 1);
    if (!all) return -1;
    memcpy(all, sets, more), memcpy(all + more, t->cmd, t->cmd_len);
    free(t->cmd), t->cmd = all, t->cmd_len += (uint32_t)more;
    return 1;
}

// Runs what this program was called with, and returns its exit code.
int32_t bloodsh_sh(void) {
    const wchar_t *tail = tail_of(GetCommandLineW());
    int login;
    // Ours alone: Bash never sees it.
    static const wchar_t *ours[] = {L"--compact", L"--strict-nobash", L"--quick", L"--bloody", L"--exact"};
    int set[5] = {0};
    for (int i = 0; i < 5;) {
        size_t n = wcslen(ours[i]);
        if (!wcsncmp(tail, ours[i], n) && (!tail[n] || blank(tail[n]))) set[i] = 1, tail = skip(tail + n), i = 0;
        else i++;
    }
    int flag = asked_compact = set[0];
    asked_quick = set[2];
    asked_bloody = set[3];
    asked_exact = set[4];
    strict = no_bash(set[1]);
    wchar_t *cmd = command_of(tail, &login);
    Task task = {0};
    int ready = cmd ? (task.cmd = text_of(cmd, &task.cmd_len)) != NULL : script_of(tail, &task);
    if (!ready && strict && (ready = more_of(tail, &task)) < 0) return refuse(199);
    in = GetStdHandle(STD_INPUT_HANDLE), out = GetStdHandle(STD_OUTPUT_HANDLE), err = GetStdHandle(STD_ERROR_HANDLE);
    // For someone who looks at it, programs use colours and ask questions.
    int plain = out && err && out != INVALID_HANDLE_VALUE && err != INVALID_HANDLE_VALUE && !is_console(out) && !is_console(err);
    int code = ready && (plain || strict) ? ask(&task, login && cmd, flag, set[2]) : -1;
    return code >= 0 ? code : with_bash(tail, cmd, login);
}

static void line_of(const char *how, ...) {
    char t[400];
    va_list a;
    va_start(a, how);
    int n = vsnprintf(t, sizeof t, how, a);
    va_end(a);
    if (n > 0) put(GetStdHandle(STD_OUTPUT_HANDLE), t, (DWORD)n);
}

// One from before `ASK_STOP` answers that with something else. It may be ended if it is only a daemon, no MCP server.
static int is_plain_daemon(HANDLE p) {
    typedef LONG(WINAPI * Query)(HANDLE, int, void *, ULONG, ULONG *);
    Query query = (Query)(void *)GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "NtQueryInformationProcess");
    struct { USHORT len, most; wchar_t *text; wchar_t room[2000]; } line = {0};
    ULONG n;
    return query && query(p, 60, &line, sizeof line, &n) >= 0 && line.len < 3900 && wcsstr(line.text, L"bloodsh.exe") && wcsstr(line.text, L" --daemon");
}

// The pipe if someone listens there, and who that is. 0 if nobody does, -1 if that is another user.
static int find_daemon(HANDLE *pipe, ULONG *id) {
    wchar_t name[256];
    if (!pipe_name(name, 256)) return 0;
    for (ULONGLONG end = GetTickCount64() + 4000;;) {
        *pipe = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, NULL);
        if (*pipe != INVALID_HANDLE_VALUE) break;
        if (GetLastError() == ERROR_FILE_NOT_FOUND) return 0;
        if (GetLastError() != ERROR_PIPE_BUSY || GetTickCount64() > end) return -1;
        WaitNamedPipeW(name, 200);
    }
    if (is_mine(*pipe) && GetNamedPipeServerProcessId(*pipe, id)) return 1;
    CloseHandle(*pipe);
    return -1;
}

// `bloodsh --status` (0), `--start` (1) and `--stop` (2). 3 is for `--report`: only whether it runs.
int32_t bloodsh_life(int32_t what) {
    static const wchar_t *files[] = {L"quick", L"compact", L"bloody", L"nobash", L"exact"};
    HANDLE pipe = NULL;
    ULONG id = 0;
    int found = find_daemon(&pipe, &id);
    if (found < 0) { line_of("bloodsh: something else listens there\n"); return 1; }
    if (what == 3) { line_of(found ? "daemon: running\n" : "daemon: stopped\n"); if (found) CloseHandle(pipe); return 0; }
    if (what == 0) {
        if (found) line_of("daemon: running (PID %lu)\n", id), CloseHandle(pipe);
        else line_of("daemon: stopped\n");
        line_of("settings:");
        int n = 0;
        for (int i = 0; i < 5; i++) if (has_file(files[i])) line_of("%s %ls", n++ ? "," : "", files[i]);
        line_of(n ? "\n" : " none\n");
        if (has_file(L"bloody") && !bloody_packed()) line_of("bloody: pack not installed (run bloodsh --bloody-install)\n");
        return 0;
    }
    if (what == 1) {
        if (found) { line_of("already running (PID %lu)\n", id); CloseHandle(pipe); return 0; }
        to_stay = 1;
        pipe = call_daemon();
        if (!pipe || !GetNamedPipeServerProcessId(pipe, &id)) { line_of("bloodsh: could not start the daemon\n"); return 1; }
        CloseHandle(pipe);
        line_of("started (PID %lu)\n", id);
        // Said as it is: an app can keep all that it starts in a group that ends with it.
        BOOL held = FALSE;
        HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, id);
        if (p && IsProcessInJob(p, NULL, &held) && held) line_of("It may end with the program you started it from. Use another terminal, or bloodsh-setup.exe, to avoid that.\n");
        if (p) CloseHandle(p);
        return 0;
    }
    if (!found) { line_of("already stopped\n"); return 0; }
    HANDLE p = OpenProcess(SYNCHRONIZE | PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, id);
    Ask a = {.magic = ASK_MAGIC, .how = ASK_STOP};
    uint8_t head[5] = {0};
    uint32_t says = 0;
    // One that is ending already just hangs up.
    int told = put(pipe, &a, sizeof a) && get(pipe, head, 5) && head[0] == SAY_CODE && get(pipe, &says, 4);
    CloseHandle(pipe);
    if (told && says == WILL_STAY) { line_of("stopped answering shells. PID %lu is the MCP server of an app and ends with that.\n", id); if (p) CloseHandle(p); return 0; }
    int ended = !p || (told && says != WILL_END ? 0 : WaitForSingleObject(p, 12000) == WAIT_OBJECT_0);
    if (!ended && is_plain_daemon(p)) ended = TerminateProcess(p, 0) && WaitForSingleObject(p, 2000) == WAIT_OBJECT_0;
    if (p) CloseHandle(p);
    if (!ended) { line_of("bloodsh: PID %lu did not end\n", id); return 1; }
    line_of("stopped\n");
    return 0;
}

#ifdef BLOODSH_SH
int main(void) { ExitProcess((UINT)bloodsh_sh()); }
#endif
