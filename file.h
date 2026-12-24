// What `info.c` and `scan.c` share.
#include <stdint.h>
#include <windows.h>
typedef struct { int64_t id, volume, wrote, changed, size, disk; uint32_t attrs, links; } Stat;
int file_stat(const wchar_t *path, Stat *s);
// The first two bytes of a file, if they are remembered.
int file_head(const Stat *s, char head[2]);
void file_keep_head(const Stat *s, const char head[2]);
