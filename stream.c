// Programs whose output is read while they run, for `python x.py | head -2`: once `head` has enough the pipe is
// closed, and the program finds out when it next writes, as it does in Bash. Several can stand in a row, each reading
// what the one before prints. They start here, or in the shell client that asked (daemon.c): then they can have its
// own input and output.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "file.h"

#define ROW 8
typedef struct { int how; unsigned limit; wchar_t *exe, *line, *dir, *vars; size_t vars_len; } Member;
typedef struct {
    uint64_t client;
    wchar_t *in, *to, *errs; // see `new_file`
    Member row[ROW];
    int count, started;
    HANDLE proc[ROW], job[ROW], out;
    OVERLAPPED at;
    int reading, ended; // `reading` is 2 until the client has opened the pipe
    size_t len, pos;
    char buf[65536];
} Run;
typedef struct { HANDLE to; size_t len; char text[]; } Feed;
enum { QUIET = 1, MERGED = 2, SILENT = 4 };

static DWORD WINAPI feed(void *a) {
    Feed *f = a;
    DWORD n = 0;
    // It may not want all of it.
    for (size_t i = 0; i < f->len && WriteFile(f->to, f->text + i, (DWORD)(f->len - i > 65536 ? 65536 : f->len - i), &n, NULL); i += n) {}
    CloseHandle(f->to);
    free(f);
    return 0;
}

// `=path` is a new file, `+path` goes on at the end of one, `<path` is read. Anything else is nowhere. `&path` is `+path`
// for Git's own programs, which take a file that can only be added to for one they can't write. It has a place of its
// own, so two that write there have to share one: see `same_file`.
HANDLE new_file(const wchar_t *p) {
    SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
    DWORD all = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
    if (*p == '=') return CreateFileW(p + 1, GENERIC_READ | GENERIC_WRITE, all, &yes, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (*p == '+') return CreateFileW(p + 1, FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE, all, &yes, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (*p == '&') {
        HANDLE f = CreateFileW(p + 1, GENERIC_READ | GENERIC_WRITE, all, &yes, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        LARGE_INTEGER none = {0};
        if (f != INVALID_HANDLE_VALUE) SetFilePointerEx(f, none, NULL, FILE_END);
        return f;
    }
    if (*p == '<') return CreateFileW(p + 1, GENERIC_READ, all, &yes, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    return CreateFileW(L"NUL", GENERIC_READ | GENERIC_WRITE, all, &yes, OPEN_EXISTING, 0, NULL);
}

HANDLE same_file(HANDLE h) {
    HANDLE two = INVALID_HANDLE_VALUE;
    return DuplicateHandle(GetCurrentProcess(), h, GetCurrentProcess(), &two, 0, TRUE, DUPLICATE_SAME_ACCESS) ? two : INVALID_HANDLE_VALUE;
}

static void drop(Run *r) {
    for (int i = 0; i < r->count; i++) free(r->row[i].exe), free(r->row[i].line), free(r->row[i].dir), free(r->row[i].vars);
    for (int i = 0; i < ROW; i++) { if (r->proc[i]) CloseHandle(r->proc[i]); if (r->job[i]) CloseHandle(r->job[i]); }
    if (r->out) CloseHandle(r->out);
    if (r->at.hEvent) CloseHandle(r->at.hEvent);
    free(r->in), free(r->to), free(r->errs), free(r);
}

// Programs to start in a row. `client` is who starts them, 0 is us. The first reads `in`, the last writes to `to` and
// all say `errs`: a file as in `new_file`, `|` for us, and `-` for what the client has itself.
uint64_t bloodsh_row(uint64_t client, const uint8_t *in, size_t in_len, const uint8_t *to, size_t to_len, const uint8_t *errs, size_t errs_len) {
    Run *r = calloc(1, sizeof *r);
    if (!r) return 0;
    r->client = client, r->in = wide(in, in_len), r->to = wide(to, to_len), r->errs = wide(errs, errs_len);
    if (!r->in || !r->to || !r->errs) { drop(r); return 0; }
    return (uint64_t)(uintptr_t)r;
}

// One more of them. `how`: 1 is `2>/dev/null`, 2 is `2>&1` and 4 is `>/dev/null`;
// 8 asks a client how each of them ended, see `run_row`. What is above the lowest byte are the milliseconds it may take, which only a client looks at.
void bloodsh_add(uint64_t run, const uint8_t *exe, size_t exe_len, const uint8_t *line, size_t line_len, const uint8_t *dir, size_t dir_len, const uint16_t *vars, size_t vars_len, uint64_t how) {
    Run *r = (Run *)(uintptr_t)run;
    if (r->count == ROW) { r->started = -1; return; }
    Member *m = &r->row[r->count++];
    *m = (Member){(int)(how & 255), (unsigned)(how >> 8), wide(exe, exe_len), wide(line, line_len), wide(dir, dir_len), calloc(vars_len + 2, 2), vars_len};
    if (!m->exe || !m->line || !m->dir || !m->vars) r->started = -1;
    else memcpy(m->vars, vars, vars_len * 2);
}

static size_t join(uint8_t *to, size_t n, const wchar_t *s, size_t len) {
    if (to) memcpy(to + n, s, len * 2);
    return n + len * 2;
}

// Everything as one text, each piece with a zero behind it.
static uint8_t *as_text(Run *r, const wchar_t *out, size_t *size) {
    uint8_t *b = NULL;
    for (;;) {
        size_t n = join(b, 0, r->in, wcslen(r->in) + 1);
        n = join(b, n, out, wcslen(out) + 1), n = join(b, n, r->errs, wcslen(r->errs) + 1);
        for (int i = 0; i < r->count; i++) {
            Member *m = &r->row[i];
            wchar_t how[2] = {(wchar_t)('0' + m->how), 0};
            n = join(b, n, how, 2);
            wchar_t limit[16];
            if (m->limit) n = join(b, n, limit, (size_t)_snwprintf(limit, 16, L"|%u|", m->limit));
            n = join(b, n, m->exe, wcslen(m->exe) + 1), n = join(b, n, m->line, wcslen(m->line) + 1), n = join(b, n, m->dir, wcslen(m->dir) + 1);
            // Two zeros end the variables.
            size_t v = 0;
            while (m->vars[v]) v += wcslen(m->vars + v) + 1;
            n = join(b, n, m->vars, v + 1);
        }
        n = join(b, n, L"", 1);
        if (b) { *size = n; return b; }
        if (!(b = malloc(n))) return NULL;
    }
}

static int start_far(Run *r) {
    wchar_t pipe[80];
    size_t n = 0;
    int ours = !wcscmp(r->to, L"|"), ok;
    if (ours && !far_pipe(&r->out, pipe)) return 0;
    uint8_t *b = as_text(r, ours ? pipe : r->to, &n);
    ok = b && far_start(r->client, b, n);
    free(b);
    if (ok && ours) {
        if (ConnectNamedPipe(r->out, &r->at) || GetLastError() == ERROR_IO_PENDING) r->reading = 2;
        else ok = GetLastError() == ERROR_PIPE_CONNECTED;
    }
    return ok;
}

// Starts them. `input` is what the first reads when `in` was `|`. 0 if that did not work, and then nothing runs.
int32_t bloodsh_go(uint64_t run, const uint8_t *input, size_t input_len) {
    Run *r = (Run *)(uintptr_t)run;
    if (r->started || !r->count || !(r->at.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL))) return 0;
    if (r->client) return r->started = start_far(r);
    int fed = !wcscmp(r->in, L"|"), ours = !wcscmp(r->to, L"|"), ok = 1;
    Feed *f = fed ? malloc(sizeof *f + input_len) : NULL;
    HANDLE in = NULL, out = NULL, err = NULL, none = new_file(L"");
    if (f) f->to = NULL;
    if (fed && f) memcpy(f->text, input, f->len = input_len), ok = CreatePipe(&in, &f->to, NULL, 65536) && SetHandleInformation(in, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
    else ok = !fed && (in = new_file(r->in)) != INVALID_HANDLE_VALUE;
    ok = ok && none != INVALID_HANDLE_VALUE && (err = new_file(r->errs)) != INVALID_HANDLE_VALUE;
    for (int i = 0; ok && i < r->count; i++) {
        Member *m = &r->row[i];
        HANDLE next = NULL;
        PROCESS_INFORMATION p = {0};
        out = NULL;
        if (i + 1 < r->count) ok = CreatePipe(&next, &out, NULL, 65536) && SetHandleInformation(out, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
        else ok = ours ? make_pipe(&r->out, &out, 65536) : (out = *r->to == '&' && !wcscmp(r->to, r->errs) ? same_file(err) : new_file(r->to)) != INVALID_HANDLE_VALUE;
        HANDLE says = m->how & SILENT ? none : out;
        ok = ok && start_in_job(m->exe, m->line, m->dir, m->vars, in, says, m->how & QUIET ? none : m->how & MERGED ? says : err, &r->job[i], &p);
        if (ok) r->proc[i] = p.hProcess, CloseHandle(p.hThread);
        if (in && in != INVALID_HANDLE_VALUE) CloseHandle(in);
        if (out && out != INVALID_HANDLE_VALUE) CloseHandle(out);
        if ((in = next)) SetHandleInformation(in, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
    }
    if (in && in != INVALID_HANDLE_VALUE) CloseHandle(in);
    if (err && err != INVALID_HANDLE_VALUE) CloseHandle(err);
    if (none != INVALID_HANDLE_VALUE) CloseHandle(none);
    HANDLE t = ok && f ? CreateThread(NULL, 65536, feed, f, 0, NULL) : NULL;
    if (t) CloseHandle(t), f = NULL;
    // Without a thread to write it there is no input: it sees the end of that.
    if (f && f->to) CloseHandle(f->to);
    free(f);
    r->started = ok;
    return ok;
}

static HANDLE ends(Run *r) { return r->client ? far_event(r->client) : r->proc[r->count - 1]; }

// Up to `out_len` bytes of its output. 0 at the end, -1 if there are none within `ms`. When the program has
// ended, what it left behind can't hold this open. Without room in `out` it only waits for the program's end.
int64_t bloodsh_read(uint64_t run, uint64_t ms, uint8_t *out, size_t out_len) {
    Run *r = (Run *)(uintptr_t)run;
    if (!out_len) return WaitForSingleObject(ends(r), (DWORD)ms) == WAIT_OBJECT_0 ? 0 : -1;
    for (;;) {
        if (r->pos < r->len) {
            size_t n = r->len - r->pos < out_len ? r->len - r->pos : out_len;
            memcpy(out, r->buf + r->pos, n);
            r->pos += n;
            return (int64_t)n;
        }
        if (r->ended) return 0;
        if (!r->reading) {
            ResetEvent(r->at.hEvent);
            if (ReadFile(r->out, r->buf, sizeof r->buf, NULL, &r->at) || GetLastError() == ERROR_IO_PENDING) r->reading = 1;
            else { r->ended = 1; continue; }
        }
        HANDLE both[2] = {r->at.hEvent, ends(r)};
        DWORD w = WaitForMultipleObjects(2, both, FALSE, ms > 0x7FFFFFFF ? 0x7FFFFFFF : (DWORD)ms), got = 0;
        if (w == WAIT_TIMEOUT) return -1;
        // Gone: all it wrote itself was there before that, though an overlapped read may still be finishing.
        if (w != WAIT_OBJECT_0 && WaitForSingleObject(r->at.hEvent, 150) != WAIT_OBJECT_0) { r->ended = 1; continue; }
        int first = r->reading == 2;
        r->reading = 0;
        if (!GetOverlappedResult(r->out, &r->at, &got, FALSE)) r->ended = 1;
        if (first) continue;
        r->pos = 0, r->len = got;
    }
}

// Closes the pipe and waits for them to end; ~0 is for ever. The exit code of the last goes to `code`. Returns 1 if they
// had to be stopped after `ms`, and -1 if nobody knows how it ended. What they started here and left running ends too.
int32_t bloodsh_close(uint64_t run, uint64_t ms, uint64_t *code, size_t code_len) {
    Run *r = (Run *)(uintptr_t)run;
    DWORD c = 1, got;
    int late = 0;
    if (r->reading) { CancelIoEx(r->out, &r->at); GetOverlappedResult(r->out, &r->at, &got, TRUE); }
    if (r->out) CloseHandle(r->out), r->out = NULL;
    if (r->started > 0 && r->client) late = far_code(r->client, &c) ? 0 : -1;
    else if (r->started > 0) {
        ULONGLONG end = GetTickCount64() + ms;
        for (int i = r->count - 1; i >= 0 && !late; i--) {
            ULONGLONG t = GetTickCount64();
            late = WaitForSingleObject(r->proc[i], ms > 0x7FFFFFFF ? INFINITE : end > t ? (DWORD)(end - t) : 0) != WAIT_OBJECT_0;
        }
        if (!late || WaitForSingleObject(r->proc[r->count - 1], 0) == WAIT_OBJECT_0) GetExitCodeProcess(r->proc[r->count - 1], &c);
    }
    if (code_len) code[0] = c;
    // Room for more: how each of them ended.
    for (int i = 0; i < r->count && (size_t)i + 1 < code_len; i++) if (r->proc[i] && !late) GetExitCodeProcess(r->proc[i], &got), code[i + 1] = got;
    for (int i = 0; i < ROW; i++) if (r->job[i]) TerminateJobObject(r->job[i], 1);
    for (int i = 0; i < ROW; i++) if (r->proc[i]) WaitForSingleObject(r->proc[i], 2000);
    drop(r);
    return late;
}
