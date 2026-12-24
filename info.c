// What `ls -l` shows of a file, read the way Git's own programs read it.
#include <stdint.h>
#include <windows.h>

// out: attributes, size, bytes on disk, links, year, month, day, minutes of the day, changed in the
// last six months, can be run; or only the first four. Returns 0 if it can't be read or is a link.
int32_t bloodsh_info(const uint8_t *path, size_t path_len, uint64_t *out, size_t out_len) {
    wchar_t wide[1024];
    if (path_len == 0 || (out_len != 10 && out_len != 4)) return 0;
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)path, (int)path_len, wide, 1023);
    if (n <= 0) return 0;
    wide[n] = 0;
    HANDLE h = CreateFileW(wide, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    FILE_BASIC_INFO basic;
    FILE_STANDARD_INFO size;
    BOOL ok = GetFileInformationByHandleEx(h, FileBasicInfo, &basic, sizeof basic) &&
              GetFileInformationByHandleEx(h, FileStandardInfo, &size, sizeof size);
    CloseHandle(h);
    if (!ok || (basic.FileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_SYSTEM))) return 0;
    out[0] = basic.FileAttributes;
    out[1] = size.Directory ? 0 : (uint64_t)size.EndOfFile.QuadPart;
    out[2] = (uint64_t)size.AllocationSize.QuadPart;
    out[3] = size.NumberOfLinks;
    if (out_len == 4) return 1;
    FILETIME ft = {basic.LastWriteTime.LowPart, (DWORD)basic.LastWriteTime.HighPart}, now;
    SYSTEMTIME utc, at;
    if (!FileTimeToSystemTime(&ft, &utc) || !SystemTimeToTzSpecificLocalTimeEx(NULL, &utc, &at)) return 0;
    GetSystemTimePreciseAsFileTime(&now);
    int64_t age = (((int64_t)now.dwHighDateTime << 32) | now.dwLowDateTime) - basic.LastWriteTime.QuadPart;
    out[4] = at.wYear;
    out[5] = at.wMonth;
    out[6] = at.wDay;
    out[7] = at.wHour * 60u + at.wMinute;
    out[8] = age > 0 && age < 15778476LL * 10000000;
    out[9] = 1;
    if (size.Directory || (n > 4 && _wcsicmp(wide + n - 4, L".exe") == 0)) return 1;
    // A program or a script, by its first bytes.
    char head[2] = {0};
    DWORD got = 0;
    if (size.EndOfFile.QuadPart >= 2) {
        h = CreateFileW(wide, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
        if (h == INVALID_HANDLE_VALUE) return 0;
        ok = ReadFile(h, head, 2, &got, NULL);
        CloseHandle(h);
        if (!ok) return 0;
    }
    out[9] = got == 2 && ((head[0] == '#' && head[1] == '!') || (head[0] == 'M' && head[1] == 'Z') || (head[0] == ':' && head[1] == '\n'));
    return 1;
}
