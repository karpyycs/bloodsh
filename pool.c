// Bash started ahead of time. Most of what Bash takes is its start, so a few wait here with that behind
// them. Each runs one command and is gone, so nothing one command did is there for the next.
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <windows.h>
#include "file.h"

#define MOST 4
typedef struct { HANDLE proc, thread, job, in, out; } Ready;
// What to start: Bash, its command line, the folder and the environment. `key` tells one such set from the next.
// `ready` are those that wait.
typedef struct { volatile LONG users; wchar_t *key, *exe, *line, *dir, *vars; Ready ready[MOST]; int waiting, starting; ULONGLONG used; } Set;
static SRWLOCK lock = SRWLOCK_INIT;
// One for MCP, and two for shells (`RAW_KEY` in pool.blood): each has the variables of its caller.
#define SETS 3
static Set *sets[SETS];

static Set *find_set(const wchar_t *key) {
    for (int i = 0; i < SETS; i++) if (sets[i] && !wcscmp(sets[i]->key, key)) return sets[i];
    return NULL;
}
static int current(const Set *s) {
    for (int i = 0; i < SETS; i++) if (sets[i] == s) return 1;
    return 0;
}

wchar_t *wide(const uint8_t *t, size_t n) {
    int len = n ? MultiByteToWideChar(CP_UTF8, 0, (const char *)t, (int)n, NULL, 0) : 0;
    wchar_t *w = calloc((size_t)len + 2, sizeof *w);
    if (w && len) MultiByteToWideChar(CP_UTF8, 0, (const char *)t, (int)n, w, len);
    return w;
}
static void leave(Set *s) { if (s && !InterlockedDecrement(&s->users)) free(s->key), free(s->exe), free(s->line), free(s->dir), free(s->vars), free(s); }

// Ends it and all it started, and waits for that: a folder or file it had open is free after this.
static void end(Ready *r) {
    if (r->job) TerminateJobObject(r->job, 1);
    if (r->proc) WaitForSingleObject(r->proc, 2000), CloseHandle(r->proc);
    if (r->thread) CloseHandle(r->thread);
    if (r->in) CloseHandle(r->in);
    if (r->out) CloseHandle(r->out);
    if (r->job) CloseHandle(r->job);
    *r = (Ready){0};
}

// A pipe that can be read and waited for together with a process: `r` is ours, `w` the program's.
int make_pipe(HANDLE *r, HANDLE *w, DWORD room) {
    static volatile LONG number;
    wchar_t name[80];
    SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
    swprintf(name, 80, L"\\\\.\\pipe\\bloodsh-%lu-%ld-%lu", GetCurrentProcessId(), InterlockedIncrement(&number), GetTickCount());
    *r = CreateNamedPipeW(name, PIPE_ACCESS_INBOUND | FILE_FLAG_OVERLAPPED | FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_REJECT_REMOTE_CLIENTS, 1, room, room, 0, NULL);
    if (*r == INVALID_HANDLE_VALUE) { *r = NULL; return 0; }
    *w = CreateFileW(name, GENERIC_WRITE | FILE_READ_ATTRIBUTES, 0, &yes, OPEN_EXISTING, 0, NULL);
    if (*w == INVALID_HANDLE_VALUE) { CloseHandle(*r); *r = *w = NULL; return 0; }
    return 1;
}

// Starts a program with these three, which it alone gets, in a group that ends with `job`.
int start_in_job(const wchar_t *exe, const wchar_t *line, const wchar_t *dir, const wchar_t *vars, HANDLE in, HANDLE out, HANDLE err, HANDLE *job, PROCESS_INFORMATION *p) {
    SIZE_T room = 0;
    int ok = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &room);
    LPPROC_THREAD_ATTRIBUTE_LIST list = malloc(room);
    wchar_t *cmd = _wcsdup(line);
    *job = NULL;
    if (cmd && list && InitializeProcThreadAttributeList(list, 1, 0, &room)) {
        HANDLE pass[3] = {in, out, err};
        STARTUPINFOEXW s = {.StartupInfo = {.cb = sizeof s, .dwFlags = STARTF_USESTDHANDLES, .hStdInput = in, .hStdOutput = out, .hStdError = err}, .lpAttributeList = list};
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = {.BasicLimitInformation = {.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE}};
        *job = CreateJobObjectW(NULL, NULL);
        ok = *job && SetInformationJobObject(*job, JobObjectExtendedLimitInformation, &limit, sizeof limit) &&
             UpdateProcThreadAttribute(list, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, pass, (out == err ? 2 : 3) * sizeof *pass, NULL, NULL) &&
             CreateProcessW(exe, cmd, NULL, NULL, TRUE, CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT, (void *)vars, dir, &s.StartupInfo, p);
        // In the group before it runs, so that nothing it starts can be outside.
        if (ok && (!AssignProcessToJobObject(*job, p->hProcess) || ResumeThread(p->hThread) == (DWORD)-1)) {
            TerminateProcess(p->hProcess, 1);
            CloseHandle(p->hProcess), CloseHandle(p->hThread);
            ok = 0;
        }
        DeleteProcThreadAttributeList(list);
    }
    if (!ok && *job) CloseHandle(*job), *job = NULL;
    free(cmd), free(list);
    return ok;
}

static int start_one(const Set *set, Ready *r) {
    HANDLE in = NULL, out = NULL, none;
    SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
    PROCESS_INFORMATION p = {0};
    *r = (Ready){0};
    none = CreateFileW(L"NUL", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &yes, OPEN_EXISTING, 0, NULL);
    int ok = none != INVALID_HANDLE_VALUE && make_pipe(&r->out, &out, 4096) && CreatePipe(&in, &r->in, NULL, 65536) && SetHandleInformation(in, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT) &&
             start_in_job(set->exe, set->line, set->dir, set->vars, in, out, none, &r->job, &p);
    if (ok) r->proc = p.hProcess, r->thread = p.hThread;
    if (in) CloseHandle(in);
    if (out) CloseHandle(out);
    if (none != INVALID_HANDLE_VALUE) CloseHandle(none);
    if (!ok) end(r);
    return ok;
}

// Reads into `to` for at most `ms`. Returns the bytes, 0 when it is closed or time ran out.
static DWORD hear(HANDLE pipe, char *to, DWORD n, DWORD ms) {
    OVERLAPPED at = {.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL)};
    DWORD got = 0;
    if (!at.hEvent) return 0;
    if (ReadFile(pipe, to, n, NULL, &at) || GetLastError() == ERROR_IO_PENDING) {
        if (WaitForSingleObject(at.hEvent, ms) != WAIT_OBJECT_0) CancelIoEx(pipe, &at);
        if (!GetOverlappedResult(pipe, &at, &got, TRUE)) got = 0;
    }
    CloseHandle(at.hEvent);
    return got;
}
static void CALLBACK end_later(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    end(a);
    free(a);
}

static void CALLBACK start_ready(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    Set *s = a;
    Ready r;
    int ok = start_one(s, &r);
    char w = 0;
    // Once it says that it waits (`W`) it is halted there. Git's Bash looks at a pipe only every 16 ms, and
    // a wait that ended meanwhile is over at once when it goes on. Nor does it cost anything until then.
    if (ok && (hear(r.out, &w, 1, 10000) != 1 || w != 'W' || SuspendThread(r.thread) == (DWORD)-1)) ok = 0, end(&r);
    AcquireSRWLockExclusive(&lock);
    if (current(s)) {
        s->starting--;
        if (ok && s->waiting < MOST) s->ready[s->waiting++] = r, ok = 0;
    }
    ReleaseSRWLockExclusive(&lock);
    // Of a set that is over.
    if (ok) end(&r);
    leave(s);
}

// Has `want` of them wait, started in the background. Returns 1 when the set for `key` is not known yet:
// then call again with all of it. Those of an older set end.
int32_t bloodsh_warm(const uint8_t *key, size_t key_len, const uint8_t *exe, size_t exe_len, const uint8_t *line, size_t line_len, const uint8_t *dir, size_t dir_len,
                     const uint16_t *vars, size_t vars_len, uint64_t want) {
    wchar_t *k = wide(key, key_len);
    Ready old[MOST];
    int olds = 0, go = 0;
    if (!k) return 0;
    AcquireSRWLockExclusive(&lock);
    Set *s = find_set(k);
    if (!s) {
        s = exe_len ? calloc(1, sizeof *s) : NULL;
        if (s) {
            *s = (Set){1, _wcsdup(k), wide(exe, exe_len), wide(line, line_len), wide(dir, dir_len), malloc(vars_len * sizeof *vars + 4), {{0}}, 0, 0, 0};
            if (s->vars) memcpy(s->vars, vars, vars_len * sizeof *vars), memset(s->vars + vars_len, 0, 4);
            if (!s->key || !s->exe || !s->line || !s->dir || !s->vars) leave(s), s = NULL;
        }
        if (!s) { ReleaseSRWLockExclusive(&lock); free(k); return !exe_len; }
        int at = 0;
        // The one that was not used for longest makes room.
        if (!wcsncmp(k, L"raw ", 4)) for (at = 1; sets[at] && at < SETS - 1; at++) {}
        if (at == SETS - 1 && sets[at] && sets[1]->used < sets[at]->used) at = 1;
        if (sets[at]) {
            olds = sets[at]->waiting;
            memcpy(old, sets[at]->ready, sizeof old);
            leave(sets[at]);
        }
        sets[at] = s;
    }
    s->used = GetTickCount64();
    for (; s->waiting + s->starting < (int)want && s->waiting + s->starting < MOST; s->starting++, go++) InterlockedIncrement(&s->users);
    ReleaseSRWLockExclusive(&lock);
    free(k);
    for (int i = 0; i < go; i++)
        if (!TrySubmitThreadpoolCallback(start_ready, s, NULL)) { AcquireSRWLockExclusive(&lock); if (current(s)) s->starting--; ReleaseSRWLockExclusive(&lock); leave(s); }
    for (int i = 0; i < olds; i++) end(&old[i]);
    return 0;
}

// Closes it without ending what it started: that lives on, as it does after `bash -c`.
static void let_go(Ready *r) {
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION none = {0};
    if (r->job && SetInformationJobObject(r->job, JobObjectExtendedLimitInformation, &none, sizeof none)) CloseHandle(r->job), r->job = NULL;
    else { end(r); return; }
    CloseHandle(r->proc), CloseHandle(r->thread), CloseHandle(r->in), CloseHandle(r->out);
    *r = (Ready){0};
}

// Has one run `job`, which is a folder, a file for the output, one for stderr and a command, a zero behind each.
// It says `R` once it runs, and at the end `E` and the exit code, if nothing is left that Bash does on its way out.
// Returns 0 and the code, 1 when time ran out, or -1 if the command never began, so that it can run elsewhere.
int32_t bloodsh_run_warm(const uint8_t *key, size_t key_len, const uint8_t *job, size_t job_len, uint64_t ms, uint64_t *code, size_t code_len) {
    return code_len ? run_warm(key, key_len, job, job_len, ms, code, NULL) : -1;
}

// The same. With `w` it has no time limit: `w->look` is called every few milliseconds, and the command is stopped
// (2) once `w->gone` is set or that returns 0.
int run_warm(const uint8_t *key, size_t key_len, const uint8_t *job, size_t job_len, uint64_t ms, uint64_t *code, Watch *w) {
    wchar_t *k = wide(key, key_len);
    Ready r = {0};
    AcquireSRWLockExclusive(&lock);
    Set *s = k ? find_set(k) : NULL;
    if (s && s->waiting) {
        r = s->ready[0];
        memmove(s->ready, s->ready + 1, (size_t)--s->waiting * sizeof *s->ready);
        s->used = GetTickCount64();
    }
    ReleaseSRWLockExclusive(&lock);
    free(k);
    if (!r.proc) return -1;
    DWORD nap = 5;
    DWORD sent = 0, got = 0;
    OVERLAPPED at = {.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL)};
    char said[256], more[256];
    size_t len = 0;
    int result = -1, done = 0, reading = 0, open = at.hEvent != NULL;
    ULONGLONG until = w ? ~0ull : GetTickCount64() + ms, soon = GetTickCount64() + 5000;
    if (open && WriteFile(r.in, job, (DWORD)job_len, &sent, NULL) && sent == job_len && ResumeThread(r.thread) != (DWORD)-1) for (;;) {
        if (open && !reading) {
            ResetEvent(at.hEvent);
            // Done at once or not, the event says so.
            if (ReadFile(r.out, more, sizeof more, NULL, &at) || GetLastError() == ERROR_IO_PENDING) reading = 1;
            else open = 0;
        }
        int began = len && said[0] == 'R';
        ULONGLONG t = GetTickCount64(), stop = began || until < soon ? until : soon;
        HANDLE all[3] = {at.hEvent, r.proc, w ? w->gone : NULL};
        DWORD left = t < stop ? (DWORD)(stop - t) : 0;
        if (w && began) left = nap;
        DWORD what = WaitForMultipleObjects((reading ? 2 : 1) + (w ? 1 : 0), reading ? all : all + 1, FALSE, left);
        if (w && what == (DWORD)WAIT_OBJECT_0 + (reading ? 2 : 1)) { result = 2; break; }
        if (w && began && what == WAIT_TIMEOUT) {
            if (nap < 50) nap += nap / 2;
            if (w->look(w->arg)) continue;
            result = 2;
            break;
        }
        if (what == WAIT_TIMEOUT || what == WAIT_FAILED) { result = began ? 1 : -1; break; }
        if (reading && what == WAIT_OBJECT_0) {
            reading = 0;
            if (!GetOverlappedResult(r.out, &at, &got, FALSE)) { open = 0; continue; }
            if (got > sizeof said - len) got = (DWORD)(sizeof said - len);
            memcpy(said + len, more, got);
            len += got;
            if (len && said[0] != 'R') break;
            if (len > 3 && said[1] == 'E' && said[len - 1] == '\n') { said[len - 1] = 0; code[0] = strtoul(said + 2, NULL, 10); result = 0, done = 1; break; }
            continue;
        }
        // It is gone, and all it had to say was read before this: the event comes first.
        DWORD c = 1;
        if (began) { GetExitCodeProcess(r.proc, &c); code[0] = c; result = 0; }
        break;
    }
    if (reading) { CancelIoEx(r.out, &at); GetOverlappedResult(r.out, &at, &got, TRUE); }
    if (at.hEvent) CloseHandle(at.hEvent);
    if (w && !result) { let_go(&r); return result; }
    // One that got to its end has let go of the folder and the output already. Closing it takes a while.
    Ready *late = done ? malloc(sizeof r) : NULL;
    if (late) *late = r;
    if (!late || !TrySubmitThreadpoolCallback(end_later, late, NULL)) free(late), end(&r);
    return result;
}
