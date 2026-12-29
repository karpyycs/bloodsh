// What `ls -l` shows of a file, read the way Git's own programs read it.
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "file.h"

static int by_handle(const wchar_t *path, Stat *s) {
    HANDLE h = CreateFileW(path, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    FILE_BASIC_INFO basic;
    FILE_STANDARD_INFO size;
    BOOL ok = GetFileInformationByHandleEx(h, FileBasicInfo, &basic, sizeof basic) &&
              GetFileInformationByHandleEx(h, FileStandardInfo, &size, sizeof size);
    CloseHandle(h);
    if (ok) *s = (Stat){0, 0, basic.LastWriteTime.QuadPart, 0, size.EndOfFile.QuadPart, size.AllocationSize.QuadPart, basic.FileAttributes, size.NumberOfLinks};
    return ok;
}

// Keeps your name and group for `ls -l`, and gives them back when nothing new comes in.
uint64_t bloodsh_owner(const uint8_t *in, size_t in_len, uint8_t *out, size_t out_len) {
    static SRWLOCK lock = SRWLOCK_INIT;
    static uint8_t owner[256];
    static size_t len;
    AcquireSRWLockExclusive(&lock);
    if (in_len && in_len <= sizeof owner) memcpy(owner, in, len = in_len);
    size_t n = len <= out_len ? len : 0;
    memcpy(out, owner, n);
    ReleaseSRWLockExclusive(&lock);
    return n;
}

// What a program says that says the same each time (`uname -a`), under its command line. With `text` it is kept.
uint64_t bloodsh_known(const uint8_t *key, size_t key_len, const uint8_t *text, size_t text_len, uint8_t *out, size_t out_len) {
    static SRWLOCK lock = SRWLOCK_INIT;
    static struct { uint8_t key[64], text[256]; size_t key_len, len; } all[16];
    static size_t count;
    size_t n = 0, i = 0;
    if (key_len > sizeof all->key || text_len > sizeof all->text) return 0;
    AcquireSRWLockExclusive(&lock);
    while (i < count && (all[i].key_len != key_len || memcmp(all[i].key, key, key_len))) i++;
    if (i < count && all[i].len <= out_len) memcpy(out, all[i].text, n = all[i].len);
    else if (i == count && text_len && count < 16) {
        memcpy(all[i].key, key, all[i].key_len = key_len);
        memcpy(all[i].text, text, all[i].len = text_len);
        count++;
    }
    ReleaseSRWLockExclusive(&lock);
    return n;
}

static int which_file(const uint8_t *path, size_t len, BY_HANDLE_FILE_INFORMATION *f) {
    wchar_t *w = wide(path, len);
    HANDLE h = w ? CreateFileW(w, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL) : INVALID_HANDLE_VALUE;
    free(w);
    if (h == INVALID_HANDLE_VALUE) return 0;
    int ok = GetFileInformationByHandle(h, f);
    CloseHandle(h);
    return ok;
}

// Whether two paths lead to the same folder, also through a link.
int32_t bloodsh_same_dir(const uint8_t *a, size_t a_len, const uint8_t *b, size_t b_len) {
    BY_HANDLE_FILE_INFORMATION x, y;
    return which_file(a, a_len, &x) && which_file(b, b_len, &y) && x.dwVolumeSerialNumber == y.dwVolumeSerialNumber &&
           x.nFileIndexHigh == y.nFileIndexHigh && x.nFileIndexLow == y.nFileIndexLow;
}

// The folder that `path` really is, past all links and in its own spelling. Returns its length, or 0.
uint64_t bloodsh_real(const uint8_t *path, size_t len, uint8_t *out, size_t out_len) {
    wchar_t *w = wide(path, len), real[1024];
    HANDLE h = w ? CreateFileW(w, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL) : INVALID_HANDLE_VALUE;
    free(w);
    if (h == INVALID_HANDLE_VALUE) return 0;
    DWORD n = GetFinalPathNameByHandleW(h, real, 1024, FILE_NAME_NORMALIZED | VOLUME_NAME_DOS);
    CloseHandle(h);
    // `\\?\C:\x`, and nothing on another PC.
    if (n < 7 || n >= 1024 || real[5] != ':') return 0;
    int k = WideCharToMultiByte(CP_UTF8, 0, real + 4, (int)n - 4, (char *)out, (int)out_len, NULL, NULL);
    return k > 0 ? (uint64_t)k : 0;
}

// Removes a folder with nothing in it. 0 if it could not.
int32_t bloodsh_rmdir(const uint8_t *path, size_t len) {
    wchar_t *w = wide(path, len);
    int ok = w && RemoveDirectoryW(w);
    free(w);
    return ok;
}

// The key that puts `text` in the order of a language such as `en-US`: Git's programs ask Windows as well. Returns its
// length, or 0 if there is none or it is too long.
uint64_t bloodsh_order(const uint8_t *lang, size_t lang_len, const uint8_t *text, size_t len, uint8_t *out, size_t out_len) {
    wchar_t name[LOCALE_NAME_MAX_LENGTH], w[1024];
    if (!lang_len || lang_len >= LOCALE_NAME_MAX_LENGTH || !len || len > 1024) return 0;
    for (size_t i = 0; i < lang_len; i++) name[i] = lang[i];
    name[lang_len] = 0;
    // One it only makes up from its parts has no order: Git takes that for `C`.
    DWORD id = 0;
    if (!GetLocaleInfoEx(name, LOCALE_ILANGUAGE | LOCALE_RETURN_NUMBER, (wchar_t *)&id, sizeof id / sizeof(wchar_t)) || id == 0x1000 || id == 0) return 0;
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, (const char *)text, (int)len, w, 1024);
    if (n <= 0) return 0;
    int k = LCMapStringEx(name, LCMAP_SORTKEY, w, n, (wchar_t *)out, (int)out_len, NULL, NULL, 0);
    return k > 0 ? (uint64_t)k : 0;
}

// PATH as a program started now would get it: the PC's, then yours. Cached until the registry
// changes so every call does not re-read it. Returns its length, or 0.
uint64_t bloodsh_path(uint8_t *out, size_t out_len) {
    enum { MOST = 32768 };
    static SRWLOCK lock = SRWLOCK_INIT;
    static HKEY hkey[2];
    static HANDLE ev[2];
    static char cached[65536];
    static size_t cached_len;
    static int ready;
    AcquireSRWLockExclusive(&lock);
    int fired[2] = {0, 0};
    int stale = !ready;
    if (ready) {
        for (int i = 0; i < 2; i++) {
            if (!ev[i] || WaitForSingleObject(ev[i], 0) == WAIT_OBJECT_0) {
                fired[i] = 1;
                stale = 1;
            }
        }
    }
    if (stale) {
        wchar_t mine[128];
        // The tests use a key of their own.
        DWORD k = GetEnvironmentVariableW(L"BLOODSH_PATH_KEY", mine, 128);
        if (k == 0 || k >= 128) wcscpy(mine, L"Environment");
        const wchar_t *keys[] = {L"SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment", mine};
        for (int i = 0; i < 2; i++) {
            if (!ready) {
                if (RegOpenKeyExW(i ? HKEY_CURRENT_USER : HKEY_LOCAL_MACHINE, keys[i], 0, KEY_NOTIFY, &hkey[i]) == 0)
                    ev[i] = CreateEventW(NULL, FALSE, FALSE, NULL);
            }
            if (hkey[i] && ev[i] && (!ready || fired[i])) {
                if (RegNotifyChangeKeyValue(hkey[i], FALSE, REG_NOTIFY_CHANGE_LAST_SET | REG_NOTIFY_THREAD_AGNOSTIC, ev[i], TRUE)) {
                    CloseHandle(ev[i]);
                    ev[i] = NULL;
                }
            }
        }
        ready = 1;
        wchar_t *w = malloc(2 * MOST * sizeof *w);
        cached_len = 0;
        if (w) {
            size_t n = 0;
            for (int i = 0; i < 2; i++) {
                DWORD size = (MOST - 1) * sizeof *w;
                if (RegGetValueW(i ? HKEY_CURRENT_USER : HKEY_LOCAL_MACHINE, keys[i], L"Path", RRF_RT_REG_SZ | RRF_RT_REG_EXPAND_SZ, NULL, w + n, &size)) continue;
                n += wcslen(w + n);
                w[n++] = L';';
            }
            int len = n ? WideCharToMultiByte(CP_UTF8, 0, w, (int)n, cached, sizeof cached, NULL, NULL) : 0;
            if (len > 0) cached_len = (size_t)len;
            free(w);
        }
    }
    size_t ret = cached_len && cached_len <= out_len ? cached_len : 0;
    if (ret) memcpy(out, cached, ret);
    ReleaseSRWLockExclusive(&lock);
    return (uint64_t)ret;
}

// One path of `bloodsh_info`, with a zero behind it.
static int one(const wchar_t *path, size_t n, uint64_t *out, size_t width, int64_t now, const DYNAMIC_TIME_ZONE_INFORMATION *zone) {
    Stat s;
    int quick = file_stat(path, &s);
    if ((!quick && !by_handle(path, &s)) || (s.attrs & FILE_ATTRIBUTE_REPARSE_POINT)) return 0;
    int folder = (s.attrs & FILE_ATTRIBUTE_DIRECTORY) != 0, system = (s.attrs & FILE_ATTRIBUTE_SYSTEM) != 0;
    // Git has links of its own, which are files marked like this.
    if (system && !folder && width == 4) return 0;
    out[0] = s.attrs;
    out[1] = folder ? 0 : (uint64_t)s.size;
    out[2] = (uint64_t)s.disk;
    out[3] = s.links;
    if (width == 4) return 1;
    FILETIME ft = {(DWORD)s.wrote, (DWORD)(s.wrote >> 32)};
    SYSTEMTIME utc, at;
    if (!FileTimeToSystemTime(&ft, &utc) || !SystemTimeToTzSpecificLocalTimeEx(zone, &utc, &at)) return 0;
    int64_t age = now - s.wrote;
    out[4] = at.wYear;
    out[5] = at.wMonth;
    out[6] = at.wDay;
    out[7] = at.wHour * 60u + at.wMinute;
    out[8] = age > 0 && age < 15778476LL * 10000000;
    out[9] = 1;
    if (folder || (!system && n > 4 && _wcsicmp(path + n - 4, L".exe") == 0)) return 1;
    // A program or a script, by its first bytes.
    char head[2] = {0};
    if (s.size >= 2 && !(quick && file_head(&s, head))) {
        DWORD got = 0;
        HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
        if (h == INVALID_HANDLE_VALUE) return 0;
        BOOL ok = ReadFile(h, head, 2, &got, NULL);
        CloseHandle(h);
        if (!ok) return 0;
        if (got < 2) head[0] = 0;
        else if (quick) file_keep_head(&s, head);
    }
    if (system && head[0] == '!' && head[1] == '<') return 0;
    out[9] = (head[0] == '#' && head[1] == '!') || (head[0] == 'M' && head[1] == 'Z') || (head[0] == ':' && head[1] == '\n');
    return 1;
}

// `paths` has one on each line, and `out` room for `width` numbers about each: attributes, size, bytes on
// disk, links, year, month, day, minutes of the day, changed in the last six months, can be run; or only the
// first four. Asks about every file itself: what the folder's own list says of size and time can be behind,
// and it has no links. Returns 0 if one can't be read or is a link.
int32_t bloodsh_info(const uint8_t *paths, size_t paths_len, uint64_t width, uint64_t *out, size_t out_len) {
    if (paths_len == 0 || (width != 10 && width != 4)) return 0;
    DYNAMIC_TIME_ZONE_INFORMATION zone;
    FILETIME f;
    if (width == 10 && GetDynamicTimeZoneInformation(&zone) == TIME_ZONE_ID_INVALID) return 0;
    GetSystemTimePreciseAsFileTime(&f);
    int64_t now = ((int64_t)f.dwHighDateTime << 32) | f.dwLowDateTime;
    size_t k = 0;
    for (size_t from = 0, i = 0; i <= paths_len; i++) {
        if (i < paths_len && paths[i] != '\n') continue;
        wchar_t wide[1024];
        int n = i > from ? MultiByteToWideChar(CP_UTF8, 0, (const char *)paths + from, (int)(i - from), wide, 1023) : 0;
        if (n <= 0 || (k + 1) * width > out_len) return 0;
        wide[n] = 0;
        if (!one(wide, (size_t)n, out + k * width, width, now, &zone)) return 0;
        k++, from = i + 1;
    }
    return k * width == out_len;
}
