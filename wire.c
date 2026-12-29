#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wire.h"
#include <sddl.h>

int user_sid(HANDLE process, wchar_t *sid, size_t room, int *high) {
    union { TOKEN_USER u; TOKEN_MANDATORY_LABEL l; BYTE b[256]; } t;
    HANDLE token;
    DWORD n;
    wchar_t *text = NULL;
    int ok = 0;
    if (!OpenProcessToken(process, TOKEN_QUERY, &token)) return 0;
    if (GetTokenInformation(token, TokenUser, &t, sizeof t, &n) && ConvertSidToStringSidW(t.u.User.Sid, &text)) {
        ok = wcslen(text) < room;
        if (ok) wcscpy(sid, text);
        LocalFree(text);
    }
    if (ok) ok = GetTokenInformation(token, TokenIntegrityLevel, &t, sizeof t, &n);
    if (ok) {
        DWORD level = *GetSidSubAuthority(t.l.Label.Sid, (DWORD)*GetSidSubAuthorityCount(t.l.Label.Sid) - 1);
        *high = level >= SECURITY_MANDATORY_HIGH_RID ? 1 : level < SECURITY_MANDATORY_MEDIUM_RID ? -1 : 0;
    }
    CloseHandle(token);
    return ok;
}

int pipe_name(wchar_t *name, size_t room) {
    wchar_t given[200], sid[200];
    int high = 0;
    given[0] = 0;
    DWORD n = GetEnvironmentVariableW(L"BLOODSH_PIPE", given, 200);
    if (n >= 200 || !wcscmp(given, L"off")) return 0;
    if (n) return swprintf(name, room, L"%ls%ls", wcsncmp(given, L"\\\\.\\pipe\\", 9) ? L"\\\\.\\pipe\\" : L"", given) > 0;
    return user_sid(GetCurrentProcess(), sid, 200, &high) && swprintf(name, room, L"\\\\.\\pipe\\bloodsh-v2-%ls%ls", sid, high > 0 ? L"-admin" : high ? L"-low" : L"") > 0;
}

// Keeps the last LOG_MOST entries. They are written beside it first, so nobody ever sees half a file.
static void trim_log(const wchar_t *path) {
    const DWORD all = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, head = sizeof LOG_HEAD - 1;
    HANDLE f = CreateFileW(path, GENERIC_READ, all, NULL, OPEN_EXISTING, 0, NULL);
    LARGE_INTEGER size = {0};
    DWORD n = 0, from = 0, did = 0;
    int left = LOG_MOST;
    char *b = NULL;
    if (f == INVALID_HANDLE_VALUE) return;
    if (GetFileSizeEx(f, &size) && size.QuadPart > 0 && size.QuadPart < 16 << 20 && (b = malloc((size_t)size.QuadPart)) && !ReadFile(f, b, (DWORD)size.QuadPart, &n, NULL)) n = 0;
    CloseHandle(f);
    for (DWORD i = n; i-- > 0 && left >= 0;) {
        if ((i && b[i - 1] != '\n') || n - i < head || memcmp(b + i, LOG_HEAD, head)) continue;
        if (left-- > 0) from = i;
    }
    wchar_t next[1100];
    if (left < 0 && swprintf(next, 1100, L"%ls.%lu.tmp", path, GetCurrentProcessId()) > 0) {
        f = CreateFileW(next, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (f != INVALID_HANDLE_VALUE) {
            int ok = WriteFile(f, b + from, n - from, &did, NULL) && did == n - from;
            CloseHandle(f);
            if (!ok || !MoveFileExW(next, path, MOVEFILE_REPLACE_EXISTING)) DeleteFileW(next);
        }
    }
    free(b);
}

int32_t bloodsh_log(const uint8_t *path, size_t path_len, const uint8_t *entry, size_t len) {
    const DWORD all = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
    wchar_t p[1000];
    int ok = 0, n = path_len && path_len < 3000 ? MultiByteToWideChar(CP_UTF8, 0, (const char *)path, (int)path_len, p, 999) : 0;
    if (n <= 0) return 0;
    p[n] = 0;
    // The daemon, MCP servers and shells all write here: one at a time, or a trim would lose what another adds.
    HANDLE turn = CreateMutexW(NULL, FALSE, L"Local\\bloodsh-refused-log");
    DWORD w = turn ? WaitForSingleObject(turn, 2000) : WAIT_FAILED;
    if (w == WAIT_OBJECT_0 || w == WAIT_ABANDONED) {
        DWORD did = 0;
        HANDLE f = len ? CreateFileW(p, FILE_APPEND_DATA, all, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL) : CreateFileW(p, GENERIC_WRITE, all, NULL, TRUNCATE_EXISTING, 0, NULL);
        if (f == INVALID_HANDLE_VALUE) ok = !len && GetLastError() == ERROR_FILE_NOT_FOUND;
        else {
            ok = !len || (WriteFile(f, entry, (DWORD)len, &did, NULL) && did == len);
            CloseHandle(f);
            if (ok && len) trim_log(p);
        }
        ReleaseMutex(turn);
    }
    if (turn) CloseHandle(turn);
    return ok;
}
