// Reads the icon out of an app's exe, as 64x64 RGBA. Returns 1 if it has one.
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>
#include <windows.h>

// A window, no console.
#pragma comment(linker, "/SUBSYSTEM:WINDOWS /ENTRY:mainCRTStartup")

int32_t setup_app_icon(const uint8_t *path, size_t path_len, uint8_t *out, size_t out_len) {
    enum { SIDE = 64 };
    wchar_t wide[1024];
    if (path_len == 0 || out_len != SIDE * SIDE * 4) return 0;
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)path, (int)path_len, wide, 1023);
    if (n <= 0) return 0;
    wide[n] = 0;
    HICON icon = NULL;
    UINT got = PrivateExtractIconsW(wide, 0, SIDE, SIDE, &icon, NULL, 1, 0);
    if (got == 0 || got == (UINT)-1 || !icon) return 0;
    BITMAPINFO info = {.bmiHeader = {sizeof(BITMAPINFOHEADER), SIDE, -SIDE, 1, 32, BI_RGB}};
    void *bits = NULL;
    HDC dc = CreateCompatibleDC(NULL);
    HBITMAP bmp = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &bits, NULL, 0);
    int32_t ok = 0;
    if (bmp) {
        HGDIOBJ old = SelectObject(dc, bmp);
        ZeroMemory(bits, out_len);
        ok = DrawIconEx(dc, 0, 0, icon, SIDE, SIDE, 0, NULL, DI_NORMAL) != 0;
        GdiFlush();
        const uint8_t *p = bits;
        for (size_t i = 0; i < out_len; i += 4) {
            // Windows gives BGRA with the colour already multiplied by the alpha.
            uint32_t a = p[i + 3];
            for (int c = 0; c < 3; c++) {
                uint32_t v = p[i + 2 - c];
                v = a ? v * 255 / a : 0;
                out[i + c] = (uint8_t)(v > 255 ? 255 : v);
            }
            out[i + 3] = (uint8_t)a;
        }
        SelectObject(dc, old);
        DeleteObject(bmp);
    }
    DeleteDC(dc);
    DestroyIcon(icon);
    return ok;
}

// How high a window can be here, without the taskbar.
int32_t setup_room(void) {
    RECT r;
    UINT dpi = GetDpiForSystem();
    if (!dpi || !SystemParametersInfoW(SPI_GETWORKAREA, 0, &r, 0)) return 700;
    return (int32_t)((r.bottom - r.top) * 96 / (LONG)dpi);
}

static wchar_t *widen(const uint8_t *s, size_t len) {
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, NULL, 0);
    wchar_t *w = calloc((size_t)n + 1, sizeof *w);
    if (w && n) MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, w, n);
    return w;
}

// Puts `dir` at the end of your PATH, or takes it out. Every other character stays as it is, and
// what can't be read is not written. 1 is changed, 0 is nothing to do, -1 is failed.
int32_t setup_path(const uint8_t *dir_s, size_t dir_len, const uint8_t *key_s, size_t key_len, int32_t add) {
    int32_t did = -1;
    HKEY key = NULL;
    wchar_t *dir = widen(dir_s, dir_len), *name = widen(key_s, key_len), *old = NULL, *new = NULL;
    DWORD type = REG_EXPAND_SZ, bytes = 0;
    if (!dir || !name || !*dir) goto end;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, name, 0, NULL, 0, KEY_QUERY_VALUE | KEY_SET_VALUE, NULL, &key, NULL)) goto end;
    LSTATUS got = RegQueryValueExW(key, L"Path", NULL, &type, NULL, &bytes);
    if (got == ERROR_FILE_NOT_FOUND) { type = REG_EXPAND_SZ; bytes = 0; }
    else if (got || (type != REG_SZ && type != REG_EXPAND_SZ)) goto end;
    size_t dn = wcslen(dir), cap = bytes / sizeof(wchar_t) + dn + 3;
    old = calloc(cap, sizeof *old);
    new = calloc(cap, sizeof *new);
    if (!old || !new) goto end;
    if (bytes && RegQueryValueExW(key, L"Path", NULL, NULL, (BYTE *)old, &bytes)) goto end;
    // Copy the folders that are not `dir`.
    int found = 0, first = 1;
    for (const wchar_t *p = old; *old;) {
        size_t n = wcscspn(p, L";");
        if (n == dn && _wcsnicmp(p, dir, n) == 0) found = 1;
        else {
            if (!first) wcscat(new, L";");
            wcsncat(new, p, n);
            first = 0;
        }
        if (!p[n]) break;
        p += n + 1;
    }
    if (found == (add != 0)) { did = 0; goto end; }
    if (add) {
        if (*old) wcscat(new, L";");
        wcscat(new, dir);
    }
    LSTATUS put = *new ? RegSetValueExW(key, L"Path", 0, type, (const BYTE *)new, (DWORD)((wcslen(new) + 1) * sizeof *new))
                       : RegDeleteValueW(key, L"Path");
    if (put) goto end;
    did = 1;
    // Tells Explorer, so a terminal you open now has it.
    if (_wcsicmp(name, L"Environment") == 0)
        SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, (LPARAM)L"Environment", SMTO_ABORTIFHUNG, 500, NULL);
end:
    if (key) RegCloseKey(key);
    free(dir); free(name); free(old); free(new);
    return did;
}

// Puts text on the clipboard. Another program can have it open for a moment, so this tries for half a second.
int32_t setup_copy(const uint8_t *s, size_t len) {
    int32_t ok = 0;
    wchar_t *w = widen(s, len);
    size_t bytes = w ? (wcslen(w) + 1) * sizeof *w : 0;
    // The clipboard needs an owner. This window is never shown.
    HWND owner = w ? CreateWindowExW(0, L"STATIC", NULL, 0, 0, 0, 0, 0, HWND_MESSAGE, NULL, NULL, NULL) : NULL;
    HGLOBAL mem = owner ? GlobalAlloc(GMEM_MOVEABLE, bytes) : NULL;
    void *to = mem ? GlobalLock(mem) : NULL;
    if (to) {
        memcpy(to, w, bytes);
        GlobalUnlock(mem);
        for (int i = 0; i < 25 && !ok; i++) {
            if (!OpenClipboard(owner)) { Sleep(20); continue; }
            // From here on the memory is the clipboard's.
            if (EmptyClipboard() && SetClipboardData(CF_UNICODETEXT, mem)) { ok = 1; mem = NULL; }
            CloseClipboard();
            break;
        }
    }
    if (mem) GlobalFree(mem);
    if (owner) DestroyWindow(owner);
    free(w);
    return ok;
}

// Runs `<exe> service restart`. Returns 1 if that went well within 30 s. The console it gets is hidden,
// and the service it starts shares it: with none, that one would open a window.
int32_t setup_restart(const uint8_t *exe, size_t len) {
    wchar_t *path = widen(exe, len);
    wchar_t line[1200];
    int ok = path && len < 1000 && swprintf(line, 1200, L"\"%ls\" service restart", path) > 0;
    STARTUPINFOW s = {.cb = sizeof s};
    PROCESS_INFORMATION p;
    ok = ok && CreateProcessW(path, line, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &s, &p);
    free(path);
    if (!ok) return 0;
    DWORD code = 1;
    if (WaitForSingleObject(p.hProcess, 30000) == WAIT_OBJECT_0) GetExitCodeProcess(p.hProcess, &code);
    CloseHandle(p.hThread);
    CloseHandle(p.hProcess);
    return code == 0;
}

// The process that answers shells right now, by the exe it runs from, or 0. Asking its pipe who
// serves is refused this process (it runs in a job of its own), so the processes are looked at instead.
// Only a true daemon (`<exe> --daemon`) counts: a bare bloodsh.exe is an MCP server some editor
// is using, and must never be stopped, killed, or reported as the daemon.
#include <tlhelp32.h>
typedef LONG (WINAPI *setup_ntqip)(HANDLE, ULONG, PVOID, ULONG, PULONG);
typedef struct { USHORT Length; USHORT MaximumLength; wchar_t *Buffer; } setup_us;
static int setup_is_daemon(HANDLE p) {
    static setup_ntqip qip = NULL;
    static int tried = 0;
    if (!tried) { tried = 1; HMODULE n = GetModuleHandleW(L"ntdll.dll"); if (n) qip = (setup_ntqip)GetProcAddress(n, "NtQueryInformationProcess"); }
    if (!qip) return 0;
    // The buffer holds the UNICODE_STRING and the command line right after it (60: ProcessCommandLineInformation).
    BYTE *buf = malloc(65536);
    if (!buf) return 0;
    setup_us *cmd = (setup_us *)buf;
    int has = 0;
    if (qip(p, 60, buf, 65536, NULL) == 0 && cmd->Buffer && cmd->Length >= 16) {
        wchar_t *text = cmd->Buffer;
        size_t n = cmd->Length / sizeof(wchar_t);
        if ((BYTE *)text >= buf && (BYTE *)text + cmd->Length <= buf + 65536) {
            for (size_t i = 0; i + 8 <= n; i++) {
                if (text[i] == L'-' && text[i + 1] == L'-' && text[i + 2] == L'd' && text[i + 3] == L'a' &&
                    text[i + 4] == L'e' && text[i + 5] == L'm' && text[i + 6] == L'o' && text[i + 7] == L'n') {
                    wchar_t after = i + 8 < n ? text[i + 8] : L'\0';
                    int before = i > 0 && (text[i - 1] == L' ' || text[i - 1] == L'\t' || text[i - 1] == L'"');
                    if (before && (after == L'\0' || after == L' ' || after == L'\"' || after == L'\t')) { has = 1; break; }
                }
            }
        }
    }
    free(buf);
    return has;
}
uint32_t setup_daemon(const uint8_t *exe, size_t len) {
    wchar_t *path = widen(exe, len), name[700];
    uint32_t found = 0;
    if (!path || len >= 1000) { free(path); return 0; }
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) { free(path); return 0; }
    PROCESSENTRY32W e = {.dwSize = sizeof e};
    if (Process32FirstW(snap, &e)) {
        do {
            if (_wcsicmp(e.szExeFile, L"bloodsh.exe") != 0) continue;
            HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, e.th32ProcessID);
            if (!p) continue;
            DWORD n = 700;
            if (QueryFullProcessImageNameW(p, 0, name, &n) && n < 700 && _wcsicmp(name, path) == 0 && setup_is_daemon(p)) found = e.th32ProcessID;
            CloseHandle(p);
            if (found) break;
        } while (Process32NextW(snap, &e));
    }
    CloseHandle(snap);
    free(path);
    return found;
}
// Waits a little, so waiting for the daemon to end is not a busy spin.
int32_t setup_sleep(uint32_t ms) { Sleep(ms); return 1; }
// Ends the daemon by its process id, for when talking to it is not ours to do.
int32_t setup_kill(uint32_t pid) {
    HANDLE p = OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, FALSE, pid);
    if (!p) return 0;
    int ok = TerminateProcess(p, 0) != 0 && WaitForSingleObject(p, 3000) == WAIT_OBJECT_0;
    CloseHandle(p);
    return ok;
}
// Runs `<exe> --start` or `--stop` and waits for it. Returns 1 if that went well.
int32_t setup_life(const uint8_t *exe, size_t len, int32_t start) {
    wchar_t *path = widen(exe, len), line[1200];
    int ok = path && len < 1000 && swprintf(line, 1200, L"\"%ls\" --%ls", path, start ? L"start" : L"stop") > 0;
    STARTUPINFOW s = {.cb = sizeof s};
    PROCESS_INFORMATION p;
    ok = ok && CreateProcessW(path, line, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &s, &p);
    free(path);
    if (!ok) return 0;
    DWORD code = 1;
    if (WaitForSingleObject(p.hProcess, 20000) == WAIT_OBJECT_0) GetExitCodeProcess(p.hProcess, &code);
    CloseHandle(p.hThread);
    CloseHandle(p.hProcess);
    return code == 0;
}
