#include <stdlib.h>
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
    if (ok) *high = *GetSidSubAuthority(t.l.Label.Sid, (DWORD)*GetSidSubAuthorityCount(t.l.Label.Sid) - 1) >= SECURITY_MANDATORY_HIGH_RID;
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
    return user_sid(GetCurrentProcess(), sid, 200, &high) && swprintf(name, room, L"\\\\.\\pipe\\bloodsh-v1-%ls%ls", sid, high ? L"-admin" : L"") > 0;
}
