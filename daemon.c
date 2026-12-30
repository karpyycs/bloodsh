// The pipe that `bloodsh-sh.exe -c` talks to. Everything that waits is done here, on Windows' own threads: for
// callers, for commands that take long, and for callers that read slowly. Blood (daemon.blood) only gets whole
// requests, says what to do with each and never waits for one.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "file.h"
#include "wire.h"
#include <sddl.h>

// Pipes that wait for a caller at the same time, so that a burst of them need not queue.
#define EARS 8

typedef struct Client {
    struct Client *next;
    HANDLE pipe, wrote;
    OVERLAPPED gone;     // a read that ends when the caller does, or has an exit code to tell
    DWORD told;
    int over;            // it was answered: what is left is to count it
    Ask ask;
    uint8_t *text;       // folder, command, variables
    uint8_t *vars;       // the last in UTF-8
    size_t vars_len;
    ULONGLONG begun;
    uint64_t code, bytes, ms;
    // What to do once Blood is through with it.
    uint8_t *say;
    size_t said, room;
    int32_t kind;        // SAY_CODE, SAY_BASH or SAY_RUN
    uint8_t *run;
    size_t run_len;
    uint8_t *key, *job;  // for a waiting Bash first
    size_t key_len, job_len;
    wchar_t *clean;      // files to remove at the end, `|` between them
    HANDLE file[2];
    wchar_t *name[2];
} Client;

static wchar_t name[256];
static SECURITY_ATTRIBUTES only_me = {sizeof only_me, NULL, FALSE};
static int low;                       // it runs in a sandbox, with fewer rights than the user has
static HANDLE stop, news;
static SRWLOCK lock = SRWLOCK_INIT;
static Client *first, *last;
static volatile LONG active, owed; // here at all, and those that still wait for something from us
static volatile ULONGLONG busy;
static ULONGLONG idle;
static int hosted_for_good;           // an MCP server, which has more to do than this
static volatile ULONGLONG leave;      // when it was told to end
// How long those that are here have for their answer then.
#define DRAIN_MS 10000

static void queue(Client *c) {
    AcquireSRWLockExclusive(&lock);
    c->next = NULL;
    if (last) last->next = c; else first = c;
    last = c;
    ReleaseSRWLockExclusive(&lock);
    ReleaseSemaphore(news, 1, NULL);
}

static void forget(Client *c) {
    DWORD n;
    if (c->gone.hEvent) {
        if (c->told == STILL_ACTIVE) { CancelIoEx(c->pipe, &c->gone); GetOverlappedResult(c->pipe, &c->gone, &n, TRUE); }
        CloseHandle(c->gone.hEvent);
    }
    if (c->wrote) CloseHandle(c->wrote);
    if (c->pipe) CloseHandle(c->pipe);
    for (int i = 0; i < 2; i++) { if (c->file[i]) CloseHandle(c->file[i]); free(c->name[i]); }
    for (wchar_t *p = c->clean, *e; p && *p; p = e) {
        e = p + wcscspn(p, L"|");
        if (*e) *e++ = 0;
        if (*p) DeleteFileW(p);
    }
    free(c->clean), free(c->text), free(c->vars), free(c->say), free(c->run), free(c->key), free(c->job), free(c);
}

// Whether the caller has ended, or ends before `ms`.
static int is_gone(Client *c, DWORD ms) { return WaitForSingleObject(c->gone.hEvent, ms) == WAIT_OBJECT_0; }

// Waits for a caller that reads slowly as long as that lives.
static int send_all(Client *c, const uint8_t *b, size_t n) {
    while (n) {
        OVERLAPPED at = {.hEvent = c->wrote};
        DWORD did = 0;
        ResetEvent(c->wrote);
        if (!WriteFile(c->pipe, b, n > 65536 ? 65536 : (DWORD)n, NULL, &at) && GetLastError() != ERROR_IO_PENDING) return 0;
        HANDLE both[2] = {c->wrote, c->gone.hEvent};
        if (WaitForMultipleObjects(2, both, FALSE, INFINITE) != WAIT_OBJECT_0) CancelIoEx(c->pipe, &at);
        if (!GetOverlappedResult(c->pipe, &at, &did, TRUE) || !did) return 0;
        b += did, n -= did;
    }
    return 1;
}

static int say(Client *c, uint8_t kind, const void *b, size_t n) {
    uint8_t frame[4096 + 5];
    uint32_t size = (uint32_t)n;
    frame[0] = kind;
    memcpy(frame + 1, &size, 4);
    if (n <= 4096) { if (n) memcpy(frame + 5, b, n); return send_all(c, frame, n + 5); }
    return send_all(c, frame, 5) && send_all(c, b, n);
}

// Sends what the command has written since the last time. 0 when nobody is there to read it.
static int look(void *a) {
    static __thread uint8_t buf[65536];
    Client *c = a;
    for (int i = 0; i < 2; i++) {
        if (!c->name[i]) continue;
        if (!c->file[i]) {
            HANDLE f = CreateFileW(c->name[i], GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
            if (f == INVALID_HANDLE_VALUE) continue;
            c->file[i] = f;
        }
        DWORD n = 0;
        while (ReadFile(c->file[i], buf, sizeof buf, &n, NULL) && n) {
            c->bytes += n;
            if (!say(c, i ? SAY_ERR : SAY_OUT, buf, n)) return 0;
        }
    }
    return !is_gone(c, 0);
}

// The rest of a request, after Blood.
static void CALLBACK finish(PTP_CALLBACK_INSTANCE i, void *a) {
    Client *c = a;
    int here = 1;
    if (i) CallbackMayRunLong(i);
    // Two frames at most, each with its kind and size in front. With no waiting Bash to run, the code
    // frame joins the buffered output so the answer leaves in a single write.
    if (here && !c->job && c->kind == SAY_CODE) {
        uint32_t code = (uint32_t)c->code;
        uint8_t *more = realloc(c->say, c->said + 9);
        if (!more) here = 0;
        else {
            c->say = more;
            c->say[c->said] = SAY_CODE;
            uint32_t four = 4;
            memcpy(c->say + c->said + 1, &four, 4);
            memcpy(c->say + c->said + 5, &code, 4);
            if (c->said += 9) here = send_all(c, c->say, c->said);
        }
        c->kind = SAY_BEGAN; // sent: the frame below must not repeat it
    } else if (c->said) here = send_all(c, c->say, c->said);
    if (here && c->job) {
        Watch w = {c->gone.hEvent, look, c};
        here = say(c, SAY_BEGAN, NULL, 0);
        int how = here ? run_warm(c->key, c->key_len, c->job, c->job_len, 0, &c->code, &w) : 2;
        if (how == 0) here = look(c), c->kind = SAY_CODE;
        if (how == 2) here = 0;
    }
    if (here && c->kind == SAY_CODE) {
        uint32_t code = (uint32_t)c->code;
        here = say(c, SAY_CODE, &code, 4);
    } else if (here && c->kind != SAY_BEGAN) here = say(c, (uint8_t)c->kind, c->run, c->run_len);
    // It ends by itself: what we wrote is read by then.
    InterlockedDecrement(&owed);
    is_gone(c, INFINITE);
    DWORD n = 0;
    uint32_t code = 0;
    if (GetOverlappedResult(c->pipe, &c->gone, &n, FALSE) && n == 4) memcpy(&code, &c->told, 4), c->code = code;
    c->told = 0;
    c->ms = GetTickCount64() - c->begun;
    c->over = 1;
    queue(c);
}

static int hear_all(Client *c, void *to, DWORD n) {
    while (n) {
        OVERLAPPED at = {.hEvent = c->wrote};
        DWORD got = 0;
        ResetEvent(c->wrote);
        if (!ReadFile(c->pipe, to, n, NULL, &at) && GetLastError() != ERROR_IO_PENDING) return 0;
        // Who connects and says nothing is no caller.
        if (WaitForSingleObject(c->wrote, 5000) != WAIT_OBJECT_0) CancelIoEx(c->pipe, &at);
        if (!GetOverlappedResult(c->pipe, &at, &got, TRUE) || !got) return 0;
        to = (uint8_t *)to + got, n -= got;
    }
    return 1;
}

static void done_with(Client *c) {
    if (!c->over) InterlockedDecrement(&owed);
    forget(c);
    busy = GetTickCount64();
    InterlockedDecrement(&active);
}

// Has `gone` end when the caller does, or says something.
static int await(Client *c) {
    ResetEvent(c->gone.hEvent);
    c->told = STILL_ACTIVE;
    if (ReadFile(c->pipe, &c->told, 4, NULL, &c->gone) || GetLastError() == ERROR_IO_PENDING) return 1;
    c->told = 0;
    SetEvent(c->gone.hEvent);
    return 0;
}

// Whether the caller is in our group of programs. Every sandbox has one, and may write to other folders than the next:
// none may have its commands run by the daemon of another.
static int is_in_group(HANDLE pipe) {
    ULONG id;
    DWORD size = sizeof(JOBOBJECT_BASIC_PROCESS_ID_LIST) + 4096 * sizeof(ULONG_PTR);
    JOBOBJECT_BASIC_PROCESS_ID_LIST *all = malloc(size);
    int ok = 0;
    if (all && GetNamedPipeClientProcessId(pipe, &id) && QueryInformationJobObject(NULL, JobObjectBasicProcessIdList, all, size, NULL))
        for (DWORD i = 0; i < all->NumberOfProcessIdsInList; i++) ok |= all->ProcessIdList[i] == id;
    free(all);
    return ok;
}

static void CALLBACK meet(PTP_CALLBACK_INSTANCE i, void *a) {
    Client *c = a;
    CallbackMayRunLong(i);
    c->begun = GetTickCount64();
    c->wrote = CreateEventW(NULL, TRUE, FALSE, NULL);
    Ask *k = &c->ask;
    int ok = c->wrote && (!low || is_in_group(c->pipe)) && hear_all(c, k, sizeof *k) && k->magic == ASK_MAGIC && k->dir < ASK_MOST && k->cmd < ASK_MOST && k->vars < ASK_MOST && k->words < ASK_MOST && k->input < ASK_MOST && !(k->vars & 1);
    size_t all = ok ? (size_t)k->dir + k->cmd + k->vars + k->words + k->input : 0;
    if (ok && k->how & ASK_STOP) {
        // Only this user gets as far as here: see `only_me`.
        uint32_t says = hosted_for_good ? WILL_STAY : WILL_END;
        uint8_t frame[9] = {SAY_CODE, 4};
        memcpy(frame + 5, &says, 4);
        DWORD n;
        OVERLAPPED at = {.hEvent = c->wrote};
        ResetEvent(c->wrote);
        if (WriteFile(c->pipe, frame, 9, NULL, &at) || GetLastError() == ERROR_IO_PENDING) GetOverlappedResult(c->pipe, &at, &n, TRUE), FlushFileBuffers(c->pipe);
        // No new caller from here on. It ends in `bloodsh_next`, once the others have their answer.
        if (!leave) leave = GetTickCount64();
        SetEvent(stop);
        done_with(c);
        ReleaseSemaphore(news, 1, NULL);
        return;
    }
    ok = ok && all <= ASK_MOST && (c->text = malloc(all + 2)) && hear_all(c, c->text, (DWORD)all);
    if (ok) {
        // As text for Blood. What is no text there has no place in a command either.
        wchar_t *v = malloc(k->vars + 2);
        ok = v != NULL;
        if (ok) {
            memcpy(v, c->text + k->dir + k->cmd, k->vars);
            int chars = (int)(k->vars / 2), n = chars ? WideCharToMultiByte(CP_UTF8, 0, v, chars, NULL, 0, NULL, NULL) : 0;
            c->vars = malloc((size_t)n + 1);
            ok = c->vars != NULL;
            if (ok && n) WideCharToMultiByte(CP_UTF8, 0, v, chars, (char *)c->vars, n, NULL, NULL), c->vars_len = (size_t)n;
            free(v);
        }
    }
    ok = ok && (c->gone.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL)) && await(c);
    if (ok) queue(c); else done_with(c);
}

static HANDLE new_ear(int is_first) {
    return CreateNamedPipeW(name, PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED | (is_first ? FILE_FLAG_FIRST_PIPE_INSTANCE : 0),
                            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS, PIPE_UNLIMITED_INSTANCES, 65536, 65536, 0, &only_me);
}

static DWORD WINAPI listen_on(void *a) {
    HANDLE pipe = a;
    OVERLAPPED at = {.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL)};
    HANDLE both[2] = {stop, at.hEvent};
    DWORD n;
    while (pipe != INVALID_HANDLE_VALUE && at.hEvent) {
        ResetEvent(at.hEvent);
        int here = ConnectNamedPipe(pipe, &at) != 0;
        if (!here) {
            DWORD why = GetLastError();
            if (why == ERROR_PIPE_CONNECTED) here = 1;
            else if (why == ERROR_IO_PENDING) {
                if (WaitForMultipleObjects(2, both, FALSE, INFINITE) == WAIT_OBJECT_0) CancelIoEx(pipe, &at);
                here = GetOverlappedResult(pipe, &at, &n, TRUE) != 0;
            }
        }
        if (WaitForSingleObject(stop, 0) == WAIT_OBJECT_0) break;
        // The next one first, so that the name is never without a listener.
        HANDLE next = new_ear(0);
        Client *c = here ? calloc(1, sizeof *c) : NULL;
        if (c) {
            c->pipe = pipe;
            InterlockedIncrement(&active), InterlockedIncrement(&owed);
            busy = GetTickCount64();
            if (!TrySubmitThreadpoolCallback(meet, c, NULL)) done_with(c);
        } else CloseHandle(pipe);
        pipe = next;
        if (pipe == INVALID_HANDLE_VALUE) Sleep(50), pipe = new_ear(0);
    }
    if (pipe != INVALID_HANDLE_VALUE) CloseHandle(pipe);
    if (at.hEvent) CloseHandle(at.hEvent);
    return 0;
}

// The right for this sign-in too: a sandbox takes away what is only the user's.
static int logon_entry(wchar_t *to, size_t room) {
    union { TOKEN_GROUPS g; BYTE b[256]; } t;
    HANDLE token;
    DWORD n;
    wchar_t *text = NULL;
    int ok = 0;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) return 0;
    if (GetTokenInformation(token, TokenLogonSid, &t, sizeof t, &n) && t.g.GroupCount && ConvertSidToStringSidW(t.g.Groups[0].Sid, &text)) {
        ok = swprintf(to, room, L"(A;;GA;;;%ls)", text) > 0;
        LocalFree(text);
    }
    CloseHandle(token);
    return ok;
}

// Opens the pipe and listens. 0 when another bloodsh does already, or it can't be done safely. `ms` is how long
// `bloodsh_next` waits without a caller before it gives up; 0 is for ever.
int32_t bloodsh_host(uint64_t ms, int32_t is_server) {
    wchar_t sid[200], who[600], also[240] = L"";
    int high = 0;
    if (!pipe_name(name, 256) || !user_sid(GetCurrentProcess(), sid, 200, &high)) return 0;
    // In a sandbox only for who gave us a name of its own, and see `is_in_group`.
    low = high < 0;
    if (low && (!GetEnvironmentVariableW(L"BLOODSH_PIPE", NULL, 0) || !logon_entry(also, 240))) return 0;
    // This user and nobody else, and nothing that runs with fewer rights than we do.
    swprintf(who, 600, L"D:P(A;;GA;;;%ls)%lsS:(ML;;NWNR;;;%ls)", sid, also, high > 0 ? L"HI" : low ? L"LW" : L"ME");
    if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(who, SDDL_REVISION_1, &only_me.lpSecurityDescriptor, NULL)) return 0;
    HANDLE ear = new_ear(1);
    if (ear == INVALID_HANDLE_VALUE) return 0;
    stop = CreateEventW(NULL, TRUE, FALSE, NULL);
    news = CreateSemaphoreW(NULL, 0, 0x7FFFFFFF, NULL);
    idle = ms;
    hosted_for_good = is_server;
    busy = GetTickCount64();
    if (!stop || !news) { CloseHandle(ear); return 0; }
    for (int i = 0; i < EARS; i++) {
        HANDLE h = i ? new_ear(0) : ear, t = h == INVALID_HANDLE_VALUE ? NULL : CreateThread(NULL, 65536, listen_on, h, 0, NULL);
        if (t) CloseHandle(t);
        else if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    }
    return 1;
}

// The next request that is there, or is over. 0 when it is time to go. `facts`: whether it is over, `how` it was
// asked, how long its folder, command and variables are, its exit code, the bytes it printed, the time it took, and how
// long its words and its input are.
uint64_t bloodsh_next(uint64_t *facts, size_t n) {
    for (;;) {
        ULONGLONG t = GetTickCount64(), end = busy + idle;
        if (leave) {
            AcquireSRWLockShared(&lock);
            int more = first != NULL;
            ReleaseSRWLockShared(&lock);
            if (!more && (owed <= 0 || t > leave + DRAIN_MS)) { if (active) Sleep(20); return 0; }
        }
        DWORD ms = leave ? 10 : !idle ? INFINITE : active ? 1000 : end > t ? (DWORD)(end - t < 60000 ? end - t : 60000) : 0;
        if (WaitForSingleObject(news, ms) == WAIT_OBJECT_0 && first) break;
        // One that connects right now is told nothing and comes again.
        if (!leave && idle && !active && GetTickCount64() >= busy + idle) { SetEvent(stop); return 0; }
    }
    AcquireSRWLockExclusive(&lock);
    Client *c = first;
    if (c && !(first = c->next)) last = NULL;
    ReleaseSRWLockExclusive(&lock);
    if (!c || n < 10) return 0;
    uint64_t all[10] = {(uint64_t)c->over, c->ask.how, c->ask.dir, c->ask.cmd, c->vars_len, c->code, c->bytes, c->ms, c->ask.words, c->ask.input};
    memcpy(facts, all, sizeof all);
    return (uint64_t)(uintptr_t)c;
}

// Its folder (0), command (1), variables (2), words (3) or input (4).
void bloodsh_part(uint64_t client, uint64_t which, uint8_t *out, size_t n) {
    Client *c = (Client *)(uintptr_t)client;
    if (which == 2) memcpy(out, c->vars, n < c->vars_len ? n : c->vars_len);
    else {
        const Ask *k = &c->ask;
        size_t at[5] = {0, k->dir, 0, (size_t)k->dir + k->cmd + k->vars, (size_t)k->dir + k->cmd + k->vars + k->words}, len[5] = {k->dir, k->cmd, 0, k->words, k->input};
        if (which < 5) memcpy(out, c->text + at[which], n < len[which] ? n : len[which]);
    }
}

// Output for it, kept until `bloodsh_answer`.
void bloodsh_say(uint64_t client, uint64_t kind, const uint8_t *b, size_t n) {
    Client *c = (Client *)(uintptr_t)client;
    if (!n && kind != SAY_BEGAN) return;
    uint32_t size = (uint32_t)n;
    uint8_t *more = realloc(c->say, c->said + n + 5);
    if (!more) return;
    c->say = more;
    c->say[c->said] = (uint8_t)kind;
    memcpy(c->say + c->said + 1, &size, 4);
    if (n) memcpy(c->say + c->said + 5, b, n);
    c->said += n + 5;
    if (kind != SAY_BEGAN) c->bytes += n;
}

// Tells it at once that the command must not run again: it is about to change something.
void bloodsh_began(uint64_t client) { say((Client *)(uintptr_t)client, SAY_BEGAN, NULL, 0); }

// Output for it, right now: what it asked for takes long. 0 when nobody is there any more.
int32_t bloodsh_tell(uint64_t client, uint64_t kind, const uint8_t *b, size_t n) {
    Client *c = (Client *)(uintptr_t)client;
    c->bytes += n;
    return !n || say(c, (uint8_t)kind, b, n);
}

int32_t bloodsh_here(uint64_t client) { return !is_gone((Client *)(uintptr_t)client, 0); }

// How many requests take long right now, after `more` came or went.
static volatile LONG slow;
int64_t bloodsh_slow(int64_t more) { return InterlockedAdd(&slow, (LONG)more); }

int far_start(uint64_t client, const uint8_t *text, size_t n) { return say((Client *)(uintptr_t)client, SAY_START, text, n); }
HANDLE far_event(uint64_t client) { return ((Client *)(uintptr_t)client)->gone.hEvent; }

// A pipe that a program of the client writes to: only this user can.
int far_pipe(HANDLE *r, wchar_t to[80]) {
    static volatile LONG number;
    swprintf(to, 80, L">\\\\.\\pipe\\bloodsh-far-%lu-%ld-%llu", GetCurrentProcessId(), InterlockedIncrement(&number), GetTickCount64());
    *r = CreateNamedPipeW(to + 1, PIPE_ACCESS_INBOUND | FILE_FLAG_OVERLAPPED | FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_REJECT_REMOTE_CLIENTS, 1, 65536, 65536, 0, &only_me);
    if (*r == INVALID_HANDLE_VALUE) *r = NULL;
    return *r != NULL;
}

// Waits until the programs of the client have ended. 0 if it has itself.
int far_code(uint64_t client, DWORD *code) {
    Client *c = (Client *)(uintptr_t)client;
    DWORD n = 0;
    if (!GetOverlappedResult(c->pipe, &c->gone, &n, TRUE) || n != 4) { SetEvent(c->gone.hEvent); return 0; }
    *code = c->told;
    return await(c);
}

static uint8_t *copy(const uint8_t *b, size_t n) {
    uint8_t *c = malloc(n + 1);
    if (c && n) memcpy(c, b, n);
    return c;
}

// Ends it, in the background: with `code`, or by having the caller run Bash (`kind` SAY_BASH) or `exe` (SAY_RUN).
// With a `job` a waiting Bash of `key` runs that first, and the rest is only for when none waits.
void bloodsh_answer(uint64_t client, uint64_t kind, uint64_t code, const uint8_t *exe, size_t exe_len, const uint8_t *line, size_t line_len, const uint8_t *dir, size_t dir_len,
                    const uint16_t *vars, size_t vars_len, const uint8_t *key, size_t key_len, const uint8_t *job, size_t job_len, const uint8_t *clean, size_t clean_len) {
    Client *c = (Client *)(uintptr_t)client;
    c->kind = (int32_t)(kind & 0xFF), c->code = code;
    if (clean_len) c->clean = wide(clean, clean_len);
    if (c->kind == SAY_RUN) {
        wchar_t *part[3] = {wide(exe, exe_len), wide(line, line_len), wide(dir, dir_len)};
        Run r = {.how = (uint32_t)(kind >> 8)};
        if (part[0] && part[1] && part[2]) {
            r.exe = (uint32_t)(wcslen(part[0]) + 1) * 2, r.line = (uint32_t)(wcslen(part[1]) + 1) * 2, r.dir = (uint32_t)(wcslen(part[2]) + 1) * 2, r.vars = (uint32_t)vars_len * 2;
            c->run_len = sizeof r + r.exe + r.line + r.dir + r.vars;
            uint8_t *p = c->run = malloc(c->run_len);
            if (p) {
                memcpy(p, &r, sizeof r), p += sizeof r;
                memcpy(p, part[0], r.exe), p += r.exe;
                memcpy(p, part[1], r.line), p += r.line;
                memcpy(p, part[2], r.dir), p += r.dir;
                memcpy(p, vars, r.vars);
            }
        }
        for (int i = 0; i < 3; i++) free(part[i]);
        if (!c->run) c->kind = SAY_CODE, c->code = 1;
    }
    if (job_len) {
        c->key = copy(key, key_len), c->key_len = key_len;
        c->job = copy(job, job_len), c->job_len = job_len;
        // Behind the folder are the two files.
        const uint8_t *out = memchr(job, 0, job_len), *err = out ? memchr(out + 1, 0, job_len - (size_t)(out + 1 - job)) : NULL;
        const uint8_t *cmd = err ? memchr(err + 1, 0, job_len - (size_t)(err + 1 - job)) : NULL;
        if (!c->key || !c->job || !cmd) free(c->job), c->job = NULL;
        else {
            c->name[0] = wide(out + 1, (size_t)(err - out - 1));
            if (cmd > err + 1) c->name[1] = wide(err + 1, (size_t)(cmd - err - 1));
        }
    }
    if (!TrySubmitThreadpoolCallback(finish, c, NULL)) finish(NULL, c);
}

void bloodsh_free(uint64_t client) { done_with((Client *)(uintptr_t)client); }

// Takes no more callers, and waits until those that are here have their answer.
void bloodsh_drain(void) {
    if (!stop) return;
    SetEvent(stop);
    while (owed) Sleep(5);
    // The last one still has to read it.
    if (active) Sleep(20);
}
