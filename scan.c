// Finds the files under a folder that hold a text, on every core. Text files stay in memory, and each
// search asks Windows about every file again: only one that has not changed since is used from there.
#include <emmintrin.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include "file.h"

#define HEAD 32768          // A zero byte in here makes a file binary, as it does for grep.
#define BIG (32 << 20)      // A larger text is for the other searches.
#define SIEVE (64 << 20)    // A larger binary file is read again each time.
#define KEEP (512ull << 20) // Bytes and files to remember. Past this it starts over, once a minute at most.
#define MANY 200000
#define SLOTS 65536
#define FRESH 20000000 // 2 s: a file this new may change again without a new time.

typedef BOOL(WINAPI *ByName)(PCWSTR, int, void *, ULONG);
typedef struct { LARGE_INTEGER id, made, read, wrote, changed, disk, size; ULONG attrs, tag, links, type, traits, none; LARGE_INTEGER volume; BYTE id128[16]; } Basic;

static INIT_ONCE once = INIT_ONCE_STATIC_INIT;
static ByName by_name;
static BOOL CALLBACK find_it(PINIT_ONCE o, void *a, void **b) {
    (void)o, (void)a, (void)b;
    by_name = (ByName)(void *)GetProcAddress(GetModuleHandleW(L"kernelbase.dll"), "GetFileInformationByName");
    return TRUE;
}

// Everything about a file without opening it. Older Windows can't, and then nothing is remembered.
int file_stat(const wchar_t *path, Stat *s) {
    Basic b;
    InitOnceExecuteOnce(&once, find_it, NULL, NULL);
    if (!by_name || !by_name(path, 3, &b, sizeof b)) return 0;
    *s = (Stat){b.id.QuadPart, b.volume.QuadPart, b.wrote.QuadPart, b.changed.QuadPart, b.size.QuadPart, b.disk.QuadPart, b.attrs, b.links};
    return 1;
}

typedef struct Known { struct Known *next; Stat s; char kind, head[2]; char *text; int bits; } Known;
// kind: 'h' only the head, 't' its text, 'b' binary. A binary file that was read to its end has a sieve
// for `text`: a bit for every four bytes in a row, by which most searches can pass it over.
static Known *slots[SLOTS];
static uint64_t bytes, count;
static SRWLOCK lock = SRWLOCK_INIT;

static Known **slot(const Stat *s) { return &slots[((uint64_t)s->id * 0x9E3779B97F4A7C15ull ^ (uint64_t)s->volume) >> 48]; }
static Known *known(const Stat *s) {
    for (Known *k = *slot(s); k; k = k->next)
        if (k->s.id == s->id && k->s.volume == s->volume) return k->s.wrote == s->wrote && k->s.changed == s->changed && k->s.size == s->size ? k : NULL;
    return NULL;
}
static size_t weight(const Known *k) { return !k->text ? 0 : k->bits ? (size_t)1 << (k->bits - 3) : (size_t)k->s.size; }
static int settled(const Stat *s) {
    FILETIME f;
    GetSystemTimePreciseAsFileTime(&f);
    int64_t now = ((int64_t)f.dwHighDateTime << 32) | f.dwLowDateTime;
    return now - s->wrote > FRESH && now - s->changed > FRESH;
}
// With the lock held for writing.
static void keep(Known *k) {
    static ULONGLONG emptied;
    if (bytes > KEEP || count > MANY) {
        if (emptied && GetTickCount64() - emptied < 60000) { free(k->text), free(k); return; }
        emptied = GetTickCount64();
        for (int i = 0; i < SLOTS; i++) {
            for (Known *x = slots[i], *n; x; x = n) { n = x->next; free(x->text); free(x); }
            slots[i] = NULL;
        }
        bytes = count = 0;
    }
    for (Known **p = slot(&k->s); *p; p = &(*p)->next)
        if ((*p)->s.id == k->s.id && (*p)->s.volume == k->s.volume) {
            Known *old = *p;
            *p = old->next;
            bytes -= weight(old);
            count--;
            free(old->text);
            free(old);
            break;
        }
    k->next = *slot(&k->s);
    *slot(&k->s) = k;
    bytes += weight(k);
    count++;
}

int file_head(const Stat *s, char head[2]) {
    AcquireSRWLockShared(&lock);
    Known *k = known(s);
    if (k) memcpy(head, k->head, 2);
    ReleaseSRWLockShared(&lock);
    return k != NULL;
}
void file_keep_head(const Stat *s, const char head[2]) {
    Known *k = settled(s) ? calloc(1, sizeof *k) : NULL;
    if (!k) return;
    k->s = *s, k->kind = 'h', k->head[0] = head[0], k->head[1] = head[1];
    AcquireSRWLockExclusive(&lock);
    keep(k);
    ReleaseSRWLockExclusive(&lock);
}

typedef struct { const char *at; size_t len; } Text;
typedef struct {
    Text want[16], rule[16];
    int wants, rules, fold, binary, odd;
    volatile LONG stop, failed, left, files;
    ULONGLONG until;
    HANDLE done;
    SRWLOCK out_lock;
    char *out;
    size_t used, room;
    Known *fresh;
} Scan;
typedef struct { Scan *s; char *shown; wchar_t *path; } Folder;
typedef struct { Scan *s; char *shown; wchar_t *path; int n; wchar_t *names[64]; } Bunch;

static unsigned char low(unsigned char c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }
static uint32_t four(const char *p, int bits) { return ((low(p[0]) | (uint32_t)low(p[1]) << 8 | (uint32_t)low(p[2]) << 16 | (uint32_t)low(p[3]) << 24) * 0x9E3779B1u) >> (32 - bits); }
static int may_hold(const Known *k, Text t) {
    for (size_t i = 0; i + 4 <= t.len; i++) { uint32_t b = four(t.at + i, k->bits); if (!(k->text[b >> 3] >> (b & 7) & 1)) return 0; }
    return 1;
}

static int letter(unsigned char c) { return low(c) >= 'a' && low(c) <= 'z'; }

static int holds(const char *h, size_t n, Text t, int fold) {
    if (n < t.len) return 0;
    char ma = fold && letter(t.at[0]) ? 32 : 0, mb = fold && letter(t.at[t.len - 1]) ? 32 : 0;
    __m128i a = _mm_set1_epi8(t.at[0] | ma), b = _mm_set1_epi8(t.at[t.len - 1] | mb), xa = _mm_set1_epi8(ma), xb = _mm_set1_epi8(mb);
    size_t i = 0, end = n - t.len + 1;
    for (; i < end; i += 16) {
        unsigned m;
        if (i + 16 + t.len - 1 <= n) {
            __m128i x = _mm_or_si128(_mm_loadu_si128((const __m128i *)(h + i)), xa), y = _mm_or_si128(_mm_loadu_si128((const __m128i *)(h + i + t.len - 1)), xb);
            m = (unsigned)_mm_movemask_epi8(_mm_and_si128(_mm_cmpeq_epi8(x, a), _mm_cmpeq_epi8(y, b)));
        } else m = end - i >= 16 ? 0xFFFF : (1u << (end - i)) - 1;
        for (; m; m &= m - 1) {
            const char *p = h + i + __builtin_ctz(m);
            size_t k = 0;
            while (k < t.len && (p[k] == t.at[k] || (fold && low(p[k]) == low(t.at[k])))) k++;
            if (k == t.len) return 1;
        }
    }
    return 0;
}
static int wanted(Scan *s, const char *h, size_t n) {
    for (int i = 0; i < s->wants; i++) if (holds(h, n, s->want[i], s->fold)) return 1;
    // Two letters outside ASCII fold to k and s. What reads the file next knows about them.
    return s->odd && (holds(h, n, (Text){"\xE2\x84\xAA", 3}, 0) || holds(h, n, (Text){"\xC5\xBF", 2}, 0));
}

static int fits(Text p, const char *t, size_t n) {
    size_t i = 0, j = 0, star = (size_t)-1, mark = 0;
    while (j < n) {
        if (i < p.len && p.at[i] == '*') { star = i++; mark = j; }
        else if (i < p.len && (p.at[i] == t[j] || p.at[i] == '?')) {
            int any = p.at[i++] == '?';
            for (j++; any && j < n && (t[j] & 0xC0) == 0x80; j++) {}
        } else if (star != (size_t)-1) { i = star + 1; j = ++mark; }
        else return 0;
    }
    while (i < p.len && p.at[i] == '*') i++;
    return i == p.len;
}
// Rules are `x`, `!x` and `!x/`, as in grep's --include, --exclude and --exclude-dir.
static int left_out(Scan *s, const wchar_t *name, int folder) {
    char t[1024];
    int n = s->rules ? WideCharToMultiByte(CP_UTF8, 0, name, -1, t, sizeof t, NULL, NULL) - 1 : 0, asked = 0, any = 0;
    for (int i = 0; i < s->rules; i++) {
        Text r = s->rule[i];
        int not = r.at[0] == '!', dirs = r.at[r.len - 1] == '/';
        if (not) r.at++, r.len--;
        if (dirs) r.len--;
        if (not) { if (dirs == folder && fits(r, t, (size_t)n)) return 1; }
        else if (!folder) { asked = 1; any |= fits(r, t, (size_t)n); }
    }
    return asked && !any;
}

static void fail(Scan *s) { s->failed = s->stop = 1; }
static void finish(Scan *s) { if (!InterlockedDecrement(&s->left)) SetEvent(s->done); }
static void start(Scan *s, PTP_SIMPLE_CALLBACK f, void *a) {
    InterlockedIncrement(&s->left);
    if (!TrySubmitThreadpoolCallback(f, a, NULL)) { fail(s); f(NULL, a); }
}
static wchar_t *join(const wchar_t *dir, const wchar_t *name) {
    size_t a = wcslen(dir), b = wcslen(name);
    wchar_t *p = malloc((a + b + 2) * sizeof *p);
    if (p) { memcpy(p, dir, a * 2); p[a] = '\\'; memcpy(p + a + 1, name, b * 2 + 2); }
    return p;
}

static void found(Scan *s, const char *shown, const wchar_t *name) {
    char t[1024];
    int n = WideCharToMultiByte(CP_UTF8, 0, name, -1, t, sizeof t, NULL, NULL) - 1;
    size_t a = strlen(shown);
    if (n <= 0) { fail(s); return; }
    AcquireSRWLockExclusive(&s->out_lock);
    if (s->used + a + (size_t)n + 1 > s->room) fail(s);
    else {
        memcpy(s->out + s->used, shown, a);
        memcpy(s->out + s->used + a, t, (size_t)n);
        s->used += a + (size_t)n + 1;
        s->out[s->used - 1] = '\n';
    }
    ReleaseSRWLockExclusive(&s->out_lock);
}

static int read_some(HANDLE h, char *to, size_t n, size_t *got) {
    *got = 0;
    while (*got < n) {
        DWORD k = 0;
        if (!ReadFile(h, to + *got, (DWORD)(n - *got), &k, NULL)) return 0;
        if (!k) break;
        *got += k;
    }
    return 1;
}

// Whether the file holds one of the texts; in a search of binary files, only if it is one.
static int look(Scan *s, const wchar_t *path, char *buf, size_t room) {
    Stat st;
    int asked = file_stat(path, &st);
    if (asked) {
        if (!st.size) return 0;
        Known *k = known(&st);
        if (k && k->kind == 't') return s->binary ? 0 : wanted(s, k->text, (size_t)st.size);
        if (k && k->kind == 'b') {
            int maybe = !k->text;
            for (int i = 0; s->binary && !maybe && i < s->wants; i++) maybe = may_hold(k, s->want[i]);
            if (!s->binary || !maybe) return 0;
            // Not ruled out: read it, with nothing new to learn.
            if (k->text) asked = 0;
        }
    }
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (h == INVALID_HANDLE_VALUE) { fail(s); return 0; }
    size_t n = 0;
    int hit = 0, ok = read_some(h, buf, HEAD, &n);
    char first[2] = {n > 0 ? buf[0] : 0, n > 1 ? buf[1] : 0};
    char *text = NULL;
    int bits = 0;
    int binary = ok && memchr(buf, 0, n) != NULL;
    if (ok && binary && s->binary) {
        size_t have = n, most = 0, total = n;
        if (asked && st.size >= 4 && st.size <= SIEVE) {
            for (bits = 10; ((int64_t)1 << bits) < 2 * st.size; bits++) {}
            text = calloc((size_t)1 << (bits - 3), 1);
        }
        for (int i = 0; i < s->wants; i++) if (s->want[i].len > most) most = s->want[i].len;
        for (;;) {
            if ((hit = wanted(s, buf, have)) || s->stop) break;
            for (size_t i = 0; text && i + 4 <= have; i++) { uint32_t b = four(buf + i, bits); text[b >> 3] |= (char)(1 << (b & 7)); }
            size_t tail = have < most + 3 ? have : most + 3;
            memmove(buf, buf + have - tail, tail);
            if (!(ok = read_some(h, buf + tail, room - tail, &n)) || !n) break;
            have = tail + n, total += n;
        }
        if (!ok || hit || s->stop || !text || (int64_t)total != st.size) asked = 0;
    } else if (ok && !binary && !s->binary) {
        LARGE_INTEGER size;
        if (!GetFileSizeEx(h, &size) || size.QuadPart > BIG) ok = 0;
        // It may have become shorter since.
        else if (size.QuadPart < (int64_t)n) ok = 0;
        else if (n < HEAD) hit = wanted(s, buf, n);
        else if (!(text = malloc((size_t)size.QuadPart + 1))) ok = 0;
        else {
            size_t more = 0;
            memcpy(text, buf, n);
            ok = read_some(h, text + n, (size_t)size.QuadPart - n, &more);
            n += more;
            hit = ok && wanted(s, text, n);
            // Past its first part a zero byte has rules of its own.
            if (ok && memchr(text, 0, n)) { if (hit) ok = 0; asked = 0; }
        }
    }
    CloseHandle(h);
    if (!ok) fail(s);
    if (ok && asked && (binary || (int64_t)n == st.size) && settled(&st)) {
        Known *k = calloc(1, sizeof *k);
        if (k && !binary && !text && (text = malloc(n))) memcpy(text, buf, n);
        if (k && (binary || text)) {
            k->s = st, k->kind = binary ? 'b' : 't', k->bits = bits;
            memcpy(k->head, first, 2);
            k->text = text, text = NULL;
            AcquireSRWLockExclusive(&s->out_lock);
            k->next = s->fresh;
            s->fresh = k;
            ReleaseSRWLockExclusive(&s->out_lock);
        } else free(k);
    }
    free(text);
    return ok && hit;
}

// Whether a file marked as the system's is one of Git's links, or can't be read.
static int git_link(const wchar_t *dir, const wchar_t *name) {
    char head[10];
    size_t n = 0;
    wchar_t *p = join(dir, name);
    HANDLE h = p ? CreateFileW(p, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL) : INVALID_HANDLE_VALUE;
    free(p);
    if (h == INVALID_HANDLE_VALUE) return 1;
    int ok = read_some(h, head, sizeof head, &n);
    CloseHandle(h);
    return !ok || (n == sizeof head && !memcmp(head, "!<symlink>", sizeof head));
}

static void CALLBACK read_files(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    Bunch *b = a;
    Scan *s = b->s;
    size_t room = s->binary ? 512 << 10 : HEAD;
    char *buf = malloc(room);
    if (!buf || GetTickCount64() > s->until) fail(s);
    for (int k = 0; k < b->n; k++) {
        wchar_t *p = s->stop ? NULL : join(b->path, b->names[k]);
        if (p && look(s, p, buf, room)) { found(s, b->shown, b->names[k]); if (s->binary) s->stop = 1; }
        free(p);
        free(b->names[k]);
    }
    free(buf), free(b->shown), free(b->path), free(b);
    finish(s);
}

static void CALLBACK walk(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    Folder *f = a;
    Scan *s = f->s;
    Bunch *b = NULL;
    // One read takes most folders whole. Only names come from it: sizes and times in here can be behind.
    static __declspec(thread) __declspec(align(8)) char list[65536];
    HANDLE h = s->stop ? INVALID_HANDLE_VALUE : CreateFileW(f->path, FILE_LIST_DIRECTORY, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (h == INVALID_HANDLE_VALUE) fail(s);
    while (!s->stop) {
        if (!GetFileInformationByHandleEx(h, FileFullDirectoryInfo, list, sizeof list)) { if (GetLastError() != ERROR_NO_MORE_FILES) fail(s); break; }
        for (FILE_FULL_DIR_INFO *d = (void *)list, *next; d && !s->stop; d = next) {
            wchar_t n[300];
            size_t chars = d->FileNameLength / sizeof(wchar_t);
            next = d->NextEntryOffset ? (void *)((char *)d + d->NextEntryOffset) : NULL;
            if (chars >= 300) { fail(s); break; }
            memcpy(n, d->FileName, chars * sizeof(wchar_t)), n[chars] = 0;
            int folder = (d->FileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
            if (n[0] == '.' && (!n[1] || (n[1] == '.' && !n[2]))) continue;
            if (d->FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) {
                // grep passes over links inside a folder.
                // This is where the list keeps the kind of link.
                if (d->EaSize == IO_REPARSE_TAG_SYMLINK || d->EaSize == IO_REPARSE_TAG_MOUNT_POINT) continue;
                fail(s);
            }
            // Git has links of its own, marked like this. So is desktop.ini, which is a plain file.
            if (!folder && (d->FileAttributes & FILE_ATTRIBUTE_SYSTEM) && git_link(f->path, n)) fail(s);
            if (left_out(s, n, folder)) continue;
            if (folder) {
                Folder *g = malloc(sizeof *g);
                char t[1024];
                int len = WideCharToMultiByte(CP_UTF8, 0, n, -1, t, sizeof t, NULL, NULL);
                size_t had = strlen(f->shown);
                if (!g || len <= 0) { fail(s); free(g); break; }
                *g = (Folder){s, malloc(had + (size_t)len + 1), join(f->path, n)};
                if (!g->shown || !g->path) { fail(s); free(g->shown), free(g->path), free(g); break; }
                memcpy(g->shown, f->shown, had), memcpy(g->shown + had, t, (size_t)len - 1), memcpy(g->shown + had + len - 1, "/", 2);
                start(s, walk, g);
                continue;
            }
            if (InterlockedIncrement(&s->files) > MANY) fail(s);
            if (!b) {
                if (!(b = calloc(1, sizeof *b))) { fail(s); break; }
                b->s = s, b->shown = _strdup(f->shown), b->path = _wcsdup(f->path);
                if (!b->shown || !b->path) { fail(s); break; }
            }
            if ((b->names[b->n] = _wcsdup(n))) b->n++;
            else fail(s);
            if (b->n == 64) { start(s, read_files, b); b = NULL; }
        }
    }
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    // The last few here: this thread is awake already.
    if (b) { InterlockedIncrement(&s->left); read_files(NULL, b); }
    free(f->shown), free(f->path), free(f);
    finish(s);
}

static int split(const uint8_t *t, size_t n, Text *to) {
    int k = 0;
    for (size_t i = 0, from = 0; i <= n; i++)
        if (i == n || t[i] == '\n') {
            if (i > from) { if (k == 16) return -1; to[k++] = (Text){(const char *)t + from, i - from}; }
            from = i + 1;
        }
    return k;
}

// Writes the files under `dir` that hold one of `want`, a line each with `shown` in front, and returns
// how many bytes that is; -1 if this can't tell. `how`: 1 ignores case, 2 looks at binary files only
// and stops at the first.
int64_t bloodsh_scan(const uint8_t *dir, size_t dir_len, const uint8_t *shown, size_t shown_len, const uint8_t *rules, size_t rules_len,
                     const uint8_t *want, size_t want_len, uint64_t how, uint8_t *out, size_t out_len) {
    Scan s = {.fold = how & 1, .binary = (how & 2) != 0, .until = GetTickCount64() + 3000, .out = (char *)out, .room = out_len, .out_lock = SRWLOCK_INIT};
    s.wants = split(want, want_len, s.want), s.rules = split(rules, rules_len, s.rule);
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)dir, (int)dir_len, NULL, 0);
    if (s.wants <= 0 || s.rules < 0 || n <= 0) return -1;
    for (int i = 0; s.fold && i < s.wants; i++) for (size_t k = 0; k < s.want[i].len; k++) if (low(s.want[i].at[k]) == 'k' || low(s.want[i].at[k]) == 's') s.odd = !s.binary;
    Folder *f = malloc(sizeof *f);
    if (!f) return -1;
    *f = (Folder){&s, malloc(shown_len + 1), malloc(((size_t)n + 1) * sizeof(wchar_t))};
    s.done = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!f->shown || !f->path || !s.done) { free(f->shown), free(f->path), free(f); if (s.done) CloseHandle(s.done); return -1; }
    memcpy(f->shown, shown, shown_len), f->shown[shown_len] = 0;
    MultiByteToWideChar(CP_UTF8, 0, (const char *)dir, (int)dir_len, f->path, n), f->path[n] = 0;
    AcquireSRWLockShared(&lock);
    s.left = 1;
    walk(NULL, f);
    WaitForSingleObject(s.done, INFINITE);
    ReleaseSRWLockShared(&lock);
    CloseHandle(s.done);
    if (s.fresh) {
        AcquireSRWLockExclusive(&lock);
        for (Known *k = s.fresh, *next; k; k = next) { next = k->next; keep(k); }
        ReleaseSRWLockExclusive(&lock);
    }
    return s.failed ? -1 : (int64_t)s.used;
}
