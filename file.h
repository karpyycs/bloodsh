#pragma once
// What `info.c` and `scan.c` share.
#include <stdint.h>
#include <windows.h>
typedef struct { int64_t id, volume, wrote, changed, size, disk; uint32_t attrs, links; } Stat;
int file_stat(const wchar_t *path, Stat *s);
// The first two bytes of a file, if they are remembered.
int file_head(const Stat *s, char head[2]);
void file_keep_head(const Stat *s, const char head[2]);
// What `pool.c` and `stream.c` share.
wchar_t *wide(const uint8_t *t, size_t n);
int make_pipe(HANDLE *r, HANDLE *w, DWORD room);
// See `run_warm`.
typedef struct { HANDLE gone; int (*look)(void *arg); void *arg; } Watch;
int run_warm(const uint8_t *key, size_t key_len, const uint8_t *job, size_t job_len, uint64_t ms, uint64_t *code, Watch *w);
// The shell client of a request, which starts programs for it: see `SAY_START` in wire.h.
int far_start(uint64_t client, const uint8_t *text, size_t n);
int far_pipe(HANDLE *r, wchar_t name[80]);
HANDLE far_event(uint64_t client);
int far_code(uint64_t client, DWORD *code);
int start_in_job(const wchar_t *exe, const wchar_t *line, const wchar_t *dir, const wchar_t *vars, HANDLE in, HANDLE out, HANDLE err, HANDLE *job, PROCESS_INFORMATION *p);
