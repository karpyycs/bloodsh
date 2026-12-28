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
                if (RegNotifyChangeKeyValue(hkey[i], FALSE, REG_NOTIFY_CHANGE_LAST_SET, ev[i], TRUE)) {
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

// out: attributes, size, bytes on disk, links, year, month, day, minutes of the day, changed in the
// last six months, can be run; or only the first four. Returns 0 if it can't be read or is a link.
int32_t bloodsh_info(const uint8_t *path, size_t path_len, uint64_t *out, size_t out_len) {
    wchar_t wide[1024];
    if (path_len == 0 || (out_len != 10 && out_len != 4)) return 0;
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)path, (int)path_len, wide, 1023);
    if (n <= 0) return 0;
    wide[n] = 0;
    Stat s;
    int quick = file_stat(wide, &s);
    if ((!quick && !by_handle(wide, &s)) || (s.attrs & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_SYSTEM))) return 0;
    int folder = (s.attrs & FILE_ATTRIBUTE_DIRECTORY) != 0;
    out[0] = s.attrs;
    out[1] = folder ? 0 : (uint64_t)s.size;
    out[2] = (uint64_t)s.disk;
    out[3] = s.links;
    if (out_len == 4) return 1;
    FILETIME ft = {(DWORD)s.wrote, (DWORD)(s.wrote >> 32)}, now;
    SYSTEMTIME utc, at;
    if (!FileTimeToSystemTime(&ft, &utc) || !SystemTimeToTzSpecificLocalTimeEx(NULL, &utc, &at)) return 0;
    GetSystemTimePreciseAsFileTime(&now);
    int64_t age = (((int64_t)now.dwHighDateTime << 32) | now.dwLowDateTime) - s.wrote;
    out[4] = at.wYear;
    out[5] = at.wMonth;
    out[6] = at.wDay;
    out[7] = at.wHour * 60u + at.wMinute;
    out[8] = age > 0 && age < 15778476LL * 10000000;
    out[9] = 1;
    if (folder || (n > 4 && _wcsicmp(wide + n - 4, L".exe") == 0)) return 1;
    // A program or a script, by its first bytes.
    char head[2] = {0};
    if (s.size >= 2 && !(quick && file_head(&s, head))) {
        DWORD got = 0;
        HANDLE h = CreateFileW(wide, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
        if (h == INVALID_HANDLE_VALUE) return 0;
        BOOL ok = ReadFile(h, head, 2, &got, NULL);
        CloseHandle(h);
        if (!ok) return 0;
        if (got < 2) head[0] = 0;
        else if (quick) file_keep_head(&s, head);
    }
    out[9] = (head[0] == '#' && head[1] == '!') || (head[0] == 'M' && head[1] == 'Z') || (head[0] == ':' && head[1] == '\n');
    return 1;
}
