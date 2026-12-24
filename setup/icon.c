// Reads the icon out of an app's exe, as 64x64 RGBA. Returns 1 if it has one.
#include <stdint.h>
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
