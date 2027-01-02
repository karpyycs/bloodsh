"""Benchmark bloodsh against Git Bash, PowerShell and the harnesses AI agents run in, at zero API cost.

    python tests/bench.py [--direct | --harnesses] [--harness opencode|claude|dsh|pi] [--warm] [--verbose]

Part A (--direct) times one representative agent workload (single commands plus an
8-command parallel burst) in every mode: Git Bash, PowerShell, bloodsh as a shell
(warm daemon), --strict-nobash, --compact, --bloody and the MCP tools (run, and
run_batch for the burst). Medians of 7 runs after 1 warm-up. Needs Git for Windows,
Python and a built bloodsh.exe / bloodsh-sh.exe beside this file's repo root
(sh build.sh; the bundled tools in tools/ and tools/bloody/ are copied into the
bench home when present). Run it in a clean checkout for the grep row: Git Bash grep
and exact shell grep scan whatever tree they are given, binaries included (in shell
mode scan.c now answers binary matches itself instead of falling back to Git grep),
while MCP grep is ripgrep, which skips binary files.

Part B (--harnesses) runs the real opencode / Claude Code / DSH / Pi binaries against a
tiny local mock LLM server (http.server, <1 ms answers, no network, no API key). With
--warm, OpenCode's `serve` stays up across prompts and the table reports pure interactive
wall time, per-tool-call ms (from mock turn gaps), turns and tool output bytes.
The mock replays one fixed repo-inspection script, so wall time is harness
overhead plus tool execution only. Every harness gets isolated temp config/data
dirs (XDG_CONFIG_HOME / CLAUDE_CONFIG_DIR / DSH_HOME / --agent-dir) - your real configs are
never read for settings or written to - and is skipped, with a note, when its
binary is not found. bloodsh itself always runs from a temp home with its own
BLOODSH_PIPE and BLOODSH_STATS=off, so the live daemon and stats are untouched.
Set BENCH_CAPTURE=<file> to log what the mock server was asked (tool names and
the scripted answer), which is how the replay is kept honest.

Exit code is 0 when the direct matrix completes; a harness config that fails is
reported as failed in its table instead of sinking the whole run.
"""
import argparse, glob, json, os, re, shutil, statistics, subprocess, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
for _k in [k for k in os.environ if k.startswith('BLOODSH_')]:
    del os.environ[_k]  # a caller's BLOODSH_NOBASH etc. must not leak into the timings
from mcp_client import Mcp, remove, temp_dir
from watch_bash import path as proc_path, snap

PIPE = f'bloodsh-bench-{os.getpid()}'
BENCH_ENV = {'BLOODSH_PIPE': PIPE, 'BLOODSH_STATS': 'off', 'BLOODSH_REFUSED_LOG': 'off',
             'BLOODSH_IDLE_MS': '60000', 'BLOOD_THREADS': '16'}
GIT_ROOT = os.environ.get('BLOODSH_GIT') or os.path.join(os.environ.get('ProgramW6432', r'C:\Program Files'), 'Git')
GIT_BASH = os.path.join(GIT_ROOT, 'bin', 'bash.exe')
if not os.path.exists(GIT_BASH):
    _w = shutil.which('bash.exe') or shutil.which('bash')
    GIT_BASH = _w or GIT_BASH
POWERSHELL = shutil.which('pwsh') or shutil.which('powershell.exe') or shutil.which('powershell') or 'powershell.exe'
VERBOSE = False

def clean_env(extra=None):
    keep = {k: v for k, v in os.environ.items()
            if not k.startswith(('BLOODSH_', 'OPENCODE_', 'CLAUDE_', 'XDG_', 'ANTHROPIC_'))
            and k not in ('DSH_HOME', 'DSH_PERMISSION_MODE', 'PI_CODING_AGENT_DIR', 'PI_CODING_AGENT_SESSION_DIR')}
    return {**keep, **BENCH_ENV, **(extra or {})}

def out(*a):
    print(*a, flush=True)

# ---------------------------------------------------------------- the workload
# (bash command, PowerShell equivalent) - the same job either way.
SINGLES = [
    ('ls -la', 'Get-ChildItem -Force'),
    ('cat README.md | head -20', 'Get-Content README.md -TotalCount 20'),
    ('grep -rn "TODO" .', 'Get-ChildItem -Recurse -File -Force | Select-String -CaseSensitive TODO'),
    ('find . -maxdepth 2 -type f | sort', 'Get-ChildItem -File -Recurse -Depth 2 -Force | Sort-Object FullName | ForEach-Object FullName'),
    ("awk '{print $1}' README.md | sort | uniq -c", "Get-Content README.md | ForEach-Object { ($_ -split ' ')[0] } | Group-Object | Sort-Object Count -Descending"),
    ('diff <(head -20 README.md) <(head -25 README.md)', 'Compare-Object (Get-Content README.md -TotalCount 20) (Get-Content README.md -TotalCount 25)'),
    ('git status --short', 'git status --short'),
    ('mkdir -p _b/x && touch _b/x/a && rm -rf _b', 'New-Item -ItemType Directory -Force _b/x | Out-Null; New-Item -ItemType File -Force _b/x/a | Out-Null; Remove-Item -Recurse -Force _b'),
    ("printf 'hello world\\n' | sed 's/world/blood/'", "'hello world' | ForEach-Object { $_ -replace 'world', 'blood' }"),
    ("echo '{\"a\":7}' | jq -c .a", "'{\"a\":7}' | jq -c .a"),
]
BURST = [c for c, _ in SINGLES[:7]] + ['git log --oneline -5']
SCRIPT_BASH = ['ls -la', 'grep -rn "TODO" . | head -20', "sed -n '1,40p' README.md",
               'git status --short', 'git log --oneline -5',
               'diff <(head -20 README.md) <(head -25 README.md) || true']
SCRIPT_PS = ['Get-ChildItem -Force',
             'Get-ChildItem -Recurse -File -Force | Select-String -CaseSensitive TODO | Select-Object -First 20',
             'Get-Content README.md -TotalCount 40', 'git status --short', 'git log --oneline -5',
             'Compare-Object (Get-Content README.md -TotalCount 20) (Get-Content README.md -TotalCount 25) || $null']
PROMPT = ('Inspect this repository for me: list the files, search the code for TODOs, read the '
          'first 40 lines of README.md, and check git status and the last 5 commits. Use the '
          'shell/tool commands available to you. When you have all of it, reply with one short '
          'paragraph summarizing what you found.')

def clean_b():
    shutil.rmtree(os.path.join(ROOT, '_b'), ignore_errors=True)

def run_bytes(argv, env=None):
    """Run once, return stdout bytes. Timeouts/exits are the workload's business, not the bench's."""
    r = subprocess.run(argv, cwd=ROOT, env=env or clean_env(), stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    return len(r.stdout)

def timed(fn, runs=7, warmup=1):
    for _ in range(warmup):
        fn()
    times, sizes = [], []
    for _ in range(runs):
        t = time.perf_counter(); sizes.append(fn()); times.append((time.perf_counter() - t) * 1000)
    return statistics.median(times), statistics.median(sizes)

# ---------------------------------------------------------------- bench home
class BenchHome:
    """A throwaway bloodsh install (fresh exe/sh/tools beside each other) on its own pipe."""
    def __init__(self):
        self.dir = temp_dir('bloodsh-bench-home-')
        for f in ('bloodsh.exe', 'bloodsh-sh.exe'):
            shutil.copy(os.path.join(ROOT, f), os.path.join(self.dir, f))
        os.makedirs(os.path.join(self.dir, 'sh'))
        shutil.copy(os.path.join(ROOT, 'bloodsh-sh.exe'), os.path.join(self.dir, 'sh', 'bash.exe'))
        os.makedirs(os.path.join(self.dir, 'tools'), exist_ok=True)
        for f in ('rg.exe', 'awk.exe', 'jq.exe'):
            p = os.path.join(ROOT, 'tools', f)
            if os.path.exists(p): shutil.copy(p, os.path.join(self.dir, 'tools', f))
        os.makedirs(os.path.join(self.dir, 'tools', 'bloody'), exist_ok=True)
        for p in glob.glob(os.path.join(ROOT, 'tools', 'bloody', '*.exe')):
            shutil.copy(p, os.path.join(self.dir, 'tools', 'bloody', os.path.basename(p)))
        # The DSH plugin expects its copy at <home>/dsh/index.js with <home>/sh/bash.exe beside <home>.
        os.makedirs(os.path.join(self.dir, 'dsh'))
        for f in ('index.js', 'package.json'):
            shutil.copy(os.path.join(ROOT, 'agent', 'dsh', f), os.path.join(self.dir, 'dsh', f))
        self.exe = os.path.join(self.dir, 'bloodsh.exe')
        self.sh = os.path.join(self.dir, 'sh', 'bash.exe')
    def stop_daemon(self):
        # The daemon answering on our private pipe is ours alone; end it so nothing leaks.
        import ctypes
        from ctypes import wintypes as w
        K = ctypes.WinDLL('kernel32')
        K.CreateFileW.restype = w.HANDLE
        K.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        K.GetNamedPipeServerProcessId.argtypes = [w.HANDLE, w.LPVOID]
        K.CloseHandle.argtypes = [w.HANDLE]
        pid = 0
        for _ in range(20):
            h = K.CreateFileW('\\\\.\\pipe\\' + PIPE, 0xC0000000, 0, None, 3, 0, None)
            if h != w.HANDLE(-1).value:
                n = w.DWORD(); K.GetNamedPipeServerProcessId(h, ctypes.byref(n)); pid = n.value; K.CloseHandle(h); break
            time.sleep(.05)
        if pid:
            subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True)
    def close(self):
        self.stop_daemon(); clean_b(); remove(self.dir)

# ---------------------------------------------------------------- part A
def direct(home):
    env = clean_env()
    if not (os.path.exists(home.exe) and os.path.exists(home.sh)):
        raise SystemExit('bloodsh.exe / bloodsh-sh.exe not built beside the repo root; run sh build.sh first')
    subprocess.run([home.sh, '-c', 'echo bench-warm'], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    mcp = Mcp([home.exe], env={**BENCH_ENV, 'BLOODSH_PLAIN': ''})
    try:
        mcp.call('run', cmd='echo bench-warm', cwd=ROOT)
        def sub(argv): return lambda: run_bytes(argv, env)
        def mrun(c): return len(mcp.call('run', cmd=c, cwd=ROOT).encode('utf-8'))
        modes = [  # (label, argv builder for a bash command, PowerShell argv or None, mcp?)
            ('Git Bash', lambda c, p: [GIT_BASH, '-c', c], lambda c, p: [POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', p], False),
            ('PowerShell', None, None, False),
            ('bloodsh shell', lambda c, p: [home.sh, '-c', c], None, False),
            ('bloodsh strict', lambda c, p: [home.sh, '--strict-nobash', '-c', c], None, False),
            ('bloodsh compact', lambda c, p: [home.sh, '--compact', '-c', c], None, False),
            ('bloodsh bloody', lambda c, p: [home.sh, '--bloody', '-c', c], None, False),
            ('MCP run', None, None, True),
        ]
        results = {}  # label -> [(ms, bytes) per command]
        labels = []
        for label, build, psbuild, ismcp in modes:
            if label == 'PowerShell':
                results[label] = []
                for c, p in SINGLES:
                    fn = (lambda p=p: (clean_b(), run_bytes([POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', p], env))[1])
                    results[label].append(timed(fn))
                labels.append(label); continue
            results[label] = []
            for c, p in SINGLES:
                if ismcp:
                    fn = (lambda c=c: (clean_b(), mrun(c))[1])
                else:
                    fn = (lambda c=c, p=p, build=build: (clean_b(), run_bytes(build(c, p), env))[1])
                results[label].append(timed(fn))
            labels.append(label)
        clean_b()
        def burst_times(run_one, runs=7):
            def once():
                with ThreadPoolExecutor(8) as ex: list(ex.map(run_one, BURST))
                return 0
            ms, _ = timed(once, runs=runs)
            return ms
        bursts = {
            'Git Bash': burst_times(lambda c: run_bytes([GIT_BASH, '-c', c], env)),
            'PowerShell': burst_times(lambda c: run_bytes([POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', dict(SINGLES).get(c, c)], env)),
            'bloodsh shell': burst_times(lambda c: run_bytes([home.sh, '-c', c], env)),
            'bloodsh strict': burst_times(lambda c: run_bytes([home.sh, '--strict-nobash', '-c', c], env)),
            'bloodsh compact': burst_times(lambda c: run_bytes([home.sh, '--compact', '-c', c], env)),
            'bloodsh bloody': burst_times(lambda c: run_bytes([home.sh, '--bloody', '-c', c], env)),
            'MCP run (8 parallel calls)': burst_times(lambda c: mrun(c)),
            'MCP run_batch (1 call, 8 cmds)': timed(lambda: len(mcp.call('run_batch', cmds=BURST, cwd=ROOT).encode('utf-8')))[0],
        }
        batch_bytes = statistics.median([len(mcp.call('run_batch', cmds=BURST, cwd=ROOT).encode('utf-8')) for _ in range(3)])
        print('Direct engine matrix - median ms (7 runs after 1 warm-up), in this repo')
        print(f'{"command":46}' + ''.join(f'{l:>17}' for l in labels))
        for i, (c, _) in enumerate(SINGLES):
            print(f'{c[:45]:46}' + ''.join(f'{results[l][i][0]:17.1f}' for l in labels))
        print(f'{f"all {len(SINGLES)} (sum of medians)":46}' + ''.join(f'{sum(r[i][0] for i in range(len(SINGLES))):17.1f}' for l in labels for r in [results[l]]))
        print()
        print('Stdout bytes (median) - compact and MCP against the raw Git Bash answer:')
        print(f'{"command":46}{"Git Bash":>12}{"compact":>12}{"MCP run":>12}')
        for i, (c, _) in enumerate(SINGLES):
            print(f'{c[:45]:46}{results["Git Bash"][i][1]:12.0f}{results["bloodsh compact"][i][1]:12.0f}{results["MCP run"][i][1]:12.0f}')
        print()
        print('Parallel burst - 8 independent commands at once, median wall ms (7 runs):')
        for k, v in bursts.items(): print(f'  {k:32} {v:8.1f}')
        print(f'  MCP run_batch bytes sent (median): {batch_bytes:.0f}')
        raw8 = None
        try:
            raw8 = sum(run_bytes([GIT_BASH, '-c', c], env) for c in BURST)
            print(f'  Same 8 in Git Bash, total stdout bytes: {raw8}')
        except Exception:
            pass
        return results, bursts
    finally:
        mcp.close()

# ---------------------------------------------------------------- the mock LLM
def _text_of(content):
    if isinstance(content, str): return content
    if isinstance(content, list):
        return ''.join(p.get('text', '') if isinstance(p, dict) else str(p) for p in content)
    return '' if content is None else str(content)

def count_results(messages, protocol):
    n, size = 0, 0
    for m in messages or []:
        if protocol == 'openai':
            if m.get('role') == 'tool':
                n += 1; size += len(_text_of(m.get('content')).encode('utf-8'))
        else:
            c = m.get('content')
            if isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get('type') == 'tool_result':
                        n += 1; size += len(_text_of(b.get('content')).encode('utf-8'))
    return n, size

def norm_tools(raw, protocol):
    tools = []
    for t in raw or []:
        if protocol == 'openai':
            f = t.get('function') or {}
            tools.append({'name': f.get('name') or t.get('name', ''), 'desc': f.get('description') or t.get('description', ''),
                          'schema': f.get('parameters') or {}})
        else:
            tools.append({'name': t.get('name', ''), 'desc': t.get('description', ''), 'schema': t.get('input_schema') or {}})
    return tools

def _props(schema):
    if not isinstance(schema, dict): return {}
    p = schema.get('properties')
    if isinstance(p, dict): return p
    for v in schema.values():
        if isinstance(v, dict):
            r = _props(v)
            if r: return r
    return {}

def _first(props, keys): return next((k for k in keys if k in props), None)

def shell_args(tool, command, cwd=ROOT):
    props = _props(tool['schema']); a = {}
    k = _first(props, ('command', 'cmd', 'script', 'input')) or 'command'
    a[k] = command
    for ck in ('cwd', 'workdir', 'working_directory', 'directory'):
        if ck in props: a[ck] = cwd
    if 'description' in props: a['description'] = 'bench check'
    return a

def run_args(tool, cmd, cwd=ROOT):
    props = _props(tool['schema']); a = {}
    k = _first(props, ('cmd', 'command', 'script', 'input')) or 'cmd'
    a[k] = cmd
    for ck in ('cwd', 'workdir', 'working_directory', 'path'):
        if ck in props: a[ck] = cwd
    return a

def batch_args(tool, cmds, cwd=ROOT):
    props = _props(tool['schema']); a = {}
    key = _first(props, ('cmds', 'calls', 'commands')) or 'cmds'
    items = (props.get(key) or {}).get('items') or {}
    ip = _props(items)
    if ip:
        ck = _first(ip, ('cmd', 'command')) or 'cmd'; a[key] = []
        for c in cmds:
            it = {ck: c}
            for wk in ('cwd', 'workdir', 'path'):
                if wk in ip: it[wk] = cwd
            a[key].append(it)
    else:
        a[key] = list(cmds)
    for wk in ('cwd', 'workdir', 'path'):
        if wk in props: a[wk] = cwd
    return a

def codemode_args(tool, cwd=None):
    props = _props(tool['schema'])
    where = json.dumps(cwd or ROOT)
    # OpenCode 1.19's code mode lists MCP tools under tools.<server>; older builds expose `tools.shell`.
    code = ('const cmds = ' + json.dumps(SCRIPT_BASH) + ';\n'
            'const cwd = ' + where + ';\n'
            'if (tools.bloodsh && tools.bloodsh.run_batch) return await tools.bloodsh.run_batch({ cmds, cwd });\n'
            'const call = tools.bloodsh && tools.bloodsh.run ? (c) => tools.bloodsh.run({ cmd: c, cwd }) : (c) => tools.shell({ command: c });\n'
            'const results = await Promise.all(cmds.map(async (command) => {\n'
            '  try { return await call(command); } catch (e) { return String(e); }\n'
            '}));\n'
            'return results.map((r) => typeof r === "string" ? r : JSON.stringify(r)).join("\\n");')
    k = _first(props, ('code', 'script', 'source')) or 'code'
    return {k: code}

def picode_args(tool, cwd=ROOT):
    # Pi's codemode (its default MCP exposure): MCP tools are called as tools.mcp__<server>__<tool>.
    props = _props(tool['schema'])
    cmds = ', '.join(json.dumps(c) for c in SCRIPT_BASH)  # bloodsh's run_batch takes strings, with cwd beside them
    code = ('const r = await tools.mcp__bloodsh__run_batch({cmds: [' + cmds + '], cwd: ' + json.dumps(cwd) + '});\n'
            'return ((r.content || []).map((c) => c.text || "").join("\\n")) || JSON.stringify(r);')
    k = _first(props, ('code', 'script', 'source')) or 'code'
    return {k: code}

class Mock:
    """Scripted brain: counts tool results already in the conversation and answers the next step."""
    def __init__(self):
        self.lock = threading.Lock(); self.mode = 'sequential'; self.dialect = 'bash'; self.cwd = ROOT
        self.turns = 0; self.tool_bytes = 0; self.final = False; self.calls = 0
        self.gaps = []; self.last_tool = None
        self.capture = os.environ.get('BENCH_CAPTURE', '')
    def reset(self, mode, dialect='bash', cwd=ROOT):
        with self.lock:
            self.mode, self.dialect, self.turns, self.tool_bytes, self.final = mode, dialect, 0, 0, False
            self.cwd = cwd
            self.gaps = []; self.last_tool = None
    def decide(self, tools, n_results, res_bytes, detail=None):
        with self.lock:
            now = time.perf_counter()
            if self.last_tool is not None:
                self.gaps.append((now - self.last_tool) * 1000); self.last_tool = None
            self.calls += 1; call = self.calls
            if tools:
                self.turns += 1; self.tool_bytes = max(self.tool_bytes, res_bytes)
            mode = self.mode
        def find(pred):
            return next((t for t in tools if pred(t)), None)
        lname = lambda t: t['name'].lower()
        mcp_batch = find(lambda t: 'bloodsh' in lname(t) and 'batch' in lname(t))
        mcp_run = find(lambda t: 'bloodsh' in lname(t) and 'run' in lname(t) and 'batch' not in lname(t))
        shell = find(lambda t: lname(t) in ('bash', 'shell')) or find(lambda t: lname(t) == 'pwsh') or find(lambda t: lname(t) == 'bash')
        code_tool = find(lambda t: lname(t) in ('execute', 'codemode', 'code_mode', 'code') or 'code mode' in t['desc'].lower())
        final = ('text', None, 'Done. I inspected the repository: listed its files, searched for TODOs, '
                                'read the top of README.md, and checked git status and recent commits.')
        got = None
        if not tools:
            got = final
        elif mode == 'sequential':
            script = SCRIPT_PS if (shell and shell['name'].lower() == 'pwsh') else SCRIPT_BASH
            got = ('tool', shell, shell_args(shell, script[min(n_results, 5)], self.cwd)) if n_results < 6 and shell else final
        elif mode == 'single':
            got = ('tool', mcp_run, run_args(mcp_run, SCRIPT_BASH[min(n_results, 5)], self.cwd)) if n_results < 6 and mcp_run else final
        elif mode == 'batch':
            got = ('tool', mcp_batch, batch_args(mcp_batch, SCRIPT_BASH, self.cwd)) if n_results < 1 and mcp_batch else final
        elif mode == 'codemode':
            got = ('tool', code_tool, codemode_args(code_tool, self.cwd)) if n_results < 1 and code_tool else final
        elif mode == 'picode':
            got = ('tool', code_tool, picode_args(code_tool, self.cwd)) if n_results < 1 and code_tool else final
        if got[0] == 'text':
            with self.lock: self.final = True
        elif got[0] == 'tool':
            with self.lock: self.last_tool = time.perf_counter()
        if self.capture:
            try:
                with open(self.capture, 'a', encoding='utf-8') as f:
                    f.write(json.dumps({'call': call, 'mode': mode, 'tools': [t['name'] for t in tools], 'toolinfo': [{'name': t['name'], 'desc': (t['desc'] or '')[:600], 'schema': t['schema']} for t in tools],
                                        'results': n_results, 'answer': got[0],
                                        'tool': got[1]['name'] if got[1] else None, 'detail': detail}) + '\n')
            except OSError: pass
        if VERBOSE and tools:
            out(f'  [mock] turn {self.turns}: {got[0]} {got[1]["name"] if got[1] else ""} results={n_results}')
        return got

class Server(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, *a): pass  # a harness exiting mid-request is not a bench failure
MOCK = Mock()
FINAL_TEXT = ('Done. I inspected the repository: listed its files, searched for TODOs, '
              'read the top of README.md, and checked git status and recent commits.')

def openai_reply(body, decided):
    kind, tool, payload = decided
    model = body.get('model') or 'bench-model'
    if kind == 'tool':
        tc = [{'id': f'call_bench_{MOCK.calls}', 'type': 'function',
               'function': {'name': tool['name'], 'arguments': json.dumps(payload)}}]
        msg, finish = {'role': 'assistant', 'content': None, 'tool_calls': tc}, 'tool_calls'
    else:
        msg, finish = {'role': 'assistant', 'content': payload}, 'stop'
    if body.get('stream'):
        chunks = []
        base = {'id': 'chatcmpl-bench', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': model}
        if kind == 'tool':
            args = json.dumps(payload)
            thirds = [args[:len(args) // 3], args[len(args) // 3:2 * len(args) // 3], args[2 * len(args) // 3:]] if len(args) > 3 else [args]
            parts = [p for p in thirds if p] or [args]
            chunks.append({**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'tool_calls': [
                {'index': 0, 'id': tc[0]['id'], 'type': 'function', 'function': {'name': tool['name'], 'arguments': parts[0]}}]}, 'finish_reason': None}]})
            for p in parts[1:]:
                chunks.append({**base, 'choices': [{'index': 0, 'delta': {'tool_calls': [
                    {'index': 0, 'function': {'arguments': p}}]}, 'finish_reason': None}]})
        else:
            chunks.append({**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': payload}, 'finish_reason': None}]})
        chunks.append({**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}]})
        return 'sse', chunks
    return 'json', {'id': 'chatcmpl-bench', 'object': 'chat.completion', 'created': int(time.time()), 'model': model,
                    'choices': [{'index': 0, 'message': msg, 'finish_reason': finish}],
                    'usage': {'prompt_tokens': 100, 'completion_tokens': 10, 'total_tokens': 110}}

def anthropic_reply(body, decided):
    kind, tool, payload = decided
    model = body.get('model') or 'bench-model'
    if kind == 'tool':
        block = {'type': 'tool_use', 'id': f'toolu_bench_{MOCK.calls}', 'name': tool['name'], 'input': payload}
        stop = 'tool_use'
    else:
        block = {'type': 'text', 'text': payload}; stop = 'end_turn'
    if body.get('stream'):
        if kind == 'tool':
            start = {'type': 'tool_use', 'id': block['id'], 'name': tool['name'], 'input': {}}
            delta = {'type': 'input_json_delta', 'partial_json': json.dumps(payload)}
        else:
            start = {'type': 'text', 'text': ''}; delta = {'type': 'text_delta', 'text': payload}
        ev = [('message_start', {'type': 'message_start', 'message': {'id': 'msg_bench', 'type': 'message', 'role': 'assistant',
                 'model': model, 'content': [], 'stop_reason': None, 'usage': {'input_tokens': 100, 'output_tokens': 0}}}),
              ('content_block_start', {'type': 'content_block_start', 'index': 0, 'content_block': start}),
              ('content_block_delta', {'type': 'content_block_delta', 'index': 0, 'delta': delta}),
              ('content_block_stop', {'type': 'content_block_stop', 'index': 0}),
              ('message_delta', {'type': 'message_delta', 'delta': {'stop_reason': stop}, 'usage': {'output_tokens': 10}}),
              ('message_stop', {'type': 'message_stop'})]
        return 'sse_anthropic', ev
    return 'json', {'id': 'msg_bench', 'type': 'message', 'role': 'assistant', 'model': model,
                    'content': [block], 'stop_reason': stop, 'usage': {'input_tokens': 100, 'output_tokens': 10}}

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def _send(self, code, ctype, data):
        if isinstance(data, str): data = data.encode('utf-8')
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(data)))
        self.end_headers(); self.wfile.write(data)
    def _json(self, obj, code=200): self._send(code, 'application/json', json.dumps(obj))
    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if n else b''
        try: return json.loads(raw.decode('utf-8')) if raw else {}
        except ValueError: return {}
    def do_GET(self):
        if self.path.rstrip('/').endswith('/models'):
            self._json({'object': 'list', 'data': [{'id': 'bench-model', 'object': 'model', 'created': 0, 'owned_by': 'bench'}]})
        elif self.path.rstrip('/') in ('', '/health'):
            self._json({'status': 'ok'})
        else:
            self._json({'error': 'not found'}, 404)
    def do_POST(self):
        body = self._body(); p = self.path.rstrip('/')
        if 'count_tokens' in p:
            self._json({'input_tokens': 100}); return
        protocol = 'openai' if p.endswith('chat/completions') else 'anthropic'
        try:
            tools = norm_tools(body.get('tools'), protocol)
            n, size = count_results(body.get('messages'), protocol)
            detail = [{'role': m.get('role'), 'head': _text_of(m.get('content'))[:240]} for m in (body.get('messages') or []) if m.get('role') == 'tool'] if protocol == 'openai' else None
            decided = MOCK.decide(tools, n, size, detail)
            kind, obj = (openai_reply if protocol == 'openai' else anthropic_reply)(body, decided)
        except Exception as e:  # never break a harness on a mock bug; answer-ending text instead
            if MOCK.capture:
                try:
                    with open(MOCK.capture, 'a', encoding='utf-8') as f: f.write(json.dumps({'error': repr(e)}) + '\n')
                except OSError: pass
            kind, obj = ('json', {'choices': [{'message': {'role': 'assistant', 'content': FINAL_TEXT}, 'finish_reason': 'stop'}]}) if protocol == 'openai' \
                else ('json', {'id': 'msg_bench', 'type': 'message', 'role': 'assistant', 'model': 'bench-model',
                               'content': [{'type': 'text', 'text': FINAL_TEXT}], 'stop_reason': 'end_turn', 'usage': {}})
        if kind == 'json':
            self._json(obj)
        elif kind == 'sse':
            data = ''.join(f'data: {json.dumps(c)}\n\n' for c in obj) + 'data: [DONE]\n\n'
            self._send(200, 'text/event-stream', data)
        else:
            data = ''.join(f'event: {ev}\ndata: {json.dumps(d)}\n\n' for ev, d in obj)
            self._send(200, 'text/event-stream', data)

# ---------------------------------------------------------------- watches
class GitBashWatch:
    """Notices a Git Bash starting while a harness runs (ours is <home>/sh/bash.exe, never Git's)."""
    def __init__(self):
        self.seen = {}; self.go = False; self.gitprefix = GIT_ROOT.replace('\\', '/').lower()
    def _loop(self):
        while self.go:
            try:
                for pid, (pp, name) in snap().items():
                    if name in ('bash.exe', 'sh.exe') and pid not in self.seen:
                        p = proc_path(pid)
                        if p != '?': self.seen[pid] = p
            except Exception: pass
            time.sleep(.002)
    def start(self):
        self.go = True; self.t = threading.Thread(target=self._loop, daemon=True); self.t.start()
    def stop(self):
        self.go = False; self.t.join(timeout=2)
    def baseline(self): return set(self.seen)
    def started(self, base):
        return any(pid not in base and p.replace('\\', '/').startswith(self.gitprefix) for pid, p in self.seen.items())

WATCH = GitBashWatch()

def run_harness(name, argv, env, mode, dialect='bash', timeout=240, runs=3, cwd=ROOT):
    times = []
    for _ in range(runs):
        MOCK.reset(mode, dialect, cwd); base = WATCH.baseline()
        t = time.perf_counter()
        try:
            r = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
            tail = r.stdout.decode('utf-8', 'replace')[-600:]
            rc = r.returncode
        except subprocess.TimeoutExpired:
            tail, rc = 'timed out', -1
        except Exception as e:
            tail, rc = repr(e), -1
        ms = (time.perf_counter() - t) * 1000
        ok = MOCK.final and rc == 0 and MOCK.tool_bytes > 0  # no bytes back means the scripted tool was never called
        times.append({'ms': ms, 'ok': ok, 'turns': MOCK.turns, 'bytes': MOCK.tool_bytes, 'gitbash': WATCH.started(base), 'tail': tail})
        if VERBOSE: out(f'  [{name}] {"ok" if ok else "FAILED"} {ms:.0f} ms, turns={MOCK.turns}, bytes={MOCK.tool_bytes}, gitbash={times[-1]["gitbash"]}')
    good = sorted((x for x in times if x['ok']), key=lambda x: x['ms'])
    rep = good[len(good) // 2] if good else (sorted(times, key=lambda x: x['ms'])[len(times) // 2] if times else None)
    if rep: rep['median_ms'] = statistics.median([x['ms'] for x in (good or times)]); rep['ok'] = bool(good); rep['runs'] = len(good)
    return rep

SUMMARY = []  # (harness title, config label, rep) for the all-harnesses table at the end
def print_summary():
    if not SUMMARY: return
    out('All harnesses together - median wall ms of the mock-LLM inspection script:')
    out(f'{"harness / config":52}{"wall ms":>10}{"turns":>7}{"tool bytes":>12}{"Git Bash?":>11}')
    for title, label, rep in SUMMARY:
        what = f'{title.split(" (")[0]}: {label}'
        if rep is None: out(f'{what:52}{"skipped":>10}')
        elif not rep.get('ok'): out(f'{what:52}{"FAILED":>10}  tail: {rep.get("tail", "")[-120:].strip()[:120]}')
        else: out(f'{what:52}{rep["median_ms"]:10.0f}{rep["turns"]:7}{rep["bytes"]:12}{"yes" if rep["gitbash"] else "no":>11}')
    out()
def print_harness(title, rows):
    for label, rep in rows: SUMMARY.append((title, label, rep))
    out(title)
    out(f'{"config":34}{"wall ms":>10}{"turns":>7}{"tool bytes":>12}{"Git Bash?":>11}')
    for label, rep in rows:
        if rep is None:
            out(f'{label:34}{"skipped":>10}')
        elif not rep.get('ok'):
            out(f'{label:34}{"FAILED":>10}  tail: {rep.get("tail", "")[-160:].strip()[:160]}')
        else:
            out(f'{label:34}{rep["median_ms"]:10.0f}{rep["turns"]:7}{rep["bytes"]:12}{"yes" if rep["gitbash"] else "no":>11}')
    out()

def version_of(argv, env=None):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, env=env)
        return (r.stdout.strip().splitlines() or [''])[0][:60]
    except Exception: return ''

def find_binary(names, globs=()):
    for n in names:
        p = shutil.which(n)
        if p: return p
    import glob as _g
    for g in globs:
        hits = sorted(_g.glob(os.path.expanduser(g)))
        if hits: return hits[-1]
    return None

def mcp_env(home):
    return {**BENCH_ENV}

# ---------------------------------------------------------------- OpenCode
def opencode_config(port, shell=None, mcp_home=None, extra=None, snapshots=None):
    cfg = {'$schema': 'https://opencode.ai/config.json', 'model': 'bench/bench-model',
           'provider': {'bench': {'npm': '@ai-sdk/openai-compatible', 'name': 'Bench (local mock)',
                                  'options': {'baseURL': f'http://127.0.0.1:{port}/v1', 'apiKey': 'bench'},
                                  'models': {'bench-model': {'name': 'Bench Model', 'tool_call': True,
                                                             'limit': {'context': 128000, 'output': 8192}}}}}}
    if shell: cfg['shell'] = shell
    if mcp_home:
        cfg['mcp'] = {'bloodsh': {'type': 'local', 'command': [mcp_home.exe], 'environment': mcp_env(mcp_home)}}
    if snapshots is not None: cfg['snapshots'] = snapshots
    if extra: cfg.update(extra)
    return cfg

def opencode_xdg(cfg, plugin=False):
    xdg = temp_dir('bench-oc-xdg-'); data = temp_dir('bench-oc-data-'); cache = temp_dir('bench-oc-cache-')
    os.makedirs(os.path.join(xdg, 'opencode'), exist_ok=True)
    if plugin:
        os.makedirs(os.path.join(xdg, 'opencode', 'plugins'), exist_ok=True)
        shutil.copy(os.path.join(ROOT, 'agent', 'opencode', 'plugin.js'), os.path.join(xdg, 'opencode', 'plugins', 'bloodsh.js'))
    with open(os.path.join(xdg, 'opencode', 'opencode.json'), 'w', encoding='utf-8') as f: json.dump(cfg, f, indent=2)
    return xdg, data, cache

def opencode(home, port, runs=3):
    binary = find_binary(('opencode', 'opencode.exe'),
                         (r'~/AppData/Local/Programs/ai.opencode.desktop/opencode-cli.exe',))
    if not binary:
        out('OpenCode: skipped (not installed)'); return
    ver = version_of([binary, '--version'])
    out(f'OpenCode ({ver}) against the local mock LLM, median of {runs}:')
    cfgs = [
        ('No bloodsh', 'sequential', {'shell': GIT_BASH}),
        ('bloodsh Shell only', 'sequential', {'shell': home.sh}),
        ('Shell + full_codemode', 'codemode', {'shell': home.sh, 'mcp': True, 'experimental': {'full_codemode': True}, 'env': {'OPENCODE_EXPERIMENTAL_CODE_MODE': '1'}}),
        ('bloodsh MCP only (run_batch)', 'batch', {'mcp': True}),
        ('Shell + MCP (run x6)', 'single', {'shell': home.sh, 'mcp': True}),
    ]
    rows = []
    for label, mode, extra in cfgs:
        xdg, data, cache = opencode_xdg(opencode_config(port, shell=extra.get('shell'), mcp_home=home if extra.get('mcp') else None,
                                                        extra={'experimental': extra['experimental']} if extra.get('experimental') else None))
        try:
            env = clean_env({'XDG_CONFIG_HOME': xdg, 'XDG_DATA_HOME': data, 'XDG_CACHE_HOME': cache, **extra.get('env', {})})
            try:
                probe = subprocess.run([binary, '--standalone', 'run', '--help'], capture_output=True, text=True, timeout=30, env=env, stdin=subprocess.DEVNULL)
                helptext = probe.stdout + probe.stderr
                legacy = 'opencode run [message..]' in helptext and 'opencode completion' not in helptext
            except Exception: legacy = False
            argv = ([binary, '--standalone', 'run', '--auto', '--archived'] if legacy else [binary, 'run', '--auto']) + [
                '--model', 'bench/bench-model', '--format', 'json', PROMPT]
            rows.append((label, run_harness('opencode:' + label, argv, env, mode, runs=runs)))
        finally:
            home.stop_daemon(); remove(xdg); remove(data); remove(cache)
    print_harness(f'OpenCode ({ver})', rows)

def http_json(url, method='GET', body=None, timeout=180):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))

def opencode_warm(home, port, runs=5, warmup=2):
    """One `opencode serve` per config stays up across prompts: only the warm interactive path is timed."""
    import socket
    binary = find_binary(('opencode', 'opencode.exe'),
                         (r'~/AppData/Local/Programs/ai.opencode.desktop/opencode-cli.exe',))
    if not binary:
        out('OpenCode: skipped (not installed)'); return
    ver = version_of([binary, '--version'])
    out(f'OpenCode ({ver}) warm interactive (server already up, local mock LLM, median of {runs}):')
    cfgs = [
        ('No bloodsh (Git Bash)', 'sequential', {'shell': GIT_BASH}),
        ('bloodsh Shell only', 'sequential', {'shell': home.sh}),
        ('bloodsh Shell + code mode (MCP)', 'codemode', {'shell': home.sh, 'mcp': True, 'experimental': {'full_codemode': True}, 'env': {'OPENCODE_EXPERIMENTAL_CODE_MODE': '1'}}),
        ('bloodsh MCP (run x6)', 'single', {'mcp': True}),
        ('bloodsh MCP (run_batch)', 'batch', {'mcp': True}),
        ('bloodsh Plugin (run x6)', 'single', {'plugin': True}),
        ('bloodsh Plugin (run_batch)', 'batch', {'plugin': True}),
    ]
    rows = []
    for label, mode, extra in cfgs:
        xdg, data, cache = opencode_xdg(opencode_config(port, shell=extra.get('shell'), mcp_home=home if extra.get('mcp') else None,
                                                        extra={'experimental': extra['experimental']} if extra.get('experimental') else None,
                                                        snapshots=False), plugin=bool(extra.get('plugin')))
        srv = None
        try:
            env = clean_env({'XDG_CONFIG_HOME': xdg, 'XDG_DATA_HOME': data, 'XDG_CACHE_HOME': cache,
                             'BLOODSH_EXE': home.exe, **extra.get('env', {})})
            s = socket.socket(); s.bind(('127.0.0.1', 0)); p2 = s.getsockname()[1]; s.close()
            srv = subprocess.Popen([binary, 'serve', '--port', str(p2)], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            base = f'http://127.0.0.1:{p2}'
            deadline = time.time() + 40; ready = False
            while time.time() < deadline:
                try: http_json(base + '/session', timeout=2); ready = True; break
                except Exception:
                    if srv.poll() is not None:
                        out(f'  [{label}] server exited: ' + srv.stdout.read().decode('utf-8', 'replace')[-300:].strip()); break
                    time.sleep(0.1)
            if not ready:
                rows.append((label, None)); continue
            def prompt():
                sid = http_json(base + '/session', 'POST', {})['id']
                MOCK.reset(mode, 'bash', ROOT)
                t0 = time.perf_counter()
                http_json(base + f'/session/{sid}/message', 'POST',
                          {'model': {'providerID': 'bench', 'modelID': 'bench-model'}, 'parts': [{'type': 'text', 'text': PROMPT}]})
                return {'ms': (time.perf_counter() - t0) * 1000, 'gaps': list(MOCK.gaps), 'turns': MOCK.turns,
                        'bytes': MOCK.tool_bytes, 'ok': MOCK.final and MOCK.tool_bytes > 0}
            for _ in range(warmup): prompt()
            got = [prompt() for _ in range(runs)]
            good = [r for r in got if r['ok']] or got
            gaps = [g for r in good for g in r['gaps']]
            rep = {'median_ms': statistics.median([r['ms'] for r in good]),
                   'per_call_ms': statistics.median(gaps) if gaps else 0.0,
                   'tool_ms_total': statistics.median([sum(r['gaps']) for r in good]),
                   'turns': statistics.median([r['turns'] for r in good]),
                   'bytes': statistics.median([r['bytes'] for r in good]),
                   'ok': any(r['ok'] for r in good), 'gitbash': False, 'tail': str(good[0]) if not any(r['ok'] for r in good) else ''}
            rows.append((label, rep))
        finally:
            if srv:
                try: srv.kill(); srv.wait(timeout=5)
                except Exception: pass
            home.stop_daemon()
            for _ in range(50):
                try:
                    if PIPE not in os.listdir('\\\\.\\pipe\\'): break
                except OSError: break
                time.sleep(0.05)
            remove(xdg); remove(data); remove(cache)
    out(f'{"config":36}{"wall ms":>9}{"per call ms":>12}{"turns":>7}{"tool bytes":>11}')
    for label, rep in rows:
        if rep is None: out(f'{label:36}{"FAILED":>9}')
        else: out(f'{label:36}{rep["median_ms"]:9.1f}{rep["per_call_ms"]:12.2f}{rep["turns"]:7.0f}{rep["bytes"]:11.0f}')
    out()

# ---------------------------------------------------------------- Claude Code
def claude_code(home, port, runs=3):
    binary = find_binary(('claude', 'claude.exe'),
                         (r'~/AppData/Local/Claude-Data/*/claude-code/*/*/claude.exe', r'~/.local/bin/claude.exe', r'~/.local/bin/claude'))
    if not binary:
        out('Claude Code: skipped (not installed)'); return
    ver = version_of([binary, '--version'])
    out(f'Claude Code ({ver}) against the local mock LLM, median of {runs}:')
    cfgs = [
        ('No bloodsh', 'sequential', GIT_BASH, False),
        ('bloodsh Shell only', 'sequential', home.sh, False),
        ('Shell + MCP (run_batch)', 'batch', home.sh, True),
    ]
    rows = []
    for label, mode, bashpath, with_mcp in cfgs:
        cfgdir = temp_dir('bench-claude-')
        try:
            with open(os.path.join(cfgdir, 'settings.json'), 'w', encoding='utf-8') as f:
                json.dump({'env': {'CLAUDE_CODE_GIT_BASH_PATH': bashpath}}, f, indent=2)
            if with_mcp:
                dot = {'mcpServers': {'bloodsh': {'type': 'stdio', 'command': home.exe, 'args': [],
                                                  'env': mcp_env(home), 'alwaysLoad': True}}}
                with open(os.path.join(cfgdir, '.claude.json'), 'w', encoding='utf-8') as f: json.dump(dot, f, indent=2)
            env = clean_env({'CLAUDE_CONFIG_DIR': cfgdir, 'CLAUDE_CODE_GIT_BASH_PATH': bashpath,
                             'ANTHROPIC_BASE_URL': f'http://127.0.0.1:{port}', 'ANTHROPIC_API_KEY': 'bench',
                             'ANTHROPIC_AUTH_TOKEN': 'bench', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1'})
            argv = [binary, '-p', PROMPT, '--output-format', 'json', '--permission-mode', 'bypassPermissions',
                    '--model', 'bench-model', '--no-session-persistence']
            rows.append((label, run_harness('claude:' + label, argv, env, mode, runs=runs)))
        finally:
            remove(cfgdir)
    print_harness(f'Claude Code ({ver})', rows)

# ---------------------------------------------------------------- DSH
def dsh_command(binary, *a):
    """dsh.cmd is a thin wrapper: the Electron binary run as Node on cli.js inside app.asar.
    Calling that directly avoids cmd /c quote-stripping mangling paths and prompts with spaces."""
    if binary.lower().endswith('.cmd'):
        approot = os.path.normpath(os.path.join(os.path.dirname(binary), '..', '..', '..', '..'))
        exe = os.path.join(approot, 'DeepSeek Harness.exe')
        cli = os.path.join(approot, 'resources', 'app.asar', 'dsh', 'node_modules', '@deepseek-ai', 'dsh-desktop-host', 'lib', 'cli.js')
        if os.path.exists(exe) and os.path.exists(cli):
            return [exe, '--expose-internals', cli, *a], {'ELECTRON_RUN_AS_NODE': '1'}
    return [binary, *a], {}

def dsh_repo():
    """A throwaway copy of this repo, for DSH to work in.

    DSH's workspace-write sandbox stamps its workspace folder with a Low mandatory integrity label and never
    takes it off, so running DSH here poisoned every program built in the repo afterwards (MSYS2 could not
    start at all: `NtCreateDirectoryObject ... 0xC0000022`). The copy takes the stamp instead and is thrown away.
    """
    repo = temp_dir('bench-dsh-repo-')
    r = subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', ROOT, repo], capture_output=True, timeout=600)
    if r.returncode == 0 and os.path.isdir(os.path.join(repo, '.git')): return repo
    # No git, or it would not clone: copy the tree by hand, without build leftovers or programs.
    skip = {'.blood', 'dist', '__pycache__', '_b'}
    shutil.rmtree(repo, ignore_errors=True); os.makedirs(repo)
    def ignore(dirpath, names):
        out = []
        for n in names:
            if n in skip or n.endswith('.exe') or n.endswith('.moved') or '.moved-' in n: out.append(n)
            elif n == 'bloody' and os.path.basename(dirpath) == 'tools': out.append(n)
        return out
    shutil.copytree(ROOT, repo, ignore=ignore, dirs_exist_ok=True)
    return repo

def dsh(home, port, runs=3):
    binary = find_binary(('dsh', 'dsh.exe', 'dsh.cmd'),
                         (r'~/AppData/Local/Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd',))
    if not binary:
        out('DSH: skipped (not installed)'); return
    _argv, _extra = dsh_command(binary, '--version')
    ver = version_of(_argv, env={**os.environ, **_extra})
    out(f'DSH ({ver}) against the local mock LLM, median of {runs}:')
    base = temp_dir('bench-dsh-base-')
    repo = dsh_repo()
    try:
        argv0, extra0 = dsh_command(binary, 'bench', '--from-default-profile', 'headless', '--help')
        env0 = clean_env({'DSH_HOME': base, **extra0})
        r = subprocess.run(argv0, env=env0, cwd=repo,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        if r.returncode != 0 or not os.path.isdir(os.path.join(base, 'profiles', 'bench')):
            out('DSH: skipped (could not create a headless profile from the shipped template)')
            out('  ' + (r.stdout + r.stderr).decode('utf-8', 'replace')[-300:]); return
        plugin = home.dir.replace('\\', '/') + '/dsh/index.js'
        llm_patch = ('- id: llm-pi-ai\n  config:\n    providers:\n      bench:\n'
                     f'        baseURL: http://127.0.0.1:{port}/v1\n        apiKeyEnv: BENCH_API_KEY\n        api: openai-completions\n'
                     '        models:\n          - id: bench-model\n            name: Bench Model\n'
                     '            contextWindow: 128000\n            maxTokens: 8192\n            input: [text]\n'
                     '- id: agent-default-model\n  config:\n    provider: bench\n    model: bench-model\n')
        mcp_row = ('- insert:\n    - id: mcp-bloodsh\n      name: \'@deepseek-ai/dsh-mcp-client\'\n      config:\n'
                   '        serverName: bloodsh\n        transport: stdio\n'
                   f'        command: {home.exe.replace(chr(92), "/")}\n        args: []\n')
        shell_file = ('# bloodsh shell:start\n- insert:\n    - id: bloodsh-shell\n'
                      f'      name: "{plugin}"\n- id: pwsh-sandbox\n  disabled: true\n# bloodsh shell:end\n')
        cfgs = [
            ('No bloodsh (pwsh)', 'sequential', 'ps', False, False),
            ('bloodsh Shell plugin', 'sequential', 'bash', True, False),
            ('Shell + MCP (run_batch)', 'batch', 'bash', True, True),
        ]
        rows = []
        for label, mode, dialect, with_shell, with_mcp in cfgs:
            dshhome = temp_dir('bench-dsh-')
            try:
                shutil.copytree(os.path.join(base, 'profiles'), os.path.join(dshhome, 'profiles'))
                if with_shell:
                    with open(os.path.join(dshhome, 'cordis.patch.yml'), 'w', encoding='utf-8') as f: f.write(shell_file)
                patch = os.path.join(dshhome, 'bench-patch.yml')
                with open(patch, 'w', encoding='utf-8') as f: f.write(llm_patch + (mcp_row if with_mcp else ''))
                argv, extra = dsh_command(binary, '--profile', 'bench', '--patch', patch, '--json', PROMPT)
                env = clean_env({'DSH_HOME': dshhome, 'BENCH_API_KEY': 'bench', **extra})
                rows.append((label, run_harness('dsh:' + label, argv, env, mode, dialect=dialect, runs=runs, cwd=repo)))
            finally:
                remove(dshhome)
        print_harness(f'DSH ({ver})', rows)
    finally:
        remove(base); remove(repo)

# ---------------------------------------------------------------- Pi
def pi_command(binary, *a):
    """pi.CMD is a thin wrapper: node on pi-launcher.js beside it. Calling that directly avoids cmd /c
    quote-stripping mangling the prompt."""
    if binary.lower().endswith('.cmd'):
        launcher = os.path.join(os.path.dirname(binary), 'pi-launcher.js')
        if os.path.exists(launcher):
            node = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'pi-node', 'current', 'node.exe')
            return [node if os.path.exists(node) else 'node', launcher, *a], {}
    return [binary, *a], {}

def pi(home, port, runs=3):
    binary = find_binary(('pi', 'pi.cmd', 'pi.CMD'),
                         (r'~/.pi/agent/bin/pi.CMD', r'~/.pi/agent/bin/pi.cmd'))
    if not binary:
        out('Pi: skipped (not installed)'); return
    ver = version_of(pi_command(binary, '--version')[0])
    out(f'Pi ({ver}) against the local mock LLM, median of {runs}:')
    # (label, mock mode, shellPath, with MCP, MCP exposure) - no exposure is Pi's own default, codemode,
    # which is also what bloodsh-setup installs; direct is Pi's other way of offering MCP tools.
    cfgs = [
        ('No bloodsh', 'sequential', GIT_BASH, False, None),
        ('bloodsh Shell only', 'sequential', home.sh, False, None),
        ('Shell + MCP codemode (run_batch)', 'picode', home.sh, True, None),
        ('Shell + MCP direct (run x6)', 'single', home.sh, True, 'direct'),
        ('Shell + MCP direct (run_batch)', 'batch', home.sh, True, 'direct'),
    ]
    rows = []
    for label, mode, bashpath, with_mcp, exposure in cfgs:
        agentdir = temp_dir('bench-pi-')
        try:
            models = {'providers': {'bench': {'baseUrl': f'http://127.0.0.1:{port}/v1', 'api': 'openai-completions',
                                              'apiKey': 'bench',
                                              'models': [{'id': 'bench-model', 'name': 'Bench Model',
                                                        'contextWindow': 128000, 'maxTokens': 8192}]}}}
            with open(os.path.join(agentdir, 'models.json'), 'w', encoding='utf-8') as f: json.dump(models, f, indent=2)
            with open(os.path.join(agentdir, 'settings.json'), 'w', encoding='utf-8') as f:
                json.dump({'shellPath': bashpath}, f, indent=2)
            if with_mcp:
                srv = {'command': home.exe, 'args': [], 'env': mcp_env(home)}
                if exposure: srv['exposure'] = exposure
                with open(os.path.join(agentdir, 'mcp.json'), 'w', encoding='utf-8') as f:
                    json.dump({'mcpServers': {'bloodsh': srv}}, f, indent=2)
            env = clean_env({'PI_CODING_AGENT_DIR': agentdir})
            argv, extra = pi_command(binary, '--agent-dir', agentdir, '--provider', 'bench', '--model', 'bench-model',
                                     '--api-key', 'bench', '--print', '--no-session', PROMPT)
            rows.append((label, run_harness('pi:' + label, argv, {**env, **extra}, mode, runs=runs)))
        finally:
            remove(agentdir)
    print_harness(f'Pi ({ver})', rows)
# ---------------------------------------------------------------- main
def main():
    global VERBOSE
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--direct', action='store_true', help='only the direct engine matrix')
    ap.add_argument('--harnesses', action='store_true', help='only the harness benchmarks')
    ap.add_argument('--harness', action='append', choices=('opencode', 'claude', 'dsh', 'pi'), help='one harness of part B (repeatable)')
    ap.add_argument('--warm', action='store_true', help='keep OpenCode server warm across prompts (interactive per-tool-call timings)')
    ap.add_argument('--verbose', action='store_true')
    a = ap.parse_args()
    VERBOSE = a.verbose
    do_direct = a.direct or not (a.harnesses or a.harness)
    do_harness = a.harnesses or bool(a.harness) or not a.direct
    if a.direct and not (a.harnesses or a.harness): do_harness = False
    home = BenchHome()
    server = None
    try:
        if do_direct:
            direct(home)
        if do_harness:
            server = Server(('127.0.0.1', 0), Handler)
            port = server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()
            WATCH.start()
            try:
                which = a.harness or ['opencode', 'claude', 'dsh', 'pi']
                if 'opencode' in which:
                    if a.warm: opencode_warm(home, port)
                    else: opencode(home, port)
                if 'claude' in which: claude_code(home, port)
                if 'dsh' in which: dsh(home, port)
                if 'pi' in which: pi(home, port)
                print_summary()
            finally:
                WATCH.stop()
    finally:
        if server: server.shutdown(); server.server_close()
        home.close()
    out('bench done; _b cleaned up, bench daemon stopped, temp homes removed.')
    return 0

if __name__ == '__main__':
    sys.exit(main())