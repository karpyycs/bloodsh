// Finds the files or the lines under a folder that hold a text, on every core. Text files stay in memory, and
// each search asks Windows about every file again: only one that has not changed since is used from there.
// Watching the folder instead would miss writes: Windows tells of those only once the file is closed.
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
#define SMALL 4096 // A shorter text is searched as fast as a sieve is asked.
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

static Stat stat_of(const Basic *b) { return (Stat){b->id.QuadPart, b->volume.QuadPart, b->wrote.QuadPart, b->changed.QuadPart, b->size.QuadPart, b->disk.QuadPart, b->attrs, b->links}; }

// Everything about a file without opening it. Older Windows can't, and then nothing is remembered.
int file_stat(const wchar_t *path, Stat *s) {
    Basic b;
    InitOnceExecuteOnce(&once, find_it, NULL, NULL);
    if (!by_name || !by_name(path, 3, &b, sizeof b)) return 0;
    *s = stat_of(&b);
    return 1;
}

typedef struct Known { struct Known *next; Stat s; char kind, zero, head[2]; char *text; int bits; volatile LONG turn; volatile LONG64 lacks[4]; } Known;
// kind: 'h' only the head, 't' its text, 'b' binary. A binary file that was read to its end has a sieve
// for `text`: a bit for every three bytes in a row, by which most searches can pass it over. A longer text
// has a sieve of its own right behind it. `lacks` are the last searches that found nothing in a binary file. `zero` marks one with a zero byte past its first part.
static Known *slots[SLOTS];
static uint64_t bytes, count;
static SRWLOCK lock = SRWLOCK_INIT;

static Known **slot(const Stat *s) { return &slots[((uint64_t)s->id * 0x9E3779B97F4A7C15ull ^ (uint64_t)s->volume) >> 48]; }
static Known *known(const Stat *s) {
    for (Known *k = *slot(s); k; k = k->next)
        if (k->s.id == s->id && k->s.volume == s->volume) return k->s.wrote == s->wrote && k->s.changed == s->changed && k->s.size == s->size ? k : NULL;
    return NULL;
}
static size_t weight(const Known *k) { return !k->text ? 0 : (k->bits ? (size_t)1 << (k->bits - 3) : 0) + (k->kind == 't' ? (size_t)k->s.size : 0); }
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
// A folder, freed by whoever is done with it last. `shown` is its name for the output.
typedef struct { volatile LONG users; size_t len, path_len; char *shown; wchar_t path[]; } Dir;
// The lines of one file, after its name.
typedef struct Hit { struct Hit *next; size_t name, len, room; char *text; } Hit;
// A binary file that may hold the text. It only matters if no other does.
typedef struct Maybe { struct Maybe *next; Dir *dir; wchar_t name[]; } Maybe;
typedef struct {
    Text want[16], rule[16];
    int wants, rules, fold, binary, odd, lines, number, bare, list, start, plain, collect;
    uint64_t most;
    LONG64 id; // of what is searched for
    volatile LONG stop, failed, strange, left, files;
    ULONGLONG until;
    HANDLE done;
    SRWLOCK out_lock;
    Hit *hits;
    size_t used, room, count;
    Maybe *maybe;
    Known *fresh;
} Scan;
typedef struct { Scan *s; Dir *dir; wchar_t *name; } File;
typedef struct { Scan *s; Dir *dir; } Folder;
// Some of a folder's files, as Windows listed them.
typedef struct { Scan *s; Dir *dir; __declspec(align(8)) char list[]; } Bunch;

static unsigned char low(unsigned char c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }
static uint32_t three(const char *p, int bits) { return ((low(p[0]) | (uint32_t)low(p[1]) << 8 | (uint32_t)low(p[2]) << 16) * 0x9E3779B1u) >> (32 - bits); }
static void sift(char *sieve, int bits, const char *p, size_t n) { for (size_t i = 0; i + 3 <= n; i++) { uint32_t b = three(p + i, bits); sieve[b >> 3] |= (char)(1 << (b & 7)); } }
static int may_hold(const char *sieve, int bits, Text t) {
    for (size_t i = 0; i + 3 <= t.len; i++) { uint32_t b = three(t.at + i, bits); if (!(sieve[b >> 3] >> (b & 7) & 1)) return 0; }
    return 1;
}

static int letter(unsigned char c) { return low(c) >= 'a' && low(c) <= 'z'; }

#define NOWHERE ((size_t)-1)
static size_t find(const char *h, size_t n, Text t, int fold) {
    if (n < t.len) return NOWHERE;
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
            if (k == t.len) return (size_t)(p - h);
        }
    }
    return NOWHERE;
}
static int holds(const char *h, size_t n, Text t, int fold) { return find(h, n, t, fold) != NOWHERE; }
// Two letters outside ASCII fold to k and s.
static int folds_oddly(const char *h, size_t n) { return holds(h, n, (Text){"\xE2\x84\xAA", 3}, 0) || holds(h, n, (Text){"\xC5\xBF", 2}, 0); }
static int wanted(Scan *s, const char *h, size_t n) {
    for (int i = 0; i < s->wants; i++) if (holds(h, n, s->want[i], s->fold)) return 1;
    // What reads the file next knows about these.
    return s->odd && folds_oddly(h, n);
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
static void leave(Dir *d) { if (d && !InterlockedDecrement(&d->users)) free(d); }
static Dir *share(Dir *d) { InterlockedIncrement(&d->users); return d; }
static Dir *new_dir(const wchar_t *path, size_t path_len, const wchar_t *name, const char *shown, size_t len, const char *more, size_t more_len) {
    size_t n = name ? wcslen(name) : 0, all = path_len + n + 2;
    Dir *d = malloc(sizeof *d + all * sizeof(wchar_t) + len + more_len + 1);
    if (!d) return NULL;
    d->users = 1, d->len = len + more_len, d->path_len = path_len, d->shown = (char *)(d->path + all);
    memcpy(d->path, path, path_len * sizeof(wchar_t));
    if (name) d->path[path_len] = '\\', memcpy(d->path + path_len + 1, name, n * sizeof(wchar_t)), d->path_len += n + 1;
    d->path[d->path_len] = 0;
    memcpy(d->shown, shown, len), memcpy(d->shown + len, more, more_len), d->shown[d->len] = 0;
    return d;
}
static HANDLE open_file(const wchar_t *path) { return CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL); }

static int more_room(Hit *h, size_t n) {
    if (h->len + n <= h->room) return 1;
    size_t room = (h->len + n) * 2 + 256;
    char *p = realloc(h->text, room);
    if (p) h->text = p, h->room = room;
    return p != NULL;
}
static int put(Hit *h, const void *t, size_t n) {
    if (!more_room(h, n)) return 0;
    memcpy(h->text + h->len, t, n);
    h->len += n;
    return 1;
}

static int valid(const char *text, size_t n) {
    const unsigned char *t = (const unsigned char *)text;
    for (size_t i = 0; i < n;) {
        if (i + 16 <= n && !_mm_movemask_epi8(_mm_loadu_si128((const __m128i *)(t + i)))) { i += 16; continue; }
        unsigned char c = t[i];
        if (c < 0x80) { i++; continue; }
        size_t k = c >= 0xC2 && c <= 0xDF ? 1 : (c & 0xF0) == 0xE0 ? 2 : c >= 0xF0 && c <= 0xF4 ? 3 : 0;
        if (!k || i + k >= n) return 0;
        for (size_t j = 1; j <= k; j++) if ((t[i + j] & 0xC0) != 0x80) return 0;
        if ((c == 0xE0 && t[i + 1] < 0xA0) || (c == 0xED && t[i + 1] > 0x9F) || (c == 0xF0 && t[i + 1] < 0x90) || (c == 0xF4 && t[i + 1] > 0x8F)) return 0;
        i += k + 1;
    }
    return 1;
}

static uint64_t ends(const char *t, size_t n) {
    uint64_t k = 0;
    size_t i = 0;
    for (; i + 16 <= n; i += 16) k += (uint64_t)__builtin_popcount((unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(_mm_loadu_si128((const __m128i *)(t + i)), _mm_set1_epi8('\n'))));
    for (; i < n; i++) k += t[i] == '\n';
    return k;
}

// Adds the lines of one file that match, or its name. False when there are none.
static int print(Scan *s, Hit *h, const char *t, size_t n) {
    size_t next[16], from = 0, counted = 0;
    uint64_t line = 1, got = 0;
    int returns = -1;
    for (int i = 0; i < s->wants; i++) {
        next[i] = find(t, n, s->want[i], s->fold);
        // Only at the start of a line.
        while (s->start && next[i] != NOWHERE && next[i] && t[next[i] - 1] != '\n') { size_t at = next[i] + 1, k = find(t + at, n - at, s->want[i], s->fold); next[i] = k == NOWHERE ? k : at + k; }
    }
    if (s->odd && folds_oddly(t, n)) { s->strange = 1; return 0; }
    for (;;) {
        size_t p = NOWHERE;
        for (int i = 0; i < s->wants; i++) {
            while (next[i] != NOWHERE && (next[i] < from || (s->start && next[i] && t[next[i] - 1] != '\n'))) {
                size_t at = next[i] < from ? from : next[i] + 1, k = find(t + at, n - at, s->want[i], s->fold);
                next[i] = k == NOWHERE ? k : at + k;
            }
            if (next[i] < p) p = next[i];
        }
        if (p == NOWHERE) break;
        if (s->list && s->plain) return 1;
        if (returns < 0) {
            // Broken text and returns in the middle of lines have rules of their own.
            const char *r = memchr(t, '\r', n);
            int alone = 0;
            returns = 0;
            for (; r; r = memchr(r + 1, '\r', n - (size_t)(r + 1 - t))) { if (r + 1 < t + n && r[1] == '\n') returns = 1; else alone = 1; }
            if ((returns && alone) || !valid(t, n)) { s->strange = 1; return 0; }
        }
        if (s->list) return 1;
        size_t lo = p, name = h->name;
        while (lo > from && t[lo - 1] != '\n') lo--;
        const char *e = memchr(t + p, '\n', n - p);
        size_t hi = e ? (size_t)(e - t) : n, to = returns && hi > lo && t[hi - 1] == '\r' ? hi - 1 : hi;
        int ok = 1;
        if (got && !s->bare) { if ((ok = more_room(h, name))) memcpy(h->text + h->len, h->text, name), h->len += name; }
        if (!s->bare) ok = ok && put(h, ":", 1);
        if (s->number) {
            char d[24];
            int k = 24;
            line += ends(t + counted, lo - counted), counted = lo;
            d[--k] = ':';
            for (uint64_t x = line; x; x /= 10) d[--k] = (char)('0' + x % 10);
            ok = ok && put(h, d + k, (size_t)(24 - k));
        }
        if (!ok || !put(h, t + lo, to - lo) || !put(h, "\n", 1)) { fail(s); return 0; }
        if (h->len > s->room) { s->strange = s->stop = 1; return 0; }
        if (++got == s->most) break;
        if ((from = hi + 1) >= n) break;
    }
    return got > 0;
}

// The file's name, and its lines when those are wanted.
static void found(Scan *s, Dir *d, const wchar_t *name, const char *text, size_t n) {
    char t[1024];
    int len = WideCharToMultiByte(CP_UTF8, 0, name, -1, t, sizeof t, NULL, NULL) - 1;
    Hit *h = calloc(1, sizeof *h);
    if (!h || len <= 0 || !put(h, d->shown, d->len) || !put(h, t, (size_t)len)) { fail(s); if (h) free(h->text); free(h); return; }
    h->name = h->len;
    int hit = !s->lines || print(s, h, text, n);
    if (hit && (!s->lines || s->list)) hit = put(h, "\n", 1);
    if (!hit) { free(h->text), free(h); return; }
    AcquireSRWLockExclusive(&s->out_lock);
    h->next = s->hits, s->hits = h, s->count++;
    // With -h the name is only there to sort by.
    s->used += h->len - (s->bare && s->lines && !s->list ? h->name : 0);
    if (s->used > s->room) s->strange = s->stop = 1;
    ReleaseSRWLockExclusive(&s->out_lock);
}

// A binary file that holds the text while lines are also collected: its hit starts with a \1 byte, so
// the caller can tell it from a text line in the same buffer (a text hit starts with the folder as
// shown, never with \1). Sorting still sees the name that follows the mark.
static void found_binary(Scan *s, Dir *d, const wchar_t *name) {
    char t[1024];
    int len = WideCharToMultiByte(CP_UTF8, 0, name, -1, t, sizeof t, NULL, NULL) - 1;
    Hit *h = calloc(1, sizeof *h);
    if (!h || len <= 0 || !put(h, "\1", 1) || !put(h, d->shown, d->len) || !put(h, t, (size_t)len)) { fail(s); if (h) free(h->text); free(h); return; }
    h->name = h->len;
    if (!put(h, "\n", 1)) { free(h->text), free(h); return; }
    AcquireSRWLockExclusive(&s->out_lock);
    h->next = s->hits, s->hits = h, s->count++;
    s->used += h->len;
    if (s->used > s->room) s->strange = s->stop = 1;
    ReleaseSRWLockExclusive(&s->out_lock);
}

static void maybe(Scan *s, Dir *d, const wchar_t *name) {
    size_t n = (wcslen(name) + 1) * sizeof *name;
    Maybe *m = malloc(sizeof *m + n);
    if (!m) { fail(s); return; }
    m->dir = share(d);
    memcpy(m->name, name, n);
    AcquireSRWLockExclusive(&s->out_lock);
    m->next = s->maybe, s->maybe = m;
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

// Looks for the texts in one file; in a search of binary files, only if it is one.
static void look(Scan *s, Dir *d, const wchar_t *path, char *buf, size_t room) {
    const wchar_t *name = path + d->path_len + 1;
    Stat st;
    int asked = file_stat(path, &st);
    Known *passed = NULL;
    if (asked) {
        if (!st.size) return;
        Known *k = known(&st);
        if (k && k->kind == 't') {
            // A zero past the head makes grep call it binary only if the text is in it.
            if (s->binary) { if (s->collect && k->zero && wanted(s, k->text, (size_t)st.size)) fail(s); return; }
            size_t n = (size_t)st.size;
            int hit = !k->bits || s->odd;
            for (int i = 0; !hit && i < s->wants; i++) hit = may_hold(k->text + n, k->bits, s->want[i]);
            if (hit && wanted(s, k->text, n)) { if (k->zero) fail(s); else found(s, d, name, k->text, n); }
            return;
        }
        if (k && k->kind == 'b') {
            int hit = !k->text;
            for (int i = 0; !hit && i < s->wants; i++) hit = may_hold(k->text, k->bits, s->want[i]);
            if (!hit) return;
            for (int i = 0; i < 4; i++) if (k->lacks[i] == s->id) return;
            if (!s->binary) {
                // Collecting binaries in this same walk: not ruled out, so read it below like a binary search.
                if (!(s->collect && s->lines && !s->bare)) { if (s->lines) maybe(s, d, name); return; }
            }
            // Not ruled out: read it, with nothing new to learn.
            if (k->text) asked = 0, passed = k;
        }
    }
    HANDLE h = open_file(path);
    if (h == INVALID_HANDLE_VALUE) { fail(s); return; }
    size_t n = 0;
    int hit = 0, ok = read_some(h, buf, HEAD, &n);
    char first[2] = {n > 0 ? buf[0] : 0, n > 1 ? buf[1] : 0};
    char *text = NULL;
    int bits = 0, zero = 0;
    int binary = ok && memchr(buf, 0, n) != NULL;
    if (ok && binary && (s->binary || (s->collect && s->lines && !s->bare))) {
        size_t have = n, most = 0, total = n;
        if (asked && st.size >= 4 && st.size <= SIEVE) {
            for (bits = 10; ((int64_t)1 << bits) < 2 * st.size; bits++) {}
            text = calloc((size_t)1 << (bits - 3), 1);
        }
        for (int i = 0; i < s->wants; i++) if (s->want[i].len > most) most = s->want[i].len;
        for (;;) {
            if ((hit = wanted(s, buf, have)) || s->stop) break;
            if (text) sift(text, bits, buf, have);
            size_t tail = have < most + 3 ? have : most + 3;
            memmove(buf, buf + have - tail, tail);
            if (!(ok = read_some(h, buf + tail, room - tail, &n)) || !n) break;
            have = tail + n, total += n;
        }
        Stat now;
        if (passed && ok && !hit && !s->stop && (int64_t)total == st.size && file_stat(path, &now) && known(&now) == passed) passed->lacks[InterlockedIncrement(&passed->turn) & 3] = s->id;
        if (!ok || hit || s->stop || !text || (int64_t)total != st.size) asked = 0;
        if (ok && hit) {
            if (s->collect && s->lines && !s->binary) found_binary(s, d, name);
            else { found(s, d, name, NULL, 0); if (!s->collect) s->stop = 1; }
        }
    } else if (ok && binary) {
        if (s->lines) maybe(s, d, name);
    } else if (ok && !s->binary) {
        LARGE_INTEGER size;
        size_t extra = 0;
        if (!GetFileSizeEx(h, &size) || size.QuadPart > BIG) ok = 0;
        // It may have become shorter since.
        else if (size.QuadPart < (int64_t)n) ok = 0;
        else {
            if (size.QuadPart >= SMALL) { for (bits = 13; bits < 19 && ((int64_t)1 << bits) < size.QuadPart; bits++) {} extra = (size_t)1 << (bits - 3); }
            if (!(text = malloc((size_t)size.QuadPart + extra + 1))) ok = 0;
        }
        if (ok) {
            size_t more = 0;
            memcpy(text, buf, n);
            if (n == HEAD) ok = read_some(h, text + n, (size_t)size.QuadPart - n, &more);
            n += more;
            hit = ok && wanted(s, text, n);
            // Past its first part a zero byte has rules of its own.
            if (ok && memchr(text, 0, n)) { if (hit) ok = 0; zero = 1; }
            if (ok && hit) found(s, d, name, text, n);
            if (ok && bits && asked && (int64_t)n == st.size) memset(text + n, 0, extra), sift(text + n, bits, text, n);
        }
    }
    CloseHandle(h);
    if (!ok) fail(s);
    if (ok && asked && (binary || (int64_t)n == st.size) && settled(&st)) {
        Known *k = calloc(1, sizeof *k);
        if (k && (binary || text)) {
            k->s = st, k->kind = binary ? 'b' : 't', k->bits = bits, k->zero = (char)zero;
            memcpy(k->head, first, 2);
            k->text = text, text = NULL;
            AcquireSRWLockExclusive(&s->out_lock);
            k->next = s->fresh;
            s->fresh = k;
            ReleaseSRWLockExclusive(&s->out_lock);
        } else free(k);
    }
    free(text);
}

// Whether a file marked as the system's is one of Git's links, or can't be read.
static int git_link(const wchar_t *path) {
    char head[10];
    size_t n = 0;
    HANDLE h = open_file(path);
    if (h == INVALID_HANDLE_VALUE) return 1;
    int ok = read_some(h, head, sizeof head, &n);
    CloseHandle(h);
    return !ok || (n == sizeof head && !memcmp(head, "!<symlink>", sizeof head));
}

static FILE_FULL_DIR_INFO *after(FILE_FULL_DIR_INFO *d) { return d->NextEntryOffset ? (void *)((char *)d + d->NextEntryOffset) : NULL; }
#define LONGEST 300 // A name is at most 255.
static int name_of(const FILE_FULL_DIR_INFO *d, wchar_t n[LONGEST]) {
    size_t chars = d->FileNameLength / sizeof(wchar_t);
    if (chars >= LONGEST) return 0;
    memcpy(n, d->FileName, chars * sizeof(wchar_t)), n[chars] = 0;
    return 1;
}
// Folders and links.
static int passed_over(const FILE_FULL_DIR_INFO *d) { return (d->FileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0; }

static void files_in(Scan *s, Dir *dir, FILE_FULL_DIR_INFO *d) {
    size_t room = s->binary ? 512 << 10 : HEAD;
    char *buf = malloc(room);
    wchar_t *path = malloc((dir->path_len + 1 + LONGEST) * sizeof *path), *n = path + dir->path_len + 1;
    if (!buf || !path || GetTickCount64() > s->until) fail(s);
    else memcpy(path, dir->path, dir->path_len * sizeof *path), n[-1] = '\\';
    for (; d && !s->stop; d = after(d)) {
        if (passed_over(d)) continue;
        if (!name_of(d, n)) { fail(s); break; }
        // Git has links of its own, marked like this. So is desktop.ini, which is a plain file.
        if ((d->FileAttributes & FILE_ATTRIBUTE_SYSTEM) && git_link(path)) fail(s);
        if (left_out(s, n, 0)) continue;
        if (InterlockedIncrement(&s->files) > MANY) fail(s);
        look(s, dir, path, buf, room);
    }
    free(buf), free(path);
}
static void CALLBACK read_files(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    Bunch *b = a;
    Scan *s = b->s;
    files_in(s, b->dir, (void *)b->list);
    leave(b->dir), free(b);
    finish(s);
}

static void CALLBACK walk(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    Folder *f = a;
    Scan *s = f->s;
    Dir *dir = f->dir;
    // One read takes most folders whole. Only names come from it: sizes and times in here can be behind.
    static __declspec(thread) __declspec(align(8)) char list[65536];
    HANDLE h = s->stop ? INVALID_HANDLE_VALUE : CreateFileW(dir->path, FILE_LIST_DIRECTORY, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (h == INVALID_HANDLE_VALUE) fail(s);
    free(f);
    Bunch *last = NULL;
    while (!s->stop) {
        if (!GetFileInformationByHandleEx(h, FileFullDirectoryInfo, list, sizeof list)) { if (GetLastError() != ERROR_NO_MORE_FILES) fail(s); break; }
        // Folders first, so that others can start on them. Files go in bunches, the last one here: this thread is awake already.
        FILE_FULL_DIR_INFO *from = NULL;
        int files = 0;
        for (FILE_FULL_DIR_INFO *d = (void *)list; d && !s->stop; d = after(d)) {
            wchar_t n[LONGEST];
            // grep passes over links inside a folder. This is where the list keeps the kind of link.
            if ((d->FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) && d->EaSize != IO_REPARSE_TAG_SYMLINK && d->EaSize != IO_REPARSE_TAG_MOUNT_POINT) fail(s);
            if (!passed_over(d)) {
                if (!from) from = d;
                files++;
            }
            if (from && (files == 64 || !d->NextEntryOffset)) {
                size_t size = (size_t)((char *)d->FileName - (char *)from) + d->FileNameLength;
                Bunch *b = malloc(sizeof *b + size);
                if (!b) { fail(s); break; }
                b->s = s, b->dir = share(dir);
                memcpy(b->list, from, size);
                ((FILE_FULL_DIR_INFO *)(b->list + ((char *)d - (char *)from)))->NextEntryOffset = 0;
                if (last) start(s, read_files, last);
                last = b, from = NULL, files = 0;
            }
            if ((d->FileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != FILE_ATTRIBUTE_DIRECTORY) continue;
            if (!name_of(d, n)) { fail(s); break; }
            if ((n[0] == '.' && (!n[1] || (n[1] == '.' && !n[2]))) || left_out(s, n, 1)) continue;
            char t[1024];
            int len = WideCharToMultiByte(CP_UTF8, 0, n, -1, t, sizeof t, NULL, NULL);
            Folder *g = len > 0 ? malloc(sizeof *g) : NULL;
            if (!g) { fail(s); break; }
            t[len - 1] = '/';
            *g = (Folder){s, new_dir(dir->path, dir->path_len, n, dir->shown, dir->len, t, (size_t)len)};
            if (!g->dir) { fail(s); free(g); break; }
            start(s, walk, g);
        }
    }
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    if (last) { InterlockedIncrement(&s->left); read_files(NULL, last); }
    leave(dir);
    finish(s);
}
static void CALLBACK read_maybe(PTP_CALLBACK_INSTANCE i, void *a) {
    (void)i;
    File *f = a;
    Scan *s = f->s;
    char *buf = s->stop ? NULL : malloc(512 << 10);
    size_t a_len = f->dir->path_len, n = wcslen(f->name) + 1;
    wchar_t *path = buf ? malloc((a_len + 1 + n) * sizeof *path) : NULL;
    if (path) memcpy(path, f->dir->path, a_len * sizeof *path), path[a_len] = '\\', memcpy(path + a_len + 1, f->name, n * sizeof *path), look(s, f->dir, path, buf, 512 << 10);
    else if (!s->stop) fail(s);
    free(path), free(buf), leave(f->dir), free(f->name), free(f);
    finish(s);
}

// `grep -r` walks folders in this order: name by name, small letters as capitals.
static int by_folder(const void *x, const void *y) {
    const Hit *a = *(Hit *const *)x, *b = *(Hit *const *)y;
    for (size_t i = 0; i < a->name && i < b->name; i++) {
        unsigned char p = (unsigned char)a->text[i], q = (unsigned char)b->text[i];
        p = p == '/' ? 0 : p >= 'a' && p <= 'z' ? p - 32 : p, q = q == '/' ? 0 : q >= 'a' && q <= 'z' ? q - 32 : q;
        if (p != q) return p < q ? -1 : 1;
    }
    return (a->name > b->name) - (a->name < b->name);
}
static int plain_name(const Hit *h) { for (size_t i = 0; i < h->name; i++) if (h->text[i] & 0x80) return 0; return 1; }

static int split(const uint8_t *t, size_t n, Text *to) {
    int k = 0;
    for (size_t i = 0, from = 0; i <= n; i++)
        if (i == n || t[i] == '\n') {
            if (i > from) { if (k == 16) return -1; to[k++] = (Text){(const char *)t + from, i - from}; }
            from = i + 1;
        }
    return k;
}

// Writes the files under `dir` that hold one of `want`, a line each with `shown` in front and in the order of
// grep, and returns how many bytes that is; -1 if this can't tell, -2 if only reading the files closely can.
// `how`: 1 ignores case, 2 looks at binary files only and stops at the first. 4 writes the lines that match
// as grep does, and then 8 numbers them, 16 leaves out names, 32 writes only names, 64 wants the text at the
// start of the line and 128 doesn't care about binary files. Without that it is -1 when only a binary file
// matches, or any with 32 or 256. 512 collects every binary file that holds the text instead, writing
// their names; with 4 (and not 16) the same walk also writes their lines, and binary hits are marked
// with a leading \1 byte (found_binary). From bit 32 on: the most lines from each file.
int64_t bloodsh_scan(const uint8_t *dir, size_t dir_len, const uint8_t *shown, size_t shown_len, const uint8_t *rules, size_t rules_len,
                     const uint8_t *want, size_t want_len, uint64_t how, uint8_t *out, size_t out_len) {
    Scan s = {.fold = how & 1, .binary = (how & 2) != 0, .lines = (how & 4) != 0, .number = (how & 8) != 0, .bare = (how & 16) != 0, .list = (how & 32) != 0,
              .start = (how & 64) != 0, .collect = (how & 512) != 0, .most = how >> 32, .until = GetTickCount64() + 3000, .room = out_len, .out_lock = SRWLOCK_INIT};
    s.plain = !s.fold && !s.start;
    s.id = (LONG64)14695981039346656037ull;
    for (size_t i = 0; i < want_len; i++) s.id = (s.id ^ want[i]) * 1099511628211;
    s.id = (s.id ^ (s.fold + 1)) | 1;
    s.wants = split(want, want_len, s.want), s.rules = split(rules, rules_len, s.rule);
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)dir, (int)dir_len, NULL, 0);
    if (s.wants <= 0 || s.rules < 0 || n <= 0) return -1;
    for (int i = 0; s.fold && i < s.wants; i++) for (size_t k = 0; k < s.want[i].len; k++) if (low(s.want[i].at[k]) == 'k' || low(s.want[i].at[k]) == 's') s.odd = !s.binary;
    wchar_t *path = malloc(((size_t)n + 1) * sizeof *path);
    Folder *f = malloc(sizeof *f);
    s.done = CreateEventW(NULL, TRUE, FALSE, NULL);
    Dir *top = NULL;
    if (path) MultiByteToWideChar(CP_UTF8, 0, (const char *)dir, (int)dir_len, path, n), top = new_dir(path, (size_t)n, NULL, (const char *)shown, shown_len, "", 0);
    free(path);
    if (!f || !top || !s.done) { free(f), leave(top); if (s.done) CloseHandle(s.done); return -1; }
    *f = (Folder){&s, top};
    AcquireSRWLockShared(&lock);
    s.left = 1;
    walk(NULL, f);
    WaitForSingleObject(s.done, INFINITE);
    // Binary files say nothing next to lines of text, unless every word counts.
    Maybe *m = s.maybe;
    int look_on = m && !(how & 128) && (!s.hits || s.list || (how & 256)) && !s.stop && !s.strange;
    if (look_on) { ResetEvent(s.done); s.binary = 1, s.lines = 0, s.odd = 0, s.left = 1; }
    size_t texts = s.count;
    for (Maybe *next; m; m = next) {
        next = m->next;
        File *g = look_on ? malloc(sizeof *g) : NULL;
        if (g) {
            *g = (File){&s, share(m->dir), _wcsdup(m->name)};
            if (g->name) start(&s, read_maybe, g);
            else { fail(&s); leave(g->dir), free(g); }
        } else if (look_on) fail(&s);
        leave(m->dir), free(m);
    }
    if (look_on) { finish(&s); WaitForSingleObject(s.done, INFINITE); if (s.count > texts) s.failed = 1; }
    ReleaseSRWLockShared(&lock);
    CloseHandle(s.done);
    if (s.fresh) {
        AcquireSRWLockExclusive(&lock);
        for (Known *k = s.fresh, *next; k; k = next) { next = k->next; keep(k); }
        ReleaseSRWLockExclusive(&lock);
    }
    Hit **all = s.count ? malloc(s.count * sizeof *all) : NULL;
    size_t used = 0, k = 0;
    if (s.count && !all) s.failed = 1;
    for (Hit *h = s.hits; h && all; h = h->next) { all[k++] = h; if ((how & 4) && !plain_name(h)) s.failed = 1; }
    if (all && !s.failed && !s.strange) {
        qsort(all, k, sizeof *all, by_folder);
        for (size_t i = 0; i < k; i++) {
            size_t skip = (how & 52) == 20 ? all[i]->name : 0;
            memcpy(out + used, all[i]->text + skip, all[i]->len - skip);
            used += all[i]->len - skip;
        }
    }
    free(all);
    for (Hit *h = s.hits, *next; h; h = next) { next = h->next; free(h->text), free(h); }
    return s.failed ? -1 : s.strange ? -2 : (int64_t)used;
}
