// A program whose output is read while it runs, for `python x.py | head -2`: once `head` has enough the pipe is
// closed, and the program finds out when it next writes, as it does in Bash.
#include <stdlib.h>
#include <string.h>
#include "file.h"

typedef struct { HANDLE proc, job, out; OVERLAPPED at; int reading, ended; size_t len, pos; char buf[65536]; } Run;
typedef struct { HANDLE to; size_t len; char text[]; } Feed;

static DWORD WINAPI feed(void *a) {
    Feed *f = a;
    DWORD n = 0;
    // It may not want all of it.
    for (size_t i = 0; i < f->len && WriteFile(f->to, f->text + i, (DWORD)(f->len - i > 65536 ? 65536 : f->len - i), &n, NULL); i += n) {}
    CloseHandle(f->to);
    free(f);
    return 0;
}

static HANDLE new_file(const uint8_t *path, size_t n) {
    SECURITY_ATTRIBUTES yes = {sizeof yes, NULL, TRUE};
    wchar_t *w = wide(path, n);
    HANDLE h = w ? CreateFileW(n ? w : L"NUL", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, &yes, n ? CREATE_ALWAYS : OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL) : INVALID_HANDLE_VALUE;
    free(w);
    return h;
}

// Starts it. `input` is what it reads, if `how` has 1. What it says on stderr goes to the file `errs`, nowhere
// when that is empty, or with its output if `how` has 2. Returns 0 if it did not start.
uint64_t bloodsh_open(const uint8_t *exe, size_t exe_len, const uint8_t *line, size_t line_len, const uint8_t *dir, size_t dir_len, const uint16_t *vars, size_t vars_len,
                      const uint8_t *input, size_t input_len, const uint8_t *errs, size_t errs_len, uint64_t how) {
    Run *r = calloc(1, sizeof *r);
    Feed *f = how & 1 ? malloc(sizeof *f + input_len) : NULL;
    wchar_t *e = wide(exe, exe_len), *l = wide(line, line_len), *d = wide(dir, dir_len);
    HANDLE in = INVALID_HANDLE_VALUE, out = NULL, err = INVALID_HANDLE_VALUE;
    PROCESS_INFORMATION p = {0};
    int ok = r && e && l && d && (!(how & 1) || f) && vars_len && make_pipe(&r->out, &out, 65536) && (r->at.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL));
    if (f) f->to = NULL;
    if (ok && f) {
        memcpy(f->text, input, f->len = input_len);
        ok = CreatePipe(&in, &f->to, NULL, 65536) && SetHandleInformation(in, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
    } else if (ok) ok = (in = new_file(NULL, 0)) != INVALID_HANDLE_VALUE;
    if (ok && !(how & 2)) ok = (err = new_file(errs, errs_len)) != INVALID_HANDLE_VALUE;
    if (ok) ok = start_in_job(e, l, d, (const wchar_t *)vars, in, out, how & 2 ? out : err, &r->job, &p);
    if (in != INVALID_HANDLE_VALUE) CloseHandle(in);
    if (out) CloseHandle(out);
    if (err != INVALID_HANDLE_VALUE) CloseHandle(err);
    if (ok) {
        r->proc = p.hProcess;
        CloseHandle(p.hThread);
        HANDLE t = f ? CreateThread(NULL, 65536, feed, f, 0, NULL) : NULL;
        if (t) CloseHandle(t), f = NULL;
    } else if (r) {
        if (r->out) CloseHandle(r->out);
        if (r->at.hEvent) CloseHandle(r->at.hEvent);
        free(r), r = NULL;
    }
    // Without a thread to write it there is no input: it sees the end of that.
    if (f && f->to) CloseHandle(f->to);
    free(f), free(e), free(l), free(d);
    return (uint64_t)(uintptr_t)r;
}

// Up to `out_len` bytes of its output. 0 at the end, -1 if there are none within `ms`. When the program has
// ended, what it left behind can't hold this open. Without room in `out` it only waits for the program's end.
int64_t bloodsh_read(uint64_t run, uint64_t ms, uint8_t *out, size_t out_len) {
    Run *r = (Run *)(uintptr_t)run;
    if (!out_len) return WaitForSingleObject(r->proc, (DWORD)ms) == WAIT_OBJECT_0 ? 0 : -1;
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
        HANDLE both[2] = {r->at.hEvent, r->proc};
        DWORD w = WaitForMultipleObjects(2, both, FALSE, ms > 0x7FFFFFFF ? 0x7FFFFFFF : (DWORD)ms), got = 0;
        if (w == WAIT_TIMEOUT) return -1;
        // Gone: all it wrote itself was there before that.
        if (w != WAIT_OBJECT_0 && WaitForSingleObject(r->at.hEvent, 0) != WAIT_OBJECT_0) { r->ended = 1; continue; }
        r->reading = 0;
        if (!GetOverlappedResult(r->out, &r->at, &got, FALSE)) r->ended = 1;
        r->pos = 0, r->len = got;
    }
}

// Closes the pipe and waits for the program to end. Its exit code goes to `code`; returns 1 if it had to be
// stopped after `ms`. What it started and left running ends too.
int32_t bloodsh_close(uint64_t run, uint64_t ms, uint64_t *code, size_t code_len) {
    Run *r = (Run *)(uintptr_t)run;
    DWORD c = 1, got;
    if (r->reading) { CancelIoEx(r->out, &r->at); GetOverlappedResult(r->out, &r->at, &got, TRUE); }
    CloseHandle(r->out);
    int late = WaitForSingleObject(r->proc, ms > 0x7FFFFFFF ? 0x7FFFFFFF : (DWORD)ms) != WAIT_OBJECT_0;
    if (!late) GetExitCodeProcess(r->proc, &c);
    if (code_len) code[0] = c;
    TerminateJobObject(r->job, 1);
    WaitForSingleObject(r->proc, 2000);
    CloseHandle(r->proc), CloseHandle(r->job), CloseHandle(r->at.hEvent);
    free(r);
    return late;
}
