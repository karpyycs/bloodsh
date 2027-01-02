"""`bloodsh-sh.exe` must do what Git's `bash.exe` does, byte for byte, and leave nothing running.
Usage: python tests/shell_shim.py [part ...], or `not part ...` for all the others. Parts may run at the same time."""
import ctypes, json, os, re, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes as w
from mcp_client import Mcp, stats_rows, temp_dir
from watch_bash import Watch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SH, EXE = os.path.join(ROOT, 'bloodsh-sh.exe'), os.path.join(ROOT, 'bloodsh.exe')
GIT = os.environ.get('BLOODSH_GIT') or os.path.join(os.environ.get('ProgramW6432', r'C:\Program Files'), 'Git')
BASH = os.path.join(GIT, 'bin', 'bash.exe')
sys.stdout.reconfigure(encoding='utf-8')
bad, checks, NAME = [], [0], f'bloodsh-test-{os.getpid()}'
WORKERS = max(3, min(8, os.cpu_count() or 4))  # the waves in package.sh run several of these at once: do not fight over the cores
# A SHELL naming bloodsh itself (the shell a bloodsh-configured harness runs us under) is not inherited: Git Bash
# keeps it verbatim and we do not, so every environment dump would differ by construction.
BASE = {**{k: v for k, v in os.environ.items() if not k.startswith('BLOODSH') and not (k == 'SHELL' and 'bloodsh' in v.lower())}, 'BLOODSH_PIPE': NAME, 'BLOODSH_IDLE_MS': '60000', 'BLOODSH_STATS': 'off', 'BLOODSH_REFUSED_LOG': 'off'}
def check(name, ok, seen=''):
    checks[0] += 1
    if not ok: bad.append(name); print('FAIL', name, repr(seen)[:900], flush=True)
def run(exe, args, env={}, cwd=None, data=None, merged=False, t=60, base=None):
    """`args` is the command line after the program: a list, or text as it is."""
    line = f'"{exe}" {args}' if isinstance(args, str) else [exe, *args]
    # The Git-parity sections below run both shells with BLOODSH_MSYS_ARGV=1, the reading Git Bash itself
    # gets (and the same variable in both environments, so full env dumps compare); the tests of the default
    # Windows reading (win_argv) pass '0' explicitly for our shell alone.
    if exe in (SH, EXE, BASH): env = {'BLOODSH_MSYS_ARGV': '1', **env}
    p = subprocess.run(line, env={**(base or BASE), **env}, cwd=cwd or d, timeout=t, stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merged else subprocess.PIPE, **({'input': data} if data is not None else {'stdin': subprocess.DEVNULL}))
    return p.returncode, p.stdout, p.stderr
def bash_run(args, **k):
    # The reference leg only: Git Bash occasionally dies in MSYS2 teardown under load with a crash code
    # above 255 (2816 = SIGSEGV), which is never a real exit status. Two more tries before it counts.
    r = run(BASH, args, **k)
    for _ in range(2):
        if r[0] <= 255: break
        r = run(BASH, args, **k)
    return r
def same(args, exe=SH, **k):
    # Byte-for-byte parity with Git Bash is the exact mode: quick is on by default now, so ask for '0' unless a case says otherwise.
    if 'BLOODSH_QUICK' not in k.get('env', {}): k['env'] = {'BLOODSH_QUICK': '0', **k.get('env', {})}
    a, b = bash_run(args, **k), run(exe, args, **k)
    # Git Bash itself has two answers here: `python` may or may not be done before the pipe is closed. Ours must be one of them.
    for _ in range(40 if 'python say.py | nosuch' in str(args) else 0):
        if a == b: break
        a = bash_run(args, **k)
    if 'time true' in str(args):
        a, b = ((r[0], r[1], re.sub(rb'(?m)^(real|user|sys)\t\d+m[\d.]+s$', rb'\1\tTIME', r[2]) if r[2] is not None else None) for r in (a, b))
    check(f'{args!r} {({x: y for x, y in k.items() if x != "data"})}'[:300], a == b, (a, b))

K, A = ctypes.WinDLL('kernel32', use_last_error=True), ctypes.WinDLL('advapi32')
K.CreateFileW.restype = K.OpenProcess.restype = w.HANDLE
K.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
K.GetNamedPipeServerProcessId.argtypes = [w.HANDLE, w.LPVOID]; K.CloseHandle.argtypes = [w.HANDLE]; K.GetProcessHandleCount.argtypes = [w.HANDLE, w.LPVOID]
def with_pipe(name, use):
    for _ in range(50):
        h = K.CreateFileW('\\\\.\\pipe\\' + name, 0xC0000000, 0, None, 3, 0, None)
        if h != w.HANDLE(-1).value: break
        if ctypes.get_last_error() != 231: return None
        time.sleep(.02)
    else: return None
    try: return use(h)
    finally: K.CloseHandle(h)
def host(name=NAME):
    """The process that answers on this pipe."""
    n = w.DWORD()
    return with_pipe(name, lambda h: K.GetNamedPipeServerProcessId(h, ctypes.byref(n)) and n.value)
def handles(pid):
    h, n = K.OpenProcess(0x1000, False, pid), w.DWORD()
    K.GetProcessHandleCount(h, ctypes.byref(n)); K.CloseHandle(h)
    return n.value
def processes():
    o = subprocess.run(['powershell', '-NoProfile', '-Command', '[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process | select ProcessId,ParentProcessId,Name,CommandLine | ConvertTo-Json -Compress'], capture_output=True).stdout
    return {p['ProcessId']: p for p in json.loads(o)}
def gone(pid, t=10):
    end = time.time() + t
    while time.time() < end:
        h = K.OpenProcess(0x100000, False, pid)
        if not h: return True
        over = K.WaitForSingleObject(w.HANDLE(h), 100) == 0; K.CloseHandle(h)
        if over: return True
    return False
def stop_host(name=NAME):
    pid = host(name)
    if pid: subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True); gone(pid)

def put(p, b):
    p = os.path.join(d, p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)

def answers():
    """The same answer, whoever gives it: bloodsh itself, a Bash that waits, or a new one."""
    C = [f'exit {n}' for n in (0, 1, 2, 7, 127, 255, 256)] + [f'python -c "import sys; sys.exit({n})"' for n in (0, 1, 7, 127, 255)] + [f'(exit {n})' for n in (3, 200)]
    C += ['echo out; echo err >&2', 'echo err >&2; exit 3', 'ls nope', 'ls a.txt nope', 'cat nope a.txt', 'cat nope; echo $?', 'nosuch', 'nosuch; echo $?', 'nosuch 2>/dev/null', 'nosuch 2>&1', 'echo a >&2 | cat', '{ echo a; echo b >&2; } 2>&1',
          'grep foo nope a.txt', 'grep -q foo a.txt; echo $?', 'echo a; nosuch; echo b', 'python say.py', 'python say.py 2>&1', 'python say.py 2>/dev/null', 'python say.py >&2', 'python say.py >/dev/null', 'cd src && python ../say.py 2>&1', 'git nope 2>&1', 'git nope', 'python say.py | cat', 'python say.py | nosuch', 'for i in 1 2; do echo $i; echo e$i >&2; done', 'x=$(python say.py); echo "[$x]"',
          'if', 'echo "a', 'case x in [[.x.]]) echo ok;; esac', 'case x in [[.x.]])', 'x=(1 2 3); echo ${x[1]} ${#x[@]}', 'echo $((3*7))', 'set -e; false; echo no', 'set -u; echo $nosuch', 'trap "echo bye" EXIT; echo hi', 'trap "echo bye >&2; exit 9" EXIT', 'kill -9 $$', 'kill -TERM $$']
    C += ['ls', 'ls -la', 'ls -l src', 'ls | head -2', 'grep -rn foo .', 'grep -rn foo src', 'grep -rc foo .', 'grep -rl foo .', 'grep -rn nothing-here .', 'grep -n foo a.txt | head -1', 'grep foo bin.dat', 'grep -c foo *.txt', "awk '{print $1}' a.txt | sort | uniq -c", "awk 'END{print NR}' a.txt",
          "awk -F, '{s+=$2} END{print s}' n.csv", "sed -n '2,3p' a.txt", "sed 's/foo/X/g' a.txt", "sed 's/a/b/' crlf.txt", 'find . -type f | sort', 'find . -name "*.py" | xargs wc -l', "find . -name '*.py' -print0 | xargs -0 grep -n foo", 'find . -type f | xargs -n1 basename | sort',
          'python loop.py 2>/dev/null | head -2', 'python loop.py 2>/dev/null | head -2; echo ${PIPESTATUS[1]}', 'yes | head -3', 'cat crlf.txt', 'cat crlf.txt | wc -c', 'cat bin.dat', 'cat bin.dat | od -c | head -3', 'printf "a\\0b"', 'printf "no end"', 'printf "\\xff\\xfe"', 'cat bad.txt', 'cat uni.txt',
          'echo "caf\u00e9 \u65e5\u672c \U0001f600"', 'echo caf\u00e9 | wc -c', 'cat "sp ace/f g.txt"', 'cd "sp ace" && pwd && ls', 'cat a.txt a.txt a.txt a.txt', 'head -c 5 a.txt', 'tail -1 a.txt', 'wc -l *.txt', 'sort -r a.txt', 'git --version', 'python --version', 'basename "$PWD"', 'pwd', 'type ls', 'command -v ls',
          'cat <<EOF\na $((1+1))\nEOF', "cat <<'EOF'\n$x `y`\nEOF", 'echo one\necho two\nnosuch\necho three', 'f() { echo "<$1>"; }; f a; f "b c"', 'echo a \\\n  b', 'echo "a\tb"', "echo 'single \"double\" single'", 'echo "\\"q\\" \\\\ \\$x"', 'echo a\\\\b', "echo 'C:\\a\\b'", 'echo C:\\\\x', 'echo {1..5}', 'echo *', 'echo $0', 'echo $#',
          'echo $-', 'echo $SHELL', 'echo "$MSYSTEM $EXEPATH $PLINK_PROTOCOL"', 'shopt | grep -c on', 'ulimit -n', 'umask', 'echo ${BASH_VERSION%%(*}', '[ -t 0 ] || echo no; [ -t 1 ] || echo no', 'sleep 0.1; echo late', 'sleep 0.1 & wait; echo done', 'time true 2>/dev/null', 'echo x > /dev/null', 'echo x > /dev/stderr', 'echo x | tee /dev/stderr',
          'bash -c "echo in; exit 4"', 'sh -c "echo in >&2"', 'eval "echo hi"', 'exec python say.py', 'printf "%s\\n" "$@"', 'cmd //c echo hi', 'echo "100%" && echo "%PATH%"', 'python -c "import sys; print(sys.argv)" "a b" "c\\"d" \'e\'', 'head -c 300000 /dev/zero | wc -c', 'python -c "print(\'x\' * 300000)"', 'python -c "import sys; sys.stderr.write(\'y\' * 200000)"',
          'cat uni.txt | tr a-z A-Z', 'test -f a.txt && echo yes', '[[ a == a ]] && echo eq', 'ls -d */', 'du -s nope', 'true && false || echo or', '! true; echo $?', 'echo a; echo b >&2; echo c; echo d >&2', 'mkdir nope/x', 'rm nope', 'date +%Y']
    with ThreadPoolExecutor(WORKERS) as ex: list(ex.map(lambda c: same(['-c', c]), C))
    # In one stream the order counts too.
    with ThreadPoolExecutor(WORKERS) as ex: list(ex.map(lambda c: same(['-c', c], merged=True), ['echo a; echo b >&2; echo c; echo d >&2', 'cat nope a.txt nope', 'ls nope a.txt', 'nosuch; echo b', 'case x in [[.x.]]) echo a; echo b >&2; echo c;; esac', 'echo a; ls nope; echo b; exit 5']))
    # Several folders in one merged stream: the folder with only text lines must not lose them to the folder with the binary file after it (or before it).
    put('mixtext/a.txt', b'foo text\n'); put('mixbin/bin.dat', b'foo\x00bar\n')
    for c in ('grep -rn foo mixtext mixbin 2>&1', 'grep -rn foo mixbin mixtext 2>&1'): same(['-c', c], merged=True)
    for cwd in (os.path.join(d, 'sp ace'), os.path.join(d, 'src'), os.path.join(d, 'caf\u00e9'), 'C:\\', os.environ['WINDIR']): same(['-c', 'pwd; ls | head -3'], cwd=cwd); same(['-c', 'case x in [[.x.]]) pwd;; esac'], cwd=cwd)
    # Files that change. Both sides start from the same.
    for c in ('echo a > new; echo b >> new; cat new', 'mkdir -p p/q && touch p/q/x && ls -R p', 'cp a.txt new && sed -i s/foo/bar/ new && cat new', 'echo a > new; nosuch; cat new', 'echo a > new\nnosuch\ncat new', 'mkdir x1; cd x1; echo y > z; python -c "print(open(\'z\').read())"', 'cat nope > new; cat new', 'cat nope 2> new; cat new', 'python say.py 2> new', 'python say.py 2>> a.txt', 'python say.py > new 2>&1', 'cd src 2> new && python ../say.py', 'rm -rf src/deep; find src'):
        got = []
        for exe in (BASH, SH):
            t = os.path.join(top, 'files'); shutil.rmtree(t, ignore_errors=True); shutil.copytree(d, t)
            r = run(exe, ['-c', c], cwd=t)
            got.append((r, sorted((os.path.relpath(os.path.join(a, f), t), open(os.path.join(a, f), 'rb').read()) for a, _, fs in os.walk(t) for f in fs)))
        check(c, got[0] == got[1], [g[0] for g in got])

# What Windows itself needs, and made-up ones: a test that fails shows nothing of who runs it.
PLAIN = {**{k: v for k, v in BASE.items() if k.upper() in ('SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMFILES', 'PROGRAMW6432', 'PROGRAMDATA', 'TEMP', 'TMP', 'PATH', 'PATHEXT', 'COMSPEC') or k.startswith('BLOODSH')}, 'ZED': '1', 'abc': 'two words', 'A_B': 'x;y'}
def twins(cases, native=(), env={}, workers=None):
    workers = workers or WORKERS
    """Each case is (args, files, input): Git Bash and we run it in a fresh folder of the same name. With the number of a
    case in `native`, no Bash may take part in it."""
    def one(x):
        i, (args, files, data) = x; got = []; clean = lambda b: b.replace(TOOLS, b'')
        def go(exe, more):
            t = os.path.join(top, 'twins', str(i)); shutil.rmtree(t, ignore_errors=True)
            for p, b in {**KIT, **files}.items(): p = os.path.join(t, 'w', p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b if isinstance(b, bytes) else b.encode())
            return run(exe, args, env={**env, **more}, cwd=os.path.join(t, 'w'), data=data, base=PLAIN), t
        for exe, more, only_leg in ((BASH, {} if 'BLOODSH_QUICK' in env else {'BLOODSH_QUICK': '0'}, False), (SH, {} if 'BLOODSH_QUICK' in env else {'BLOODSH_QUICK': '0'}, False), (SH, {'BLOODSH_QUICK': 'only'}, True)):
            if only_leg and i not in native: continue
            r, t = go(exe, more)
            # The BASH leg only, against its MSYS2 teardown crashes (see bash_run): two more fresh tries, never the SH legs.
            if exe is BASH:
                for _ in range(2):
                    if r[0] <= 255: break
                    r, t = go(exe, more)
            got.append(((r[0], clean(r[1]), clean(r[2])), sorted((os.path.relpath(os.path.join(a, f), t), open(os.path.join(a, f), 'rb').read()) for a, _, fs in os.walk(t) for f in fs)))
        check(f'{args!r}'[:300], got[0] == got[1], [g[0] for g in got] + [f for f in got[1][1] if f not in got[0][1]])
        if len(got) > 2: check(f'without Bash: {args!r}'[:300], got[0] == got[2], [g[0] for g in got])
    with ThreadPoolExecutor(workers) as ex: list(ex.map(one, enumerate(cases)))
TOOLS = (':' + '/' + ROOT[0].lower() + ROOT[2:].replace('\\', '/') + '/tools').encode()
KIT = {'a.txt': 'one\ntwo\nthree\n', 'b.txt': 'foo bar\nfoo\n', 'src/m.py': 'import os\nprint("m")\n', 'say.py': 'import sys\nprint("args", sys.argv[1:])\nprint("err", file=sys.stderr, flush=True)\n', 'code.py': 'import sys\nprint("c")\nsys.exit(int(sys.argv[1]))\n',
       'in.py': 'import sys\nd = sys.stdin.read()\nprint(len(d), repr(d[:60]))\n', 'loop.py': 'import os, sys\ni = 0\ntry:\n    while True: print("line", i); i += 1\nexcept OSError: os._exit(3)\n', 'lib.sh': 'libf() { echo "lib $1 $#"; }\necho "in $# $0"\n'}
def cases_of(name): return [c.rstrip('\n') for c in open(os.path.join(ROOT, 'tests', name), encoding='utf-8').read().split('\n%%\n')]

def inner():
    """`eval`, `source`, `pwd -P`, `>|`, `hash`, `alias`, `export PATH=`, and loops that write."""
    twins([(['-c', c], {}, None) for c in cases_of('inner.txt') + cases_of('compound.txt')])
    # A folder that is a link to another.
    subprocess.run(['cmd', '/c', 'mklink', '/J', os.path.join(d, 'jn'), os.path.join(d, 'src')], capture_output=True)
    for c in ('pwd; pwd -P; pwd -L; pwd -W; pwd -PW', 'cd deep; pwd -P', 'pwd -P >| ../cwd; cat ../cwd'): same(['-c', c], cwd=os.path.join(d, 'jn'))
    os.rmdir(os.path.join(d, 'jn'))
    # The temporary files are `/tmp`, unless they were named in full.
    far = '/' + d[0].lower() + d[2:].replace('\\', '/')
    for c in (f'cd {far}/src; pwd; echo $PWD; pwd -P; cd deep; pwd; cd -; cd ../..; pwd; echo $OLDPWD', f'cd {far}; pwd >| cwd2; cat cwd2; rm cwd2; python -c "import os; print(os.getcwd(), os.environ[\'PWD\'])"', f'cd "{d}/src" && pwd && cd /tmp && pwd && cd - && pwd',
              f'cd -P {far}/src && pwd && cd .. && pwd', f'cd src; cd {far}; cd -; pwd; cd -', f'cd {far}/src; a=(1 2); pwd; echo ${{a[1]}} $OLDPWD; cd -', f'cd {far}/src; echo a > z1; pwd; rm z1; a=(1); pwd', 'cd ..; pwd; cd ..; pwd', 'cd ../..; pwd', 'cd ../../..; pwd; echo $PWD', f'cd {far}/../..; pwd', 'cd; pwd; cd -', f'(cd {far}; pwd); pwd', f'f() {{ cd {far}/src; pwd; }}; f; pwd'): same(['-c', c])

# Where Bash still takes over in `native.txt`.
NOT_YET = re.compile(r"c=nosuch|<<E \\\n|xe9|FUNCNAME|export a;|:x:|\x01|echo \$\(python say.py 1")
# These `<(...)` may run only once, or say something: Bash has them unless it may never start.
STRICT_ONLY = re.compile(r'<\((nosuch|python|cat <\(|echo a >&2)')
NEAR = {'inc.sh': 'echo x\nnosuch\n', 'crlf.txt': 'a\r\nb\r\n', 'crlf.py': 'import sys\nsys.stdout.buffer.write(b"a\\r\\nb\\r\\n")\n', 'count.py': 'open("runs.txt", "a").write("x")\nprint("k")\n'}
def natively():
    """What needed Bash once: complaints of Bash and its tools, `$SHELL`, `sleep`, `\\u`, programs in `$(...)`, arrays. None may start for them."""
    C = [(['-c', c], NEAR, None) for c in cases_of('native.txt')]; N = [i for i, c in enumerate(C) if not NOT_YET.search(c[0][1]) or 'nosuch 2>&1' in c[0][1] or 'cd nope 2>&1' in c[0][1]]
    twins(C, [i for i in N if not STRICT_ONLY.search(C[i][0][1])])
    # Without Bash at all it is the same. Bash reads a `\n` in quotes of `$(...)` its own way there.
    twins([C[i] for i in N if not re.search(r'\$\([^)]*\n', C[i][0][1])], env={'BLOODSH_NOBASH': '1'})
    for l in ('C.UTF-8', 'en_US.UTF-8', 'C'):
        for c in ("printf '\\u00e9\\u20ac\\U0001F600'", "printf '\\u00e9' | od -c"): same(['-c', c], env={'LANG': l})
    # What comes before a `sleep` shows at once, and it ends with its caller.
    for c in ('echo a; sleep 3; echo b', 'for i in 1 2; do echo a; sleep 3; done', 'f() { echo a; sleep 3; }; f'):
        for e in ({}, {'BLOODSH_NOBASH': '1'}):
            t = time.time(); p = subprocess.Popen([SH, '-c', c], cwd=d, env={**BASE, **e}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE); a = p.stdout.readline(); first = time.time() - t; p.kill(); p.wait(); p.stdout.close()
            check(f'shows before the sleep: {c} {e}', a == b'a\n' and first < 2, (a, first))
    # Variables for bloodsh itself are read like any other, and nobody but the caller sets them.
    for e in ({}, {'BLOODSH_QUICK': '1'}, {'BLOODSH_QUICK': ''}, {'BLOODSH_COMPACT': '0', 'BLOODSH_NOBASH': '1'}, {'BLOODSH_REFUSED_LOG': 'off', 'BLOODSH_STATS': 'C:\\a b\\none\\s.txt'}, {'bloodsh_x': 'low'}):
        for c in ('echo "$BLOODSH_STATS"', 'echo "${BLOODSH_QUICK:-unset} ${BLOODSH_QUICK-none} [$BLOODSH_NOBASH] ${BLOODSH_COMPACT:-unset} $BLOODSH_REFUSED_LOG"', 'set -u; echo "$BLOODSH_QUICK"', 'echo "$bloodsh_x"', "printenv BLOODSH_STATS; python -c \"import os; print(os.environ.get('BLOODSH_QUICK'))\""):
            a, b = run(BASH, ['-c', c], env=e), run(SH, ['--strict-nobash', '-c', c], env={'BLOODSH_NOBASH': '1', **e} if 'NOBASH' not in c else e); check(f'reads its own variables: {c} {e}', a == b, (a, b))
    r = run(SH, ['--strict-nobash', '-c', 'BLOODSH_STATS=x; echo $BLOODSH_STATS']); check('does not set its own variables', r[0] == 199 and b'a change of BLOODSH_STATS' in r[2], r)

def quotes():
    """Names in quotes, which depend on the language: for `mkdir` and `find`, not for `rm` and `ls`. No Bash starts for them."""
    C = ['mkdir nope/x', 'mkdir a.txt', 'mkdir "a b/c" nope/x', 'mkdir "it\'s/x"', 'mkdir nope/x 2>&1', 'rm nope', 'rm "it\'s"', 'rm src', 'ls nope', 'ls "a b"', 'ls *.zz', 'find nope', 'find nope -name x', 'timeout 1 nosuch', 'cat nope; head -1 nope; cp nope x']
    L = [{}] + [{'LANG': l} for l in ('C', 'en_US.UTF-8', 'en_US.utf8', 'C.UTF-8', 'en_US.ISO-8859-1', 'de_DE.UTF-8')] + [{'LANG': 'en_US.UTF-8', 'LC_ALL': 'C'}, {'LANG': 'C', 'LC_CTYPE': 'en_US.UTF-8'}]
    J = [(e, c) for e in L for c in C if not ('timeout' in c and e.get('LANG') in ('en_US.ISO-8859-1', 'de_DE.UTF-8'))]; base = {k: v for k, v in BASE.items() if k != 'LANG' and not k.startswith('LC_')}
    with ThreadPoolExecutor(WORKERS) as ex:
        want = list(ex.map(lambda j: run(BASH, ['-c', j[1]], env=j[0], base=base), J)); stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
        with Watch(os.getpid(), host()) as seen:
            for (e, c), a, b in zip(J, want, ex.map(lambda j: run(SH, ['--strict-nobash', '-c', j[1]], env=j[0], base=base), J)): check(f'quotes: {c} {e}', a == b, (a, b))
    check('quotes: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    check('quotes: both kinds were there', any('\u2018nope/x\u2019'.encode() in r[2] for r in want) and any(b"'nope/x'" in r[2] for r in want))

def order():
    """`*` and `sort` go by the order of the language: `a A b B` in English, `A B a b` in C. No Bash starts for them."""
    at = os.path.join(d, 'order')
    for n in ('b.txt', 'A2.txt', 'a1.txt', 'B.txt', '_x.txt', 'c-d.txt', 'cd.txt', 'c.e.txt', 'Zed/B.py', 'Zed/a.py', 'aa/_m.py', 'aa/K.py', '\u00e9t\u00e9.txt', '\u00c4b.txt'): put('order/' + n, b'x foo\n')
    put('order/lines', 'b 2\nA 1\na 1\nB 10\n_x 3\n-y 3\n.z\n10\n9\na 1\nco-op\ncoop\n\u00e9 5\ne 5\nf 5\n\n'.encode()); put('order/bad', b'a \xff\nb\n'); put('order/words', 'caf\u00e9 foo\ncaf foo\n'.encode())
    C = ['echo *', 'echo */*.py', 'for f in *.txt; do echo "$f"; done', 'a=(*.txt); echo "${a[0]} ${a[1]}"', 'cat *.txt | wc -l', 'echo ??.txt', 'echo ?????.txt', 'echo ?b.txt', 'sort lines', 'sort -r lines', 'sort -u lines', 'sort -k2n lines', 'sort -k2,2 -k1,1r lines', 'sort -n lines', 'cat lines | sort | uniq -c', 'find . -name "*.py" | sort', 'sort -t- -k2 -u lines', 'grep -w caf words', 'grep -rw caf .', "grep -rl --include='?b.txt' foo .", "grep -rl --include='??b.txt' foo .", 'grep -wc caf words', 'ls']
    L = [{}] + [{'LANG': l} for l in ('C', 'en_US.UTF-8', 'en_GB.utf8', 'C.UTF-8', 'de_DE.UTF-8', 'sv_SE.UTF-8')] + [{'LANG': 'en_US.UTF-8', 'LC_ALL': 'C'}, {'LANG': 'en_US.UTF-8', 'LC_COLLATE': 'C'}, {'LC_COLLATE': 'en_US.UTF-8'}]
    J = [(e, c) for e in L for c in C] + [({'LANG': 'en_US.UTF-8'}, 'sort bad')]; base = {k: v for k, v in BASE.items() if k != 'LANG' and not k.startswith('LC_')}
    with ThreadPoolExecutor(WORKERS) as ex:
        want = list(ex.map(lambda j: run(BASH, ['-c', j[1]], env=j[0], base=base, cwd=at), J)); stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
        with Watch(os.getpid(), host()) as seen:
            for (e, c), a, b in zip(J, want, ex.map(lambda j: run(SH, ['--strict-nobash', '-c', j[1]], env=j[0], base=base, cwd=at), J)): check(f'order: {c} {e}', a == b, (a, b))
    check('order: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n)); check('order: the language made a difference', want[0][1] != want[2 * len(C)][1])
    # One that Git does not know either: no guess.
    r = run(SH, ['--strict-nobash', '-c', 'echo *'], env={'LANG': 'xx_YY.UTF-8'}, base=base, cwd=at); check('order: a language that is none', r[0] == 199 and b'in the order of this language' in r[2], r)
    shutil.rmtree(at)

def scripts():
    """`bash script.sh a b`"""
    A = '#!/bin/bash\necho "$0|$#|$1|$2|${10}|$*"\nfor a in "$@"; do echo "<$a>"; done\nshift; echo "$1 $#"\n'
    C = [(A,['s.sh','a','b c','','x$y','e','f','g','h','i','ten']),(A,['./s.sh']),(A,['s.sh','C:\\a b\\c','C:\\x\\y','a"b','é']),(A,['--','s.sh','q']),('echo hi',['s.sh']),('#!/usr/bin/env bash\n\nset -e\nmkdir out\nfor f in 1 2; do echo "$f$1" > out/$f; done\ncat out/*\nexit 4\n',['s.sh','z']),
    ('echo a > n\nnosuch "$1"\necho b >> n; echo $? $# $2\nshift; echo $1\n',['s.sh','p q','r']),('#!/bin/sh\nf() { echo "f$1 $#"; return 3; }\nf "$@"; echo $?\n',['s.sh','1','2']),('#!/usr/bin/python\necho x\n',['s.sh']),('#!/bin/bash -e\nfalse\necho x\n',['s.sh']),('arr=(1 2)\necho ${arr[1]} $0 $1\n',['s.sh','w']),('echo a\nif x\n',['s.sh']),('echo a\r\necho b\r\n',['s.sh']),('\ufeffecho a\n',['s.sh']),('',['s.sh']),('echo x',['nofile.sh']),('echo x',['src']),('echo x',['-x','s.sh']),('echo x $1',['-e','s.sh','1']),
    ('. ./lib.sh\nlibf "$1"\nsource ./lib.sh q; echo $#\n',['s.sh','1','2']),('python say.py "$@"\nexport V=1\npython -c "import os; print(os.environ[\'V\'], os.environ[\'SHLVL\'])"\n',['s.sh','a b','c']),('python code.py 7',['s.sh']),('cd src\npwd | sed "s/.*w/w/"; echo $0; ls\n',['s.sh']),('echo "${1:-none} ${2-un} $#"; set -- z y; echo $1 $#; shift 5; echo $?\n',['s.sh']),('while [ $# -gt 0 ]; do case "$1" in -a) echo A;; --name) shift; echo "n=$1";; *) echo "o=$1";; esac; shift; done\n',['s.sh','-a','--name','bob','rest']),('read x; echo "[$x]"; cat\n',['s.sh']),('return 3; echo no',['s.sh']),('mkdir q; rm nope; touch q/a; ls q; (exit 6)',['s.sh']),('trap "echo bye" EXIT; echo hi $1',['s.sh','1']),('echo hi > "$1"; cat < "$1" | tr a-z A-Z\n',['s.sh','o ut'])]
    N = [i for i, c in enumerate(C) if not re.search(r'nosuch|arr=|if x|\r|^\ufeff|^$|python\n|bash -e|read x|return 3; echo|rm nope|trap', c[0]) and c[1][0] in ('s.sh', './s.sh', '--')]
    twins([(a, {'s.sh': t}, b'l1\nl2\n' if 'read' in t else None) for t, a in C], N)
    # By its whole name, in every spelling, and one that is too long for us.
    put('full.sh', b'echo "$0 $1"; pwd\n'); put('long.sh', b'# ' + b'x' * 300000 + b'\necho long $1\n'); full = os.path.join(d, 'full.sh')
    for a in ([full, 'x'], [full.replace('\\', '/'), 'x'], ['/' + full[0].lower() + full[2:].replace('\\', '/'), 'x'], ['long.sh', '1'], ['../w/full.sh'], f'"{full}" "a b"  c', 'full.sh *.txt', "full.sh 'a b'", 'full.sh a\\b'): same(a)

def claude():
    """What Claude Code puts around each command."""
    put('snap.sh', open(os.path.join(ROOT, 'tests', 'snapshot.sh'), 'rb').read() + b'export PATH=' + run(BASH, ['-c', 'printf %q "$PATH"'], base=PLAIN)[1] + b'\n'); at = '/' + d[0].lower() + d[2:].replace('\\', '/') + '/snap.sh'
    def wrap(c):
        q = "'" + c.replace("'", "'\"'\"'") + "'"; more = '' if '<<' in c else ' < /dev/null'
        return "source " + at + " 2>/dev/null || true && export TEMP='C:\\Windows\\Temp' TMP='C:\\Windows\\Temp' && \\builtin shopt -u extglob failglob 2>/dev/null || true && { \\builtin unalias -- 'which'; \\builtin unset -f -- 'which'; } >/dev/null 2>&1 || true && _cc_keep=/c/Users && { eval " + q + more + "; } && { case ${PWD-} in /?|/?/*|//*) false;; esac && pwd -PW 2>/dev/null >| ../cwd || pwd -P >| ../cwd; }"
    C = ['echo hi','ls -la','pwd','cd src && ls','grep -rn foo .','git status 2>&1 | head -3','cat a.txt | wc -l','python say.py x','python code.py 3','echo a > n1; for i in 1 2; do echo $i >> n1; done; cat n1',"cat <<'EOF'\nhi $x\nEOF",'which python | wc -l','find . -name "*.py" | xargs wc -l','nosuch_cmd x','ls nope','pkill nosuchthing','date +%Y','mkdir q && cd q && touch z && ls -a','python loop.py | head -2','env | grep ^TEMP','awk "{print NR}" a.txt','sed -n 2p a.txt','echo "it\'s"','exit 3','false','x=1; echo $x','test -f a.txt && echo y || echo n', 'git log --oneline -1 2>&1 | wc -l','for f in *.txt; do echo "$f"; done']
    twins([(['-c', wrap(c)], {}, None) for c in C], [i for i, c in enumerate(C) if not re.search('nosuch|pkill|^env|git', c)])
    # A PWD in Windows spelling, as a program started by bloodsh hands on to Claude Code: Bash keeps that
    # spelling as its logical folder, and the wrapper (`case ${PWD-} ... pwd -PW`) takes it without Bash.
    win = d.replace('/', '\\')
    for c in ('ls -l a.txt', 'pwd', 'echo $PWD', 'env | grep ^PWD$', 'pwd -PW >| cwdfile; cat cwdfile'):
        same(['-c', wrap(c)], env={'PWD': win})
    e_named = {'PWD': win, 'BLOODSH_QUICK': 'only'}
    stop_host(); run(SH, ['-c', 'echo'], env=e_named)
    with Watch(os.getpid(), host()) as seen:
        r = run(SH, ['-c', wrap('ls -la')], env=e_named)
    check('claude: a named PWD needs no Bash', not seen.seen and seen.n > 5 and r[0] == 0, (seen.seen, seen.n, r[0], r[2][:200]))
    same(['-c', '-l', 'echo hi'])
    # What it does when it has no snapshot, first with another folder to go to. `-l` makes that Bash's, unless there may be none.
    P = '${BASH_VERSINFO+false}${ZSH_VERSION+false} || { \\builtin [ "$PWD" = "${__CLAUDE_CC_RETURN_TO-}" ] || \\builtin [ ! -d "${__CLAUDE_CC_RETURN_TO-}" ] || \\builtin cd -P -- "$__CLAUDE_CC_RETURN_TO" >/dev/null || \\builtin exit 126; \\builtin unset -v __CLAUDE_CC_RETURN_TO; }; '
    for to in ({}, {'__CLAUDE_CC_RETURN_TO': '/' + d[0].lower() + d[2:].replace('\\', '/') + '/src'}):
        for c in ('pwd', 'ls | head -3', 'python -c "import os; print([k for k in os.environ if k.startswith(\'__CL\')])"'):
            w2 = P + wrap(c).split('|| true && ', 1)[1]; a, b = run(BASH, ['-c', w2], env=to, base=PLAIN), run(SH, ['--strict-nobash', '-c', '-l', w2], env=to, base=PLAIN); check(f'without a snapshot: {c} {to}', a == b, (a, b))
    # With input that nobody asks for, one that waits may take it.
    twins([(['-c', wrap(c)], {}, b'input\n') for c in ('a=(1 2); echo ${a[1]}', 'echo hi', 'cat', 'case x in [[.x.]]) echo b;; esac')])

def strict():
    """`--strict-nobash`: what works is the same as ever, the rest is an error that names its cause, and no Bash starts."""
    put('s.sh', b'echo "$0 $1 $#"\nfalse\necho z\n'); put('both.sh', b'echo out; echo err >&2\n'); put('py.sh', b'#!/usr/bin/python\nprint(1)\n'); put('tool.cmd', b'@echo off\r\necho "%1|%2|%3|%4|%5"\r\nexit /b 3\r\n'); put('sp ace/tool.cmd', b'@echo off\r\necho "%1|%2|%3|%4|%5"\r\nexit /b 3\r\n'); put('env.py', b'import os, sys\nprint([os.environ.get(k) for k in sys.argv[1:]])\n'); put('crlf.sh', b'echo one\r\necho two\r\nx=5\r\necho "x=$x"\r\n'); put('crlf-lib.sh', b'echo in-lib\r\n'); put('tool', b'#!/bin/sh\necho sh\n'); put('in.py', KIT['in.py'].encode()); put('prog.exe', b'MZ fake'); put('plainfile', b'plain\n'); put('scripty', b'#!/bin/sh\necho sh\n'); put('dsh.cmd', b'@echo off\r\n'); put('sp ace (x86)/winhttp.h', b'#define WINHTTP_PROTOCOL_FLAG_HTTP2 0x00000002\n// WINHTTP_PROTOCOL_FLAG_HTTP2 mentioned again\n')
    shutil.copy(sys.executable, os.path.join(d, 'prog.exe'))  # a real program for the PATH twins below
    put('pytool', b"#!/usr/bin/env python\nimport sys; print('pytool', sys.argv[1:])\n")  # a `#!` program found by PATH, not a shell script
    FLAG, END = '--strict-nobash', b' (set BLOODSH_NOBASH=0 to allow Git Bash)\n'
    NPM = ('npm ls -g --depth=0', 'npm ls -g --depth=0 2>/dev/null | grep -i claude; echo rc=$?')
    TIME = ('time true', 'time -p true', 'time sleep 0.02')
    REDIR = ('> none.txt; echo rc=$?', '< missing.txt; echo rc=$?', '> /nope/x.txt; echo rc=$?', '2> err.txt; echo rc=$?', '< missing.txt 2>/dev/null; echo rc=$?', '2>/dev/null < missing.txt; echo rc=$?')
    OK = [(['-c', c], None) for c in ('echo hi', 'grep -rn foo src', 'cat a.txt | sort | head -2', 'pwd -P', 'eval "echo hi"', 'f() { echo "<$1>"; }; f a', 'for i in 1 2; do echo $i; done', 'python say.py', 'python say.py 2>&1 | tail -1',
          "python -c 'import sys; sys.exit(7)'", 'set -e; false; echo no', 'exit 3', 'ls nope', 'nosuch', 'nosuch | cat; echo $?', 'set -o pipefail; nosuch | cat; echo $?', 'nosuch 2>/dev/null | grep x; echo $?', 'env -u ZEDX ZEDY=1 BAZQ= python env.py ZEDX ZEDY BAZQ', 'env --unset=ZEDX python env.py ZEDX', 'env --unset ZEDX python env.py ZEDX', 'env -uZEDX python env.py ZEDX',
          'env ZEDY=bar bash -c "python env.py ZEDY"', 'for i in 1 2; do env ZEDY=$i python env.py ZEDY; done', 'env ZEDY=1 nosuch; echo rc=$?',
          'timeout 5 env ZEDY=1 cat a.txt; echo rc=$?', 'env ZEDY=1 timeout 5 cat a.txt; echo rc=$?', 'x=$(env ZEDY=bar python env.py ZEDY); echo "[$x]"',
          'env -i', 'env -i ZZZ=1 AAA=2', 'export ZEDX=orig; env -u ZEDX | grep -c "^ZEDX="', 'export ZEDX=orig; env ZEDX=new | grep "^ZEDX="', 'env BAZQ= | grep "^BAZQ="', 'set -x; echo a', 'set -x; x=5; echo $x', 'getopts ab: o -a; echo "rc=$? $o $OPTIND"', 'getopts :ab: o -x; echo "rc=$? $o [$OPTARG]"', 'python say.py | while read -r l; do echo "<$l>"; done',
          'type ls echo if; echo rc=$?', 'type nosuch; echo rc=$?', 'type -t ls echo if nosuch; echo rc=$?', 'type -p echo; echo rc=$?', 'type -P echo; echo rc=$?', 'printf --; echo rc=$?',
          'a=(1 2 3); echo ${a[@]/2/X}', 'set -u; a=(1); echo ${a[5]}', '((echo a); echo b)', 'a=hi; x=$a[0]; echo $x', 'echo a.txt | xargs sh -c "echo hi"',
          "find src -name '*.py' -exec sh -c 'echo hi' \\;", 'echo "[$BASH_SOURCE]"', 'printf "a\\nb\\n" | { mapfile -t arr; echo "${arr[1]}"; }', 'f() { echo hi; }; type f', 'source ./crlf-lib.sh', 'cd nope', 'rm nope', 'grep -c a nope', 'echo $SHELL', 'sleep 0.1; echo a', 'git --version', "find src -name '*.py' -exec cat {} \\;", 'echo "caf\u00e9"')]
    OK += [(['-c', c], b'b\na\nab\n') for c in ('cat', 'wc -l', 'read x; echo "[$x]"; cat', 'wc -l; echo done', 'grep a | head -1', 'while read l; do echo "<$l>"; done', 'python in.py', 'cat | python in.py', 'python in.py; echo k', 'sort; echo k')]
    OK += [(['-c', 'cat | wc -c'], b'x' * 3000000), (['-e', '-c', 'echo a; false; echo no'], None), (['-ec', 'false; echo no'], None), (['-l', '-c', 'echo a'], None), (['-c', '-l', 'echo a; echo b'], None), (['-c', '-e', 'false; echo no'], None), (['-c', '--', 'echo a b'], None), (['-c', 'echo $0 $1 $#', 'nm', 'a b', 'c'], None), (['s.sh', 'a', 'b c'], None), (['-e', 's.sh', 'q'], None), (['crlf.sh'], None)]
    OK += [(['-c', c], None) for c in ('declare -A m=([a]=2); echo ${m[a]}', 'trap "echo bye" EXIT; echo hi', './s.sh', './s.sh arg', './tool "a&b"', './both.sh 2>&1')]
    # Reading `$PATH` and the Windows variables Bash starts with, `SHELL` set or exported, a missing program by
    # its path (also in a pipeline), `ls` forms ours declines, and `exec`.
    OK += [(['-c', c], None) for c in ('echo "$PATH" | tr \':\' \'\\n\' | head -3', 'echo "$LOCALAPPDATA"', 'echo "$USERPROFILE"', 'echo "$APPDATA"', 'echo "$TEMP"', 'echo "$WINDIR"',
          'export SHELL=/usr/bin/bash; echo "$SHELL"', 'SHELL=/custom/x python env.py SHELL', 'export SHELL=/custom/x; python env.py SHELL',
          '/c/no_such_dir_xyz/blood; echo $?', './no_such_prog_xyz; echo $?', '/c/no_such_dir_xyz/blood | cat; echo $?',
          'ls -la a.txt nope 2>/dev/null | head',
          'exec echo hi; echo never', "exec python -c \"import sys; print('ok'); sys.exit(4)\"", "trap 'echo bye' EXIT; exec echo hi", 'export FOO=1; exec python env.py FOO', 'exec -- echo hi', 'exec nosuch_xyz; echo never', 'exec ./s.sh; echo never',
          'echo "$COMSPEC"', 'echo "$PROGRAMFILES"', 'echo "$PROGRAMDATA"', 'echo "$SYSTEMROOT"',
          'ls -lt nope; echo $?', 'ls -la a.txt nope; echo $?')]
    # A `<` from a file that is not there: Bash's complaint and 1, and the command does not run.
    OK += [(['-c', c], None) for c in ('tr a b < nope; echo $?', 'cat < nope; echo $?', 'wc -l < nope; echo $?', 'grep foo < nope; echo $?', 'python in.py < nope; echo $?', 'tr a b < nope 2>/dev/null; echo $?', 'tr a b 2>/dev/null < nope; echo $?', 'echo hi | cat < nope; echo $?', 'cat < nope | wc -l; echo $?')]
    # `grep` forms ours declines (context, `-P`) and speaking programs (`whoami` there included) keep
    # Git's own words and exit code here, with no Bash in between: `2>&1` puts the matches before the
    # file that is not there, as Git's grep writes them.
    OK += [(['-c', c], None) for c in ('grep -A2 foo a.txt', 'grep -B1 -A1 bar a.txt', 'grep -A2 foo nope; echo $?', 'grep -A2 foo a.txt nope 2>&1; echo $?', "grep -P 'foo' a.txt",
          'whoami', 'whoami /groups; echo $?', 'whoami /groups | grep -i x; echo $?',
          'date --badflag; echo $?', 'sort --badflag a.txt; echo $?', 'tail --badflag a.txt; echo $?',
          'sha256sum nope; echo $?', 'sort nope; echo $?', 'cut -d: -f1 nope; echo $?', 'uniq nope; echo $?', 'cat -n nope; echo $?')]
    # `-r`/`-R` with files in hand searches those files as without `-r` does — the usual rules for
    # names and counts included — here in-process, in strict mode alike.
    OK += [(['-c', c], None) for c in ('grep -rn foo a.txt', 'grep -Rn foo a.txt', 'grep -rnH foo a.txt', 'grep -rnh foo a.txt', 'grep -rc foo a.txt', 'grep -rl foo a.txt', 'grep -rn foo a.txt b.txt', 'grep -rn foo b.txt a.txt', 'grep -rn foo bin.dat', 'grep -rn foo a.txt nope; echo $?', 'grep -rn foo nope a.txt; echo $?')]
    # `which -a`, a PATH changed for one command or exported, a Windows path in a variable, and a program piped into a search that may stop early.
    OK += [(['-c', c], None) for c in ('which -a git', 'export PATH="$PWD:$PATH"; prog', 'PATH="$PWD:$PATH" prog', 'export PATH="/c/nonexistent-dir:$PATH"; echo ok; python --version', "BLOOD_CC='C:\\llvm\\bin\\clang.exe' python env.py BLOOD_CC", 'python say.py | grep out', 'python say.py | grep -q out; echo $?', 'python say.py 2>&1 | grep -i err', 'python loop.py | grep line | head -2', 'python say.py | grep -n args | head -1', 'python say.py | grep -n args', 'python say.py | grep -v err | head -1', 'python -c "import sys; print(\'one\', flush=True); print(\'two hit\', flush=True)" | grep -n hit | head -1', 'python -c "import sys; print(\'skip\', flush=True); print(\'keep\', flush=True)" | grep -nv skip | head -1')]
    # `#!` scripts found by PATH: a shell one under our own shell, another by its interpreter (`npm` still takes its `.cmd`, see NPM).
    OK += [(['-c', c], None) for c in ('export PATH="$PWD:$PATH"; scripty', 'PATH="$PWD:$PATH" scripty a "b c"', 'export PATH="$PWD:$PATH"; pytool hi', 'PATH="$PWD:$PATH" pytool "a b"', 'env PATH="$PWD:$PATH" scripty', 'export PATH="$PWD:$PATH"; scripty | tr a-z A-Z')]
    # A `${` with nothing after it: escaped, quoted or standing braced it is plain text in Bash, as are braces that open no expansion.
    OK += [(['-c', c], None) for c in ('echo x\\${y', 'echo x\\${y}z', 'echo \\${', 'echo "\\${"', "echo '${'", 'echo "\\$\\{"', "grep -n '\\${' a.txt; echo rc=$?", 'echo {a,b', 'echo a{b,c}d', 'echo a{}b{c,d}', 'echo a{b,c}\\{d,e}')]
    SDK = '/' + d[0].lower() + d[2:].replace('\\', '/') + '/sp ace (x86)/winhttp.h'
    OK += [(['-c', c], None) for c in ('grep WINHTTP_PROTOCOL_FLAG_HTTP2 "sp ace (x86)/winhttp.h"', 'grep -rn WINHTTP_PROTOCOL_FLAG_HTTP2 "sp ace (x86)"', 'grep WINHTTP_PROTOCOL_FLAG_HTTP2 "' + SDK + '"', 'find "no such dir" -name x; echo rc=$?', 'find "no such dir/sub" -name x 2>/dev/null; echo rc=$?')]
    # Our own shell stands for Bash there.
    OK += [(['-c', c], None) for c in ('echo a b; echo "$_"', 'echo a b; echo "$_" "$_"', 'echo a b; x=1; echo "$_"', 'echo a b; echo c | cat; echo "$_"', 'echo a b; (echo c d); echo "$_"', 'echo a b; f() { echo "in=$_"; }; f hi; echo "out=$_"', 'echo "[$_]"',
          'echo "[$ENV][$PAGER][$EDITOR][$PS1][$PS2][$USER][$MSYS][$COMPUTERNAME][$OPTERR][$TERM]"',
          "echo $'a\\'b'{1,2}", "echo 'function a$(x)'{1,2}", "echo '`foo`'{1,2}",
          'powershell -NoProfile -Command "Write-Output \\"ps:$_.Name\\""', 'powershell -NoProfile -Command "Write-Output \\"env:$ENV:PATH\\""',
          'bash -c "echo hi; exit 4"; echo $?', 'sh s.sh', 'sh s.sh arg1', 'bash s.sh a "b c" | cat', 'for i in 1; do bash -c "echo a"; done', '/usr/bin/bash -c "echo a"', 'command bash -c "echo a"', 'x=bash; $x -c "echo a"', 'x=5; export y=6; bash -c \'echo "[$x][$y] $0 $1 $#"\' n "a  b"', 'echo in | bash -c \'read l; echo "got $l"\'', 'x=$(bash -c "echo sub"); echo $x', "bash -c 'bash -c \"echo deep\"'", 'bash -ec "false; echo no"; echo $?', 'timeout 1 bash -c "sleep 3; echo t"; echo $?')]
    # Backticks, read-only `find` (Git's own where ours declines a form), `cd` in compound chains and
    # `timeout` (Git's GNU one, options and all) answer as Bash does; the boundaries stay refused (see NO).
    # The same cases live in native.txt, and in e2e.py over MCP.
    D_UNIX = '/' + d[0].lower() + d[2:].replace('\\', '/')
    OK += [(['-c', c], None) for c in (
        'echo `echo hi`', 'echo "`echo hi`"', "echo '`echo hi`'", 'echo \\`hi\\`', 'echo "\\`hi\\`"', 'echo "`echo \\"a b\\"`"',
        'x=`echo hi`; echo "[$x]"', 'x="`echo hi`"; echo "[$x]"', 'echo `echo $(echo hi)`', 'echo $(echo `echo hi`)',
        'find . -maxdepth 1 -name "*.[tp]*" | sort', 'find . -maxdepth 1 -name "*.txt" -regex ".*txt"; echo rc=$?',
        'find . -maxdepth 1 -name "*.txt" -printf "%f\\n" | sort', 'find nope -maxdepth 1 -type l; echo rc=$?',
        f'find "{d}" -maxdepth 1 -name a.txt',
        f'cd {D_UNIX} && pwd && echo $PWD', f'cd "{d}" && echo in', f'cd "{d}\\sp ace" && pwd && cd .. && pwd',
        'cd .. && echo up', 'cd /c && pwd', 'cd C: && pwd', 'cd C:/ && pwd', 'cd -; echo rc=$?', 'cd /c/Users && cd .. && pwd',
        'timeout -k 1 5 python -c "print(1)"', 'timeout --signal=KILL 5 python -c "print(1)"',
        'timeout 5s python say.py 2>&1 | tail -1', 'timeout --version | head -1', 'timeout -k 1 5 nosuch_xyz; echo rc=$?',
        f'cd "{d}" && timeout -k 1 5 python say.py 2>&1 | tail -1',
    )]
    NO = {'echo "${"': '${"', 'python say.py <(ls)': 'process substitution <(...)', 'cat >(ls)': 'process substitution >(...)', 'trap "echo bye" INT': 'trap INT', 'echo a 3>&1': 'fd redirect 3>',
          "awk 'BEGIN{system(\"echo hi\")}'": 'awk', 'sleep 0.1 & wait': 'background',
          '{ echo a; trap x EXIT; }': 'trap', 'case a in a) trap x EXIT;; esac': 'trap', '{ echo a; } > /dev/tcp/x': 'a redirect to a place of this kind', 'echo a > /dev/tcp/x': 'a redirect to a place of this kind',
          'coproc cat': 'coproc', "env -i bash -c 'echo a'": 'env', 'xargs bash < a.txt': 'xargs bash',
          'echo $RANDOM': 'the variable RANDOM', 'echo $SRANDOM': 'the variable SRANDOM', 'echo $HISTCMD': 'the variable HISTCMD', 'echo ${COMP_WORDS[0]}': 'the variable COMP_WORDS',
          'python -c "print(1)" | while read -r b; do echo "[$b]"; break; done': 'python before something that may stop early',
          'while true; do echo a; done | head -1': 'a loop that writes or starts programs in front of a |',
          # A `find` that changes something, and background `&`, stay refused in strict mode.
          'find . -name x -delete': '`find . -name x -delete`, as it is used here',
          'find . -name x -exec sh -c "echo hi" ;': '`find . -name x -exec sh -c echo hi`, as it is used here',
          'find . -name x -fprint out.txt': '`find . -name x -fprint out.txt`, as it is used here',
          'echo a & echo b': 'a command in the background (&)'}
    # Made before anything is compared: creating any of these folders in `top` (the `..` of `d`) afterwards would move its time between the two runs.
    for name in ('git-sh', 'git-bash'):
        repo = os.path.join(top, name); os.makedirs(repo)
        for a in (['init'], ['config', 'user.name', 'Blood Test'], ['config', 'user.email', 'blood@example.com']): subprocess.run(['git', *a], cwd=repo, check=True, capture_output=True)
    chains = 'echo hi > idx.txt && git add idx.txt && git commit -m "first" && git status --short'
    wanted = run(BASH, ['-c', chains], cwd=os.path.join(top, 'git-bash'))
    norm = lambda r: (r[0], re.sub(rb'[0-9a-f]{7,40}', b'HASH', r[1]), re.sub(rb'[0-9a-f]{7,40}', b'HASH', r[2]))
    own = os.path.join(top, 'nobash'); os.makedirs(os.path.join(own, 'sh')); shutil.copytree(os.path.join(ROOT, 'tools'), os.path.join(own, 'tools')); shutil.copy(EXE, own); shutil.copy(SH, own); asbash = os.path.join(own, 'sh', 'bash.exe'); shutil.copy(SH, asbash); open(os.path.join(own, 'nobash'), 'w').close()
    # These change the folder that `ls -la` shows: never beside the others.
    WRITES = ['echo a >| new.txt; cat new.txt; rm new.txt', 'mkdir new; ls new; rmdir new', 'echo a > ex1.txt; exec cat ex1.txt; echo never']; wrote_as = [run(BASH, ['-c', c]) for c in WRITES]
    # `ls -la` and friends of a folder nothing else touches, answered by Git before the watcher starts.
    LSLA = ('ls -la lsla', 'ls -lt lsla', 'ls -lS lsla')
    lsla = os.path.join(d, 'lsla'); os.makedirs(lsla)
    for f in ('f1.txt', 'f2.txt'): open(os.path.join(lsla, f), 'w').write('x\n')
    lsla_as = [run(BASH, ['-c', c]) for c in LSLA]
    noted = run(BASH, ['-c', 'grep -rn foo .']); same_as = [(a, i, run(BASH, a, data=i)) for a, i in OK]
    npm_as = [run(BASH, ['-c', c]) for c in NPM] if shutil.which('npm') else []
    time_as = [run(BASH, ['-c', c]) for c in TIME]
    redir_as = [run(BASH, ['-c', c]) for c in REDIR]
    for f in ('none.txt', 'err.txt'):
        p = os.path.join(d, f)
        if os.path.exists(p): os.remove(p)
    BIG = ("sed -n '$p'", "sed 's/foo/bar/' | tail -1", 'sed 1q; echo after', "awk '{n+=$2} END {print n}'", 'grep -c 7', 'grep foo | sed -n 3p | cat', 'sort -r | head -2', 'cat | wc -l', 'head -2', 'tail -2', 'tr a-z A-Z | tail -1', "cut -d' ' -f2 | tail -1", 'python -c "import sys; print(len(sys.stdin.read()))"')
    big = b''.join(b'line %d foo\n' % i for i in range(330000))
    with ThreadPoolExecutor(4) as ex: big_as = list(ex.map(lambda c: run(BASH, ['-c', c], data=big), BIG))
    big_e = run(BASH, ['-c', "sed '1e echo x'"], data=big)
    repo_unix = '/' + os.path.join(top, 'git-sh')[0].lower() + os.path.join(top, 'git-sh')[2:].replace('\\', '/')
    mine = []
    for c in ('command -v prog.exe plainfile scripty dsh; echo rc=$?', 'which prog plainfile; echo rc=$?', 'which dsh; echo rc=$?'):
        e = {'PATH': d + ';' + os.environ.get('PATH', '')}
        mine.append((c, e, None, run(BASH, ['-c', c], env=e)))
    for c in (f'git -C {repo_unix} status --short; echo rc=$?', 'git -C . status --short; echo rc=$?'):
        mine.append((c, {}, os.path.join(top, 'git-sh'), run(BASH, ['-c', c], cwd=os.path.join(top, 'git-sh'))))
    # An ordinary variable from outside stands as it is, with no Bash behind to change it (#30).
    for c, e in (
        ('echo "NODE=$CUSTOM_TEST_VAR"', {'CUSTOM_TEST_VAR': 'hello123'}),
        ("printf '%s\\n' \"$CUSTOM_TEST_VAR\"", {'CUSTOM_TEST_VAR': 'hello123'}),
        ('echo "[$Custom_Test_Var]"', {'Custom_Test_Var': 'mixed'}),
        ('echo "[$ENV][$PAGER][$EDITOR][$COMPUTERNAME][$GIT_FOO][$GREP_FOO][$AWK_FOO][$RIPGREP_FOO][$MSYS2_FOO][$LS_FOO][$OPT_FOO][$HIST_FOO][$USER][$MSYS][$TERM][$PS1][$PS2]"',
         {'ENV': 'e1', 'PAGER': 'p1', 'EDITOR': 'ed1', 'COMPUTERNAME': 'pc1', 'GIT_FOO': 'g1', 'GREP_FOO': 'gr1', 'AWK_FOO': 'a1', 'RIPGREP_FOO': 'r1', 'MSYS2_FOO': 'm2', 'LS_FOO': 'l1', 'OPT_FOO': 'o1', 'HIST_FOO': 'h1', 'USER': 'u1', 'MSYS': 'ms1', 'TERM': 'dumb', 'PS1': 'p1', 'PS2': 'p2'}),
        ('echo "[$_]"', {'_': 'preset'}),
        ('echo "[$TERM]"', {'TERM': 'dumb'}),
        ('echo "[$TERM]"', {'TERM': ''}),
        ('echo "[$OPTERR]"', {'OPTERR': '0'}),
    ):
        mine.append((c, e, None, run(BASH, ['-c', c], env=e)))
    if shutil.which('node'):
        d_unix = '/' + d[0].lower() + d[2:].replace('\\', '/')
        for c in (
            f"""cd {d_unix} && node -e 'const s = "function a$(x) `tpl`"; console.log(s)'""",
            """node -e 'const p = ["function RY(", "function Qvt(", "function a$("]; console.log(p.join("|"))'""",
            """node -e 'const s = '\\''function a$(x)'\\''; console.log(s)'""",
            """node -e 'const s = "'"'function a$(x)'"'"; console.log(s)'""",
            """node -e 'const re = /function a\\$\\(/; const b = `x ${1}`; console.log(re.source, b)'""",
        ):
            mine.append((c, {}, None, run(BASH, ['-c', c])))
    # Outside a repository `git` itself says so (128), here as in Git Bash (#30).
    plain = os.path.join(d, 'plain'); os.makedirs(plain)
    for c in ('git status --porcelain; echo rc=$?', 'git rev-parse --git-dir; echo rc=$?'):
        mine.append((c, {}, plain, run(BASH, ['-c', c], cwd=plain)))
    # Junctions are named but not descended into, so a folder that points at itself (or at one that
    # may not be read) ends the walk instead of the walk ending it (#29, #30).
    for name, target in (('svi', r'C:\System Volume Information'), ('loopself', d)):
        link = os.path.join(d, name)
        if not os.path.lexists(link): subprocess.run(['cmd', '/c', 'mklink', '/J', link, target], capture_output=True)
    for c, name in (('find . -maxdepth 1 -name svi; echo rc=$?', 'svi'), ('find svi; echo rc=$?', 'svi'), ('find loopself; echo rc=$?', 'loopself'), ('grep -rn foo loopself; echo rc=$?', 'loopself')):
        if os.path.lexists(os.path.join(d, name)): mine.append((c, {}, None, run(BASH, ['-c', c])))
    # The daemon does not descend from this test, so the watcher is told of it.
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
    with Watch(os.getpid(), host()) as seen:
        with ThreadPoolExecutor(4) as ex:
            for (a, i, want), r in zip(same_as, ex.map(lambda x: run(SH, [FLAG, *x[0]], data=x[1]), same_as)): check(f'strict: {a!r}'[:200], r == want, (want, r))
            for (c, why), r in zip(NO.items(), ex.map(lambda c: run(SH, ['--strict-nobash', '-c', c]), NO)):
                check(f'strict says why: {c}', r[0] == 199 and r[1] == b'' and r[2].startswith(b'bloodsh (--strict-nobash): ') and why.encode() in r[2] and r[2].endswith(END) and r[2].count(b'\n') == 1, r)
        for c, want in zip(WRITES, wrote_as): r = run(SH, [FLAG, '-c', c]); check(f'strict: {c}', r == want, (want, r))
        p = os.path.join(d, 'ex1.txt')
        if os.path.exists(p): os.remove(p)
        # The folder's own shown minute is the one thing that can move between two runs, so it is not compared.
        norm_la = lambda r: (r[0], re.sub(rb'\w{3} +\d+ +\d\d:\d\d', b'DATE', r[1]), r[2])
        for c, want_la in zip(LSLA, lsla_as):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict: {c}', norm_la(r) == norm_la(want_la), (want_la, r))
        # In a fresh temp dir and daemon, the first `ls -la` learns owner.txt from Git's ls.exe
        # inside `ls_maybe`, and subsequent calls stay in-process even after owner.txt is removed.
        ls_tmp = os.path.join(top, 'ls-owner-tmp'); os.makedirs(ls_tmp)
        ls_pipe = NAME + '-ls-owner'
        ls_owner = os.path.join(ls_tmp, 'bloodsh', 'owner.txt')
        ls_env = {'TEMP': ls_tmp, 'TMP': ls_tmp, 'LOCALAPPDATA': ls_tmp, 'BLOODSH_PIPE': ls_pipe, 'BLOODSH_IDLE_MS': '5000'}
        try:
            run(SH, ['--strict-nobash', '-c', 'echo'], env=ls_env)
            seen.below.add(host(ls_pipe))
            r1 = run(SH, ['--strict-nobash', '-c', 'ls -la lsla'], env=ls_env)
            check('strict: ls -la learns owner.txt', os.path.exists(ls_owner) and norm_la(r1) == norm_la(lsla_as[0]), (lsla_as[0], r1))
            r2 = run(SH, ['--strict-nobash', '-c', 'ls -la lsla'], env=ls_env)
            check('strict: ls -la in-process parity', norm_la(r2) == norm_la(lsla_as[0]), (lsla_as[0], r2))
            os.remove(ls_owner)
            r3 = run(SH, ['--strict-nobash', '-c', 'ls -la lsla'], env=ls_env)
            check('strict: ls -la stays in-process after owner.txt removal', norm_la(r3) == norm_la(lsla_as[0]) and not os.path.exists(ls_owner), (lsla_as[0], r3))
        finally:
            stop_host(ls_pipe)
        shutil.rmtree(lsla)
        norm_time = lambda r: (r[0], r[1], re.sub(rb'(?m)^(real|user|sys)(\t\d+m[\d.]+s|\s+[\d.]+)$', rb'\1 TIME', r[2]))
        for c, want in zip(TIME, time_as):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict: {c}', norm_time(r) == norm_time(want), (want, r))
        for c, want in zip(REDIR, redir_as):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict: {c}', r == want, (want, r))
            for f in ('none.txt', 'err.txt'):
                p = os.path.join(d, f)
                if os.path.exists(p): os.remove(p)
        for c in ('if true; then', 'echo "a', 'for i in 1; do echo $i; done; done'): r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict: no command at all: {c}', r[0] == 2 and b'syntax error' in r[2], r)
        for a, why in ((['-i', '-c', 'echo'], b'unsupported flag: -i'), (['-x', '-c', 'echo'], b'unsupported flag: -x'), (['--version'], b'unsupported flag: --version'), ([], b'stdin'), (['nofile.sh'], b'nofile.sh'), (['py.sh'], b'py.sh'), (['-c'], b'without a command')): r = run(SH, [FLAG, *a]); check(f'strict: {a}', r[0] == 199 and why in r[2] and r[2].endswith(END), r)
        r = run(SH, ['--strict-nobash', '-c', 'read x; cat'], data=b'x' * 5000000); check('strict: too much to read', r[0] == 199 and b'4 MB' in r[2], r[2][:300])
        r = run(SH, ['--strict-nobash', '-c', 'cat'], data=b'x' * 5000000); check("strict: Git's own cat reads all of it", r == (0, b'x' * 5000000, b''), (r[0], len(r[1]), r[2][:300]))
        # More than 4 MB: Git's programs get it as it comes.
        with ThreadPoolExecutor(4) as ex:
            for c, want, got in zip(BIG, big_as, ex.map(lambda c: run(SH, ['--strict-nobash', '-c', c], data=big), BIG)): check(f'strict: 5 MB for {c}', want == got, (want[0], want[1][:200], got[0], got[1][:200], got[2][:300]))
        r = run(SH, ['--strict-nobash', '-c', "awk 'NR==1{system(\"echo x\")}'"], data=big); check('strict: 5 MB and a program that starts others: awk', r[0] == 199 and r[1] == b'', (r[0], r[1][:200], r[2][:300]))
        r = run(SH, ['--strict-nobash', '-c', 'echo a; echo b > side.txt; trap x INT; echo c']); check('strict: what came first has run or nothing has', r[0] == 199 and r[1] in (b'', b'a\n') and (r[1] == b'a\n') == os.path.exists(os.path.join(d, 'side.txt')), r)
        r = run(SH, ['--strict-nobash', '-c', './tool a "b c"; echo $?']); check('strict: ./tool runs its own script, as Bash does', r == (0, b'sh\n0\n', b''), r)
        # `./py.sh` names `/usr/bin/python`, which this Git has not: Bash says 126 there, and ours runs the python PATH has, as it would.
        r = run(SH, ['--strict-nobash', '-c', './py.sh']); check('strict: ./py.sh runs its python', r[0] == 0 and r[1] in (b'1\n', b'1\r\n') and r[2] == b'', r)
        # `python3` that PATH has not, or only as the Microsoft Store alias, runs the `python` that is there.
        if shutil.which('python') or shutil.which('python3'):
            r = run(SH, ['--strict-nobash', '-c', 'python3 -c "print(1)"']); check('strict: python3 runs the python that is there', r[0] == 0 and r[1].replace(b'\r', b'') == b'1\n' and r[2] == b'', r)
            r = run(SH, ['--strict-nobash', '-c', 'timeout -k 1 5 python3 -c "print(2)"']); check('strict: timeout runs python3 too', r[0] == 0 and r[1].replace(b'\r', b'') == b'2\n' and r[2] == b'', r)
        # A `.cmd` beside its own `#!/bin/sh` script (npm's shape) runs the `.cmd`, words intact, also in `$(...)`.
        put('bothcmd', b"#!/bin/sh\necho posix\n"); put('bothcmd.cmd', b"@echo off\r\necho cmd %1\r\n")
        pe2 = {'PATH': d + ';' + os.environ.get('PATH', '')}
        r = run(SH, ['--strict-nobash', '-c', 'x=$(bothcmd --depth=0); echo "[$x]"'], env=pe2); check('strict: bothcmd.cmd in $()', r == (0, b'[cmd "--depth=0"]\n', b''), r)
        if shutil.which('npm'):
            r = run(SH, ['--strict-nobash', '-c', 'x=$(npm --version); test -n "$x"; echo rc=$?']); check('strict: x=$(npm --version)', r == (0, b'rc=0\n', b''), r)
        # A `.cmd` gets its words whole: `=`, `,` and `;` split a batch file's words, so they stand in quotes there, and the path does too when it has a space. Git Bash splits them and fails on the folder with a space, so these are judged by the words a batch file sees. `pe` puts this folder in PATH.
        pe = {'PATH': d + ';' + os.environ.get('PATH', '')}
        for c, want in (('tool.cmd --depth=0; echo rc=$?', b'""--depth=0"||||"\r\nrc=3\n'), ('tool.cmd "--flag=a,b;c" "a b" plain; echo rc=$?', b'""--flag=a,b;c"|"a b"|plain||"\r\nrc=3\n'), ('./"sp ace/tool.cmd" --depth=0 "a b"; echo rc=$?', b'""--depth=0"|"a b"|||"\r\nrc=3\n'), ('env -u ZEDX tool.cmd --depth=0; echo rc=$?', b'""--depth=0"||||"\r\nrc=3\n')):
            r = run(SH, ['--strict-nobash', '-c', c], env=pe); check(f'strict: {c}', r == (0, want, b''), r)
        r = run(SH, ['--strict-nobash', '-c', 'exec tool.cmd --depth=0; echo never'], env=pe); check('strict: exec tool.cmd', r == (3, b'""--depth=0"||||"\r\n', b''), r)
        # A command held in a variable from outside, a `.cmd` piped into a numbered search, and `ps` (#29, #30).
        du = '/' + d[0].lower() + d[2:].replace('\\', '/')
        for c, e, want in (('"$TEST_CMD_FWD" arg; echo rc=$?', {'TEST_CMD_FWD': du + '/tool.cmd'}, b'"arg||||"\r\nrc=3\n'), ('"$TEST_CMD_WIN" arg; echo rc=$?', {'TEST_CMD_WIN': d + '\\tool.cmd'}, b'"arg||||"\r\nrc=3\n'), ('echo hi | "$TEST_CMD_WIN" arg; echo rc=$?', {'TEST_CMD_WIN': d + '\\tool.cmd'}, b'"arg||||"\r\nrc=3\n'), ('"$TEST_CMD_WIN" arg 2>&1 | grep -n arg | head -1; echo rc=$?', {'TEST_CMD_WIN': d + '\\tool.cmd'}, b'1:"arg||||"\nrc=0\n'), ('./tool.cmd arg 2>&1 | grep -n arg | head -1; echo rc=$?', {}, b'1:"arg||||"\nrc=0\n')):
            r = run(SH, ['--strict-nobash', '-c', c], env=e); check(f'strict: {c}', r == (0, want, b''), r)
        r = run(SH, ['--strict-nobash', '-c', 'ps aux | grep -v grep | head -2; echo rc=$?']); check('strict: ps runs', r[0] == 0 and b'PID' in r[1] and r[1].endswith(b'rc=0\n') and r[2] == b'', r)
        for c in ('tool.cmd "a&b"; echo rc=$?', 'tool.cmd "100%"; echo rc=$?'):
            r = run(SH, ['--strict-nobash', '-c', c], env=pe); check(f'strict refuses unsafe .cmd words: {c}', r[0] == 199 and r[1] == b'' and b'tool.cmd: there is no such program' in r[2], r)
        for c, want in zip(NPM, npm_as):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict: {c}', r == want, (want, r))
        r = run(SH, ['--strict-nobash', '-c', 'grep -rn foo .']); check('strict: no note about binary files, as with --quick', r[:2] == noted[:2] and r[2] in (b'', noted[2]), (noted, r))
        for c, e, cwd, want in mine:
            got = run(SH, [FLAG, '-c', c], env=e, cwd=cwd)
            clean = lambda r: (r[0], r[1].replace(TOOLS, b''), r[2].replace(TOOLS, b''))
            check(f'strict: {c}', clean(got) == clean(want), (want, got))
        r = run(SH, ['--strict-nobash', '-c', 'echo a'], env={'BASH_ENV': 'x.sh'}); check('strict: a variable that changes Bash', r[0] == 199 and b'BASH_ENV in the environment' in r[2], r)
        # Every way to ask for it.
        A = ['-c', 'trap "echo bye" INT; echo 2']; no = lambda r: r[0] == 199 and b'trap INT' in r[2]
        for x, a, e in ((EXE, [FLAG, *A], {}), (SH, [FLAG, '--compact', *A], {}), (SH, ['--compact', FLAG, *A], {}), (SH, A, {'BLOODSH_NOBASH': '1'}), (EXE, A, {'BLOODSH_NOBASH': '1'}), (SH, [FLAG, *A], {'BLOODSH_QUICK': 'off'}), (SH, [FLAG, *A], {'BLOODSH_PIPE': 'off'})): r = run(x, a, env=e); check(f'strict by {a[:-2]} {e}', no(r) or 'BLOODSH_PIPE' in e and r[0] == 199, r)
        e = {'BLOODSH_PIPE': NAME + '-none'}; run(asbash, ['-c', 'echo'], env=e); seen.below.add(host(NAME + '-none'))
        for x in (asbash, os.path.join(own, 'bloodsh-sh.exe'), os.path.join(own, 'bloodsh.exe')): r = run(x, A, env=e); check(f'strict by the file: {x[len(top):]}', no(r), r)
        r = run(asbash, ['s.sh', 'a'], env=e); check('strict: a script by the file', r == (0, b's.sh a 1\nz\n', b''), r)
        r = run(SH, ['--strict-nobash', '-c', chains], cwd=os.path.join(top, 'git-sh'))
        check('strict: chained git writes', r[0] == 0 and norm(r) == norm(wanted) and subprocess.run(['git', 'log', '-1', '--pretty=%s'], cwd=os.path.join(top, 'git-sh'), capture_output=True, text=True).stdout.strip() == 'first' and subprocess.run(['git', 'status', '--porcelain'], cwd=os.path.join(top, 'git-sh'), capture_output=True, text=True).stdout == '', (r, wanted))
        for c, want in (('BASH.EXE -c "echo hi"', (0, b'hi\n', b'')), ("sed 's/world/earth/' <(echo world)", (0, b'earth\n', b'')), ("sed 's/Foo/Bar/' <(echo Foo)", (0, b'Bar\n', b''))):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict: {c}', r == want, r)
        r = run(SH, ['--strict-nobash', '-c', 'BASH.EXE -c "trap x INT; echo 2"']); check('strict: BASH.EXE trap', r[0] == 199 and r[1] == b'' and b'trap INT' in r[2], r)
        for c in ("sed 'F' <(echo hi)", "sed -e '1F' <(echo hi)"):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'strict refuses: {c}', r[0] == 199 and r[1] == b'', r)
    check('strict: no Bash was started', not seen.seen and seen.n > 20, (seen.seen, seen.n))
    # A finite git listing piped into a `while read` loop: the loop reads to the end, so nothing stops
    # the listing early. The reference answers are Bash's, taken first, outside the watcher.
    GITWHILE = ('git branch | while read -r b; do echo "[$b]"; done', 'git for-each-ref | while read -r b; do echo "[$b]"; done')
    gitwhile_as = [run(BASH, ['-c', c], cwd=os.path.join(top, 'git-sh')) for c in GITWHILE]
    with Watch(os.getpid(), host()) as seen:
        for c, want in zip(GITWHILE, gitwhile_as):
            r = run(SH, [FLAG, '-c', c], cwd=os.path.join(top, 'git-sh')); check(f'strict: {c}', r == want, (want, r))
    check('strict: a git listing in a read loop starts no Bash', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    # `git diff --stat` and one-revision diffs run in-process (matching CRLF warnings on stderr word
    # for word when autocrlf is on and the working file is bare LF).
    repo = os.path.join(top, 'git-sh')
    for a in (['config', 'core.autocrlf', 'true'], ['config', '--unset', 'core.safecrlf']): subprocess.run(['git', *a], cwd=repo, capture_output=True)
    open(os.path.join(repo, 'idx.txt'), 'ab').write(b'more\n')
    GITDIFF = ('git diff --stat', 'git diff --shortstat', 'git diff --stat idx.txt', 'git diff idx.txt', 'git diff -- idx.txt', 'git diff --name-only HEAD', 'git diff --name-status HEAD', 'git diff --stat HEAD', 'git diff HEAD', 'git diff --stat | head -5', 'git diff | head -5', 'git diff --stat | tail -3', 'git diff --name-only HEAD | grep idx', 'git diff --stat 2>&1 | tail -3', 'git diff --stat idx.txt 2>&1 | tail -3', 'ls idx.txt; git diff --stat | tail -3', 'git diff --stat; echo sep; git diff --name-only HEAD; git diff --name-only HEAD | grep zzz || echo none')
    gitdiff_as = [run(BASH, ['-c', c], cwd=repo) for c in GITDIFF]
    with Watch(os.getpid(), host()) as seen:
        for c, want in zip(GITDIFF, gitdiff_as):
            r = run(SH, [FLAG, '-c', c], cwd=repo); check(f'strict: {c}', r == want, (want, r))
    check('strict: git diff starts no Bash', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    r = run(SH, ['--strict-nobash', '-c', "sed '1e echo x'"], data=big); check('strict: 5 MB for sed 1e, which Git sed runs itself', r == big_e, (r[0], r[1][:200], r[2][:300]))
    r = run(SH, ['-c', 'while true; do echo a; done | head -1'], t=10); check('normal: unbounded while | head -1 falls back and returns quickly', r == (0, b'a\n', b''), r)
    for x, a, e in ((SH, [FLAG, *A], {}), (asbash, A, {'BLOODSH_PIPE': NAME + '-none'}), (EXE, [FLAG, *A], {})): r = run(x, a, env={**e, 'BLOODSH_NOBASH': '0'}); check('BLOODSH_NOBASH=0 beats them all', r == (0, b'2\n', b''), r)
    with Watch(os.getpid(), host()) as seen: run(SH, ['-c', 'a=(1 2); trap "echo ${a[1]}" INT'])
    check('strict: the watcher does see one', bool(seen.seen))

def own_rg():
    """An rg you installed yourself is the one that runs, as in Git Bash, and `--strict-nobash` starts it too."""
    dirs = {n: os.path.join(top, 'rg-' + n) for n in ('real', 'fake', 'script', 'none')}
    for p in dirs.values(): os.makedirs(p)
    tool = lambda n: os.path.join(ROOT, 'tools', n)
    shutil.copy(tool('rg.exe'), os.path.join(dirs['real'], 'rg.exe'))
    shutil.copy(tool('awk.exe'), os.path.join(dirs['fake'], 'rg.exe'))  # shows which one ran
    with open(os.path.join(dirs['script'], 'rg'), 'wb') as h: h.write(b'#!/bin/sh\necho script "$@"\n')
    rest = [p for p in os.environ['PATH'].split(';') if p and not os.path.exists(os.path.join(p, 'rg.exe')) and not os.path.exists(os.path.join(p, 'rg'))]
    base = lambda *n: {**{k: v for k, v in BASE.items() if k.upper() != 'PATH'}, 'PATH': ';'.join([dirs[x] for x in n] + rest)}
    C = ('rg --version | head -1', 'rg --sort path foo src', 'rg -n --sort path foo src | head -1', 'x=$(rg -c foo src/ --sort path); echo "[$x]"', 'rg nothinghere src; echo $?', 'rg nothinghere src', 'rg -q foo src && echo yes',
         'cat a.txt | rg a', "printf 'one\\ntwo\\n' | rg -v one", 'for w in foo nothinghere; do rg -l --sort path $w src; done', 'rg -c foo src/m.py > rg-out.tmp; cat rg-out.tmp; rm rg-out.tmp', 'if rg -q foo src; then echo a; else echo b; fi',
         'rg "http://" src; echo $?', 'python -c "print(1); print(2)" | rg 2')
    for names in (('real',), ('fake', 'real'), ('real', 'fake')):
        # `rg-out.tmp` is one file: one after another.
        for c in C if names == ('real',) else C[:1]:
            want = run(BASH, ['-c', c], base=base(*names))
            for flags in ([], ['--strict-nobash']): r = run(SH, [*flags, '-c', c], base=base(*names)); check(f'own rg {names} {flags}: {c}', r == want, (want, r))
    # Without one of your own ours is there, and says the same as the copy of it.
    for c in C: want, r = run(BASH, ['-c', c], base=base('real')), run(SH, ['--strict-nobash', '-c', c], base=base('none')); check(f'our rg: {c}', r == want, (want, r))
    # A script of that name is for Bash.
    want, r = run(BASH, ['-c', 'rg a b'], base=base('script', 'real')), run(SH, ['-c', 'rg a b'], base=base('script', 'real')); check('own rg: a script', r == want == (0, b'script a b\n', b''), (want, r))
    r = run(SH, ['--strict-nobash', '-c', 'rg a b'], base=base('script', 'real')); check('own rg: a script, without Bash', r[0] == 199 and r[1] == b'', r)
    # An error. What it says about one is Bash's to show, with ours as with yours.
    c = 'rg foo nofile 2>/dev/null; echo $?'; want, r = run(BASH, ['-c', c], base=base('real')), run(SH, ['--strict-nobash', '-c', c], base=base('real')); check(f'own rg: {c}', r == want == (0, b'2\n', b''), (want, r))
    for c in ('rg foo nofile', 'rg "(" src', 'rg foo nofile 2>&1 | wc -l'):
        want = run(BASH, ['-c', c], base=base('real')); r = run(SH, ['-c', c], base=base('real')); check(f'own rg: {c}', r == want, (want, r))
        a, b = (run(SH, ['--strict-nobash', '-c', c], base=base(n)) for n in ('real', 'none')); check(f'own rg, strict: {c}', a == b and a[0] == 199, (a, b))
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'], base=base('real'))
    with Watch(os.getpid(), host()) as seen:
        for c in C: run(SH, ['--strict-nobash', '-c', c], base=base('real'))
    check('own rg: no Bash was started', not seen.seen, seen.seen)
    # Early-stopping rg flags must stop infinite upstream producers (normal mode falls back to Bash;
    # strict mode refuses with 199 instead of hanging).
    for c in ('python loop.py | rg -m 1 line', 'python loop.py | rg -q line'):
        want = run(BASH, ['-c', c], base=base('real'), t=10)
        r = run(SH, ['-c', c], base=base('real'), t=10); check(f'own rg early stop: {c}', r == want, (want, r))
        rs = run(SH, ['--strict-nobash', '-c', c], base=base('real'), t=10); check(f'own rg early stop strict: {c}', rs[0] == 199 and rs[1] == b'', rs)
    # Quick/strict mode translates MSYS drive paths (/c/...) while keeping literal patterns like /api/.
    put('api.txt', b'GET /api/v1/users\nGET /health\n')
    at_a = '/' + d[0].lower() + d[2:].replace('\\', '/') + '/a.txt'
    for flags in ([], ['--strict-nobash']):
        r_api = run(SH, [*flags, '-c', 'rg "/api/" api.txt'], base=base('real'))
        check(f'own rg literal /api/ {flags}', r_api == (0, b'GET /api/v1/users\n', b''), r_api)
        want_drv = run(BASH, ['-c', f'rg foo "{at_a}"'], base=base('real'))
        r_drv = run(SH, [*flags, '-c', f'rg foo "{at_a}"'], base=base('real'))
        check(f'own rg MSYS drive path {flags}', r_drv == want_drv, (want_drv, r_drv))

def allowed():
    """What `--strict-nobash` refused once for no good reason: with and without it, with and without input, it is as in Bash."""
    put('env.py', b'import os, sys\nprint(os.environ.get("X"), sys.argv[1:])\nsys.exit(4 if len(sys.argv) > 1 else 0)\n')
    p = os.path.join(top, 'scripts'); os.makedirs(p); open(os.path.join(p, 'my-script'), 'wb').write(b'#!/bin/sh\necho a\n'); shutil.copy(sys.executable, os.path.join(p, 'my-tool.exe'))
    base = {**BASE, 'PATH': p + '\\;' + os.environ['PATH']}
    C = ['printf -- "- %s\\n" a b', "printf -- '-x\\n'", "printf -- 'a%5s|%-5d|\\n' q 3", 'printf -- --', "printf '%s\\n' -- a", 'x=$(printf -- "-%s" a); echo "[$x]"',
         'which git ls sort', 'which my-tool my-script git', 'which git nosuch', 'which nosuch git', 'which nosuch1 nosuch2', 'which nosuch', 'which git git', 'which git nosuch 2>&1 | cat', 'which git nosuch 2>/dev/null; echo $?', 'x=$(which nosuch git); echo "$? $x"', 'which echo cd', 'which src git', 'if which nosuch git > /dev/null 2>&1; then echo a; else echo b; fi',
         'X=1 timeout 5 python env.py', 'X=1 timeout 5 python env.py q; echo $?', 'P=python; timeout 5 $P env.py q; echo $?', 'P=python; X=1 timeout 5 $P env.py', 'P=python; T=5; X=2 timeout $T "$P" env.py | cat', 'C="python env.py z"; timeout 5 $C; echo $?', 'P=nosuch; timeout 5 $P; echo $?', "P=python; timeout 0.3 $P -c 'import time; time.sleep(3)'; echo $?",
         'timeout 5 bash -c "echo a"', 'P=bash; timeout 5 $P -c "echo a"', "P=sh; X=1 timeout 5 $P -c 'echo $X'", 'P=ls; timeout 5 $P a.txt', 'P=python; for i in 1 2; do X=$i timeout 5 $P env.py $i; done', 'P=python; x=$(timeout 5 $P env.py); echo "[$x]"',
         'python env.py; sed -n 1,2p nofile 2>/dev/null | cut -c1-5', 'python env.py; sed -n 1,2p nofile', 'python env.py; sed -n 1p a.txt', 'python env.py; sed -n 1p; echo end', "python env.py; sed -e 's/n/N/'", "python env.py && sed 's/n/N/' | sort -r | head -1", 'python env.py; sed -n 1p | cat; cat', "python env.py; awk '{print $1 \"!\"}'",
         "python -c 'import sys; print(sys.stdin.readline())'; sed 's/^/>/'", '{ python env.py; sed -n 1p; }; echo end', 'for i in 1; do python env.py; sed -n 1p; done', 'echo a; sed -n 1p; sed -n 2p',
         "python -c 'print(1); print(2)' | while read -r x; do echo \"[$x]\"; done | cat",
         'BLOODSH_EXE=custom_path python -c "import os; print(os.environ.get(\'BLOODSH_EXE\'))"',
         'grep --line-number --ignore-case --count a a.txt', 'grep --fixed-strings --line-number a a.txt']
    J = [(c, i) for c in C for i in (None, b'in 1\nin 2\n')]
    # Our own tools are the last folder in PATH, and `which` says where it looked.
    ours = re.compile(rb':[^:)\n]*/tools\)'); shown = lambda r: (r[0], ours.sub(b')', r[1]), ours.sub(b')', r[2])) if b'which: no' in r[1] + r[2] else r
    theirs = {**base, 'PATH': base['PATH'] + ';' + os.path.join(ROOT, 'tools')}
    with ThreadPoolExecutor(4) as ex:
        want = list(ex.map(lambda j: run(BASH, ['-c', j[0]], data=j[1], base=theirs if 'which' in j[0] else base), J)); stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'], base=base)
        with Watch(os.getpid(), host()) as seen:
            for (c, i), a, b in zip(J, want, ex.map(lambda j: run(SH, ['--strict-nobash', '-c', j[0]], data=j[1], base=base), J)): check(f'allowed: {c} {i}', shown(a) == shown(b), (a, b))
        check('allowed: no Bash was started', not seen.seen, seen.seen)
        for (c, i), a, b in zip(J, want, ex.map(lambda j: run(SH, ['-c', j[0]], data=j[1], base=base), J)): check(f'allowed, with Bash: {c} {i}', shown(a) == shown(b), (a, b))
    # `which -a git` is no longer refused: it is a strict twin in `strict()` above.
    # sed's `e` command runs the real sed, which starts sh itself: the same answer as Bash.
    c = "python env.py; sed '1e echo x'"; want = run(BASH, ['-c', c], data=b'in\n', base=base); r = run(SH, ['--strict-nobash', '-c', c], data=b'in\n', base=base); check('sed 1e in strict: ' + c, r == want, (want, r))

def refused():
    """`refused.log`: every refusal, from the daemon and from the client alone, and never a word of the command."""
    log = os.path.join(top, 'refused.log'); e = {'BLOODSH_REFUSED_LOG': log}; read = lambda p=log: open(p, 'rb').read().decode() if os.path.exists(p) else ''
    version = run(EXE, ['--version'])[1].decode().split()[1]
    report = lambda *a, **k: run(EXE, ['--report', *a], env={**e, **k})
    r = report(); check('report: nothing yet', r[0] == 0 and b'No strict-mode refusals logged yet.' in r[1] and not os.path.exists(log), r)
    def entry(args, code, source, why, shape=None, settings='quick, nobash', env={}, exe=SH, data=None):
        had = read(); r = run(exe, args, env={**e, **env}, data=data); new = read()[len(had):]
        want = rf'--- BLOODSH ERROR {code} ---\ntime:     \d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\dZ\nversion:  {re.escape(version)}\nsource:   {source}\nsettings: {settings}\nexit:     {code}\nreason:   {re.escape(why)}\n' + (rf'shape:    {re.escape(shape)}\n' if shape else '') + r'\n'
        check(f'refused.log: {args} {env}'[:200], r[0] == code and re.fullmatch(want, new), (r, new)); return r
    F = '--strict-nobash'
    entry([F, '-c', 'curl -H "Authorization: Bearer sk-secret-12345" <(echo hi)'], 199, 'shell', 'process substitution <(...)', 'curl <arg> <( echo <arg> )')
    entry([F, '-c', 'TOKEN=abc123 declare -A m=([k]=secret)'], 199, 'shell', 'syntax near `(`', '<var>=<arg> declare -A <var>=( <arg> )')
    entry([F, '-c', 'cat secret >(cat)'], 199, 'shell', 'process substitution >(...)', 'cat <arg> >( cat )')
    # A `find` that changes something, and background `&`, stay strict refusals, and say only `find`.
    entry([F, '-c', 'find . -name secret -delete'], 199, 'shell', '`find`, as it is used here', 'find <arg>')
    entry([F, '-c', 'echo secret & echo two'], 199, 'shell', 'a command in the background (&)', 'echo <arg> & echo <arg>')
    entry([F, '-c', 'if true; then'], 2, 'shell', 'syntax error: unexpected end', 'if true ; then')
    entry([F, '--quick', '--compact', '-c', 'trap "echo secret" INT'], 199, 'shell', 'trap INT', 'trap <arg>', 'quick, compact, nobash')
    entry([F, '-c', './secret.sh abc123; trap secret INT'], 199, 'shell', 'trap INT', '<cmd> <arg> ; trap <arg>')
    entry(['-c', 'trap x EXIT'], 199, 'shell', 'trap' if b': trap' in run(SH, [F, '-c', 'trap x EXIT'])[2] else 'unsupported builtin: trap', 'trap <arg>', env={'BLOODSH_NOBASH': '1'}, exe=EXE)
    entry([F, '-c', 'read x; cat'], 199, 'shell', 'more than 4 MB of piped stdin for read', 'read <arg> ; cat', data=b'x' * 5000000)
    # Those the client refuses by itself.
    for a, why in ((['-i', '-c', 'echo secret'], 'unsupported flag: -i'), (['-x', '-c', 'echo'], 'unsupported flag: -x'), (['--version'], 'unsupported flag: --version'), (['--secret', 'x'], 'unsupported flag: <flag>'), (['-Zsecret'], 'unsupported flag: <flag>'), ([], 'commands from stdin or a terminal'), (['-c'], '-c without a command'),
                   (['secret/abc123.sh'], 'cannot run this as a script (it has to be there, text, up to 256 KB, for sh or bash)')): entry([F, *a], 199, 'sh-client', why)
    entry([F, '--quick', '--compact', '-x', '-c', 'a'], 199, 'sh-client', 'unsupported flag: -x', settings='quick, compact, nobash')
    entry([F, '-c', 'echo secret'], 199, 'sh-client', 'bloodsh.exe did not answer', env={'BLOODSH_PIPE': 'off'})
    all = read(); check('refused.log: no secrets', all and not re.search('secret|abc123|12345|Bearer|TOKEN', all), all)
    # What isn't refused by strict mode, and `off`.
    for a, x in ((['-c', 'trap : EXIT'], {}), ([F, '-c', 'false'], {}), ([F, '-c', 'nosuch'], {}), ([F, '-c', 'trap x EXIT'], {'BLOODSH_REFUSED_LOG': 'off'}), ([F, '-i'], {'BLOODSH_REFUSED_LOG': 'off'}), ([F, '-c', 'trap : EXIT'], {'BLOODSH_NOBASH': '0'}), (['-i', '-c', 'exit 199'], {}), (['-c', 'if'], {})):
        run(SH, a, env={**e, **x}); check(f'refused.log: not for {a} {x}', read() == all, read()[len(all):])
    r = report(); t = r[1].decode()
    check('report', r[0] == 0 and t.startswith(f'bloodsh {version}\nsettings: quick\ndaemon: running\n') and f'({all.count("--- BLOODSH")} logged)' in t and '   1x process substitution >(...)\n' in t and all.rstrip('\n').split('\n\n')[-1] in t, r)
    check('report: settings', b'settings: quick, nobash\n' in report(BLOODSH_NOBASH='1', BLOODSH_QUICK='1')[1]); check('report: other words', report('--nope')[0] == 2)
    # Many at once, from both: none is lost or torn, and the last 200 stay.
    with ThreadPoolExecutor(8) as ex: list(ex.map(lambda i: run(SH, [F, *(['-i'] if i % 2 else ['-c', 'trap x EXIT'])], env=e), range(100)))
    n = read().count('--- BLOODSH ERROR '); check('refused.log: 100 at once', n == all.count('--- BLOODSH ERROR ') + 100, n)
    open(log, 'ab').write((all.split('\n\n')[0] + '\n\n').encode() * 199)
    with ThreadPoolExecutor(8) as ex: list(ex.map(lambda i: run(SH, [F, *(['-i'] if i % 2 else ['-c', 'trap x EXIT'])], env=e), range(20)))
    t = read(); check('refused.log: 200 at most', t.count('--- BLOODSH ERROR ') == 200 and t.startswith('--- BLOODSH ERROR ') and len(t.split('\n\n')) == 201 and not [f for f in os.listdir(top) if f.endswith('.tmp')], (t.count('--- BLOODSH ERROR '), t[:100]))
    check('report: the last 20', report()[1].count(b'--- BLOODSH ERROR ') == 20)
    r = report('--clear'); check('report: --clear', r[0] == 0 and os.path.getsize(log) == 0 and b'No strict-mode refusals' in report()[1], r); check('report: --clear without a log', report('--clear', BLOODSH_REFUSED_LOG=log + '-none')[0] == 0 and not os.path.exists(log + '-none'))
    # Without the variable it is beside bloodsh.exe, also for `sh\bash.exe`. A path that isn't whole is one from the caller's folder.
    own = os.path.join(top, 'refusing'); os.makedirs(os.path.join(own, 'sh')); shutil.copytree(os.path.join(ROOT, 'tools'), os.path.join(own, 'tools')); shutil.copy(EXE, own); asbash = os.path.join(own, 'sh', 'bash.exe'); shutil.copy(SH, asbash)
    base = {k: v for k, v in BASE.items() if k != 'BLOODSH_REFUSED_LOG'}; base['BLOODSH_PIPE'] = NAME + '-none'; stop_host(NAME + '-none')
    run(asbash, [F, '-c', 'trap x EXIT'], base=base); run(asbash, [F, '-i'], base=base); t = read(os.path.join(own, 'refused.log')); check('refused.log: beside bloodsh.exe', t.count('source:   shell\n') == 1 and t.count('source:   sh-client\n') == 1, t); stop_host(NAME + '-none')
    for a in (['-c', 'trap x EXIT'], ['-i']): run(SH, [F, *a], env={'BLOODSH_REFUSED_LOG': 'here.log'})
    check('refused.log: a path from the folder', read(os.path.join(d, 'here.log')).count('--- BLOODSH') == 2, read(os.path.join(d, 'here.log'))); os.remove(os.path.join(d, 'here.log'))
    # Every fixed reason in the source is one that the log knows.
    known = open(os.path.join(ROOT, 'refused.blood'), encoding='utf-8').read(); missing = []
    for f in os.listdir(ROOT):
        if f.endswith('.blood') and f != '.blood' and not f.endswith('_tests.blood') and f != 'refused.blood':
            for l in re.findall(r'\bwhy: "((?:[^"\\$]|\\.|\$\$)*)" \}', open(os.path.join(ROOT, f), encoding='utf-8').read()):
                if ' ' in l and f'"{l}"' not in known: missing.append((f, l))
    kinds = re.search(r'(?s)\npub fn kind_of_step\(.*?\n}\n', open(os.path.join(ROOT, 'quick.blood'), encoding='utf-8').read())[0]; missing += [l for l in re.findall('"([^"]+)"', kinds) if f'"{l}"' not in known]
    check('refused.log: knows every reason', not missing and len(re.findall('of this kind', kinds)) > 8 and 'this kind of command' not in known, missing)

def command_lines():
    """Which words are for bloodsh and which are for Bash alone, and every kind of quotes."""
    put('script.sh', b'echo "$0 $1 $#"; cat; exit 6\n'); put('rc.sh', b'echo rc\n')
    for a in ['-c "echo hi"', '-c "echo \\"a b\\" c"', '-c "echo a\\\\\\\\b"', '-c "echo a""b"', "-c 'echo hi'", '-c pwd', '-c ls', '-c "echo hi" ', '  -c   "echo hi"', '-c "echo C:\\\\a\\\\b"', '-c "echo \'a\\"b\'"', '-c ""', '-c " "', '-c', '-c "echo hi', '-c "echo @x"', '-c @nope', '-c a*b', '-c "echo a\nb"', '-c "ls *.txt"',
              '-lc "echo hi"', '-l -c "echo hi; exit 3"', '-cl "echo hi"', '-c -l "echo hi"', '-lc "shopt login_shell; echo $LANG; pwd"', '--login -c "echo hi"',
              'script.sh arg1', './script.sh "a b" c', 'nope.sh', '-c "echo $0 $1" my0 my1', '-c "echo $0" x', '-e -c "false; echo no"', '-ec "false; echo no"', '-x -c "echo hi"', '-u -c "echo $nosuch"', '-o pipefail -c "false | true; echo $?"', '--norc -c "echo hi"', '--version', '-c "echo hi" --', '-n -c "echo hi"', '--rcfile rc.sh -i -c "echo hi" 2>nul', '-z', '-O extglob -c "echo hi"', '+e -c "echo hi"']:
        same(a)
        if a.startswith(('-c "', '-lc', '-l ')): same(a, exe=EXE)
    same('-s', data=b'echo from stdin; exit 4\n'); same('', data=b'echo from stdin\nexit 5\n'); same('-s a b', data=b'echo $1 $2\n'); same('script.sh x', data=b'typed\n')
    # Git's Bash cuts these at 8 KB. Here they are whole.
    for c, want in ((f'echo {"x" * 20000}', b''), (f'nosuch; echo {"x" * 20000}', b'/usr/bin/bash: line 1: nosuch: command not found\n'), (f'trap : EXIT; echo {"x" * 20000}', b''), (f'echo "$0" >&2; case x in [[.x.]]) echo {"x" * 20000};; esac', b'/usr/bin/bash\n')):
        r = run(SH, ['-c', c]); check('a long command: ' + c[:30], r == (0, b'x' * 20000 + b'\n', want), (r[0], len(r[1]), r[2]))
    same(['-c', 'x="' + 'y' * 7900 + '"; echo ${#x}; nosuch'])

def stdin():
    """What the caller has for a command gets there, all of it, and only if it reads."""
    blob = bytes(range(256)) * 300
    for c in ('cat', 'cat | wc -c', 'wc -c', 'cat -', 'head -1', 'head -1; cat', 'read x; echo "<$x>"', 'read x; echo "<$x>"; cat', 'while read l; do echo "<$l>"; done', 'grep hi', 'grep -c .', 'sort', 'sed s/h/j/', "awk '{print $1}'", 'tr a-z A-Z', 'xargs echo', 'tee', 'python -c "import sys; print(len(sys.stdin.buffer.read()))"',
              'case x in [[.x.]]) cat;; esac', 'echo no reader', 'ls | cat', 'x=$(cat); echo "[$x]"', 'cat a.txt - a.txt', '(cat)', 'cat | cat', 'bash -s', 'sort a.txt', 'cat < a.txt; cat', 'cat a.txt; cat', 'cat /dev/stdin', 'uniq -c', 'cut -c1', 'md5sum', 'cat << E\nx\nE\ncat', 'tail -1', 'nl', 'wc'):
        same(['-c', c], data=b'echo hi\nthere hi\n')
    for c in ('cat', 'wc -c', 'cat | md5sum', 'md5sum'):
        same(['-c', c], data=blob); same(['-c', c], data=b''); same(['-c', c], data=blob * 80)
    with open(os.path.join(d, 'a.txt'), 'rb') as f:
        f.seek(4)
        check('a file as input, from where it is', subprocess.run([SH, '-c', 'cat'], stdin=f, capture_output=True, env=BASE).stdout == open(os.path.join(d, 'a.txt'), 'rb').read()[4:])
    # Output shows while it runs, also of what never ends by itself.
    for c in ('echo a; sleep 1.5; echo b', 'case x in [[.x.]]) echo a; sleep 1.5; echo b;; esac', 'python -u -c "import time; print(1); time.sleep(1.5); print(2)"'):
        t = time.time(); p = subprocess.Popen([SH, '-c', c], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, env=BASE)
        p.stdout.readline(); first = time.time() - t; p.stdout.read(); p.wait(); p.stdout.close()
        check('shows at once: ' + c, first < 1.2 and time.time() - t > 1.4, first)

def variables():
    """Each call has its caller's variables, not those of the call that started the daemon."""
    for e in ({'FOO': 'bar'}, {'FOO': 'b\u00e4r \u65e5'}, {'FOO': ''}, {'FOO': 'a b;c"d\'e'}, {'FOO': 'other'}, {'foo': 'low'}, {'LANG': 'C'}, {'LC_ALL': 'C.UTF-8'}, {'TZ': 'UTC'}, {'HOME': d}, {'BASH_ENV': 'rc.sh'}, {'POSIXLY_CORRECT': '1'}, {'SHELLOPTS': 'errexit'}, {'PATH': r'C:\Windows\system32'}, {'BASH_FUNC_ls%%': '() { echo mine; }'}, {'MSYS2_ARG_CONV_EXCL': '*'}, {'SHELL': '/usr/bin/zsh'}):
        for c in ('echo "[$FOO] [$foo] $LANG $LC_ALL $HOME $SHELL"', 'case x in [[.x.]]) echo "[$FOO] $HOME"; false; echo $?;; esac', "python -c \"import os; print([os.environ.get(k) for k in ('FOO', 'HOME', 'TZ', 'LANG')])\"", 'env | grep -ia "^foo" | sort', 'ls | head -2', 'ls ~ | head -1', 'date +%H', 'echo ~', 'cmd /c echo hi'): same(['-c', c], env=e)
    # Bash keeps a PWD that leads to its folder, in any spelling: also `C:/...`, `C:\\...` and one through a link.
    f, link = d.replace('\\', '/'), os.path.join(top, 'link'); subprocess.run(['cmd', '/c', 'mklink', '/J', link, d], capture_output=True)
    # Your variables may hold secrets: only these are shown, and of all others a sum.
    put('vars.py', b"import os, sys, zlib\nfor k in sys.argv[1:]: os.environ.pop(k, 0)\nshow = 'PWD OLDPWD SHLVL TERM _'.split()\nprint([os.environ.get(k) for k in show], zlib.crc32(repr(sorted(x for x in os.environ.items() if x[0] not in (*show, 'PATH'))).encode()), len(os.environ))\n")
    P = 'python ' + f + '/vars.py'
    names = [None, '/tmp/' + os.path.relpath(d, os.environ['TEMP']).replace('\\', '/'), f, d, f.lower(), d.lower(), f + '/', d + '\\', f'/{f[0].lower()}{f[2:]}/.', link, link.replace('\\', '/'), '/c/nope', 'C:\\Windows', 'src', '.', '', '/']
    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(lambda a: same(['-c', a[1]], env={} if a[0] is None else {'PWD': a[0]}), [(p, c) for p in names for c in ('pwd; echo "$PWD"', 'case x in [[.x.]]) pwd;; esac', 'cd src; pwd', 'pwd | cat', P, 'cd src && ls && ' + P + ' SHLVL', f'echo a > ../name{names.index(p)}; pwd; echo a; realpath src', 'echo a; cd src; case x in [[.x.]]) pwd;; esac')]))
        # And it costs no Bash as long as the name does not show: a Windows program that Git Bash started has `C:/...`.
        list(ex.map(lambda a: check(f'PWD={a[0]} needs no Bash: {a[1]}', (r := run(SH, ['-c', a[1]], env={'PWD': a[0], 'BLOODSH_QUICK': 'only'}))[0] == 0 and r[1], r), [(p, c) for p in (f, d, link) for c in ('ls', 'cd src && ls', 'grep -rn foo src')]))
        # A program gets all that Bash would give it, whoever starts it.
        # (SHLVL is one more in a Bash that waited: it stays when its last program starts. So that is left out where one may do it.)
        N = P + ' SHLVL'
        list(ex.map(lambda a: same(['-c', a[1]], env=a[0]), [(e, c) for e in ({}, {'OLDPWD': '/c', 'SHLVL': '3', 'TERM': 'dumb'}, {'OLDPWD': 'C:\\Windows', 'SHLVL': 'x', '_': 'z'}, {'OLDPWD': 'C:/nope', 'TERM': ''}) for c in (P, 'cd src && ' + P, 'cd src/../src && ' + N, P + ' 2>&1', P + ' 2>/dev/null', 'cd src && ' + P + ' 2>&1', P + ' | cat', 'echo a; ' + N, 'cd src; ' + N, 'case x in [[.x.]]) ' + N + ';; esac')]))
    os.rmdir(link)
    same(['-c', 'echo $SHLVL'], env={'SHLVL': '5'}); same(['-c', 'echo $OLDPWD'], env={'OLDPWD': '/c'}); same(['-c', 'cd - '], env={'OLDPWD': '/c'})
    # `$SHELL` in a script means Bash: it must not come back here.
    for s in (SH, EXE, SH.replace('\\', '/'), 'bloodsh-sh.exe'):
        for c in ('$SHELL -c "echo ok"', 'case x in [[.x.]]) $SHELL -c "echo ok";; esac', 'python -c "import os; print(os.environ[\'SHELL\'])"; echo ok', 'python -c "import os; print(os.environ[\'SHELL\'])" | cat; echo ok'):
            r = run(SH, ['-c', c], env={'SHELL': s}); check(f'SHELL={s}: {c}', r[0] == 0 and r[1].endswith(b'ok\n') and b'bloodsh' not in r[1] and r[2] == b'', r)
        r = run(SH, '-e -c "echo $SHELL"', env={'SHELL': s}); check('SHELL for Bash alone', b'bloodsh' not in r[1] and b'bash' in r[1], r)
    put('script2.sh', b'echo "$0 $1 $#"; exit 6\n')
    # Made first: it changes the time of `..`, which all of these show.
    own = os.path.join(top, 'own'); os.mkdir(own)
    r = run(SH, ['-c', 'ls -la'], env={'BLOODSH_COMPACT': '1'}); full = run(SH, ['-c', 'ls -la'])
    check('BLOODSH_COMPACT', r[0] == 0 and 0 < len(r[1]) < len(full[1]) and full == run(BASH, ['-c', 'ls -la']), (r, full))
    stats = os.path.join(top, 'compact-stats.txt')
    r = run(SH, ['-c', 'ls -la'], env={'BLOODSH_COMPACT': '1', 'BLOODSH_STATS': stats})
    row = stats_rows(stats, 1)[0]; check('stats: compact bytes saved', r[0] == 0 and int(row[8]) > int(row[9]) > 0, (r, row))
    # `--compact` and a file beside the program say the same, and BLOODSH_COMPACT=0 beats them.
    short = r[1]
    for x in (SH, EXE): shutil.copy(x, own)
    for x in (SH, EXE):
        for a in ('--compact -c', '--compact --compact -c'): r = run(x, a + ' "ls -la"'); check(f'{a} {x}', r == (0, short, b''), r)
        r = run(x, '--compact -c "ls -la"', env={'BLOODSH_COMPACT': '0'}); check('BLOODSH_COMPACT=0 beats --compact', r == full, r)
        for a in ('-lc "echo hi; exit 3"', '-l -c "echo hi"', '-e -c "echo a; false; echo no"', '-c "echo $0 $1" x y', '-c "trap : EXIT; ls -la"', 'script2.sh a', '-c "echo --compact"', '-c'):
            want, r = run(BASH, a), run(x, '--compact ' + a); check('Bash never sees it: ' + a, r == want, (want, r))
    same('--compactx -c "echo hi"'); same('-l --compact -c "echo hi"')
    e = {'BLOODSH_PIPE': NAME + '-own'}; mine = os.path.join(own, 'bloodsh-sh.exe')
    check('no file, no change', run(mine, ['-c', 'ls -la'], env=e) == full)
    open(os.path.join(own, 'compact'), 'w').close()
    r = run(mine, ['-c', 'ls -la'], env=e); check('the file', r == (0, short, b''), r)
    r = run(mine, ['-c', 'ls -la'], env={**e, 'BLOODSH_COMPACT': '0'}); check('BLOODSH_COMPACT=0 beats the file', r == full, r)
    r = run(mine, ['-c', 'ls -la; echo e >&2; false'], env=e); check('code and stderr stay', r == (1, short, b'e\n'), r)
    big = run(mine, ['-c', 'cat a.txt; grep foo a.txt'], env=e); check('what a file holds stays', big == run(BASH, ['-c', 'cat a.txt; grep foo a.txt']), big)
    os.remove(os.path.join(own, 'compact')); check('and off again', run(mine, ['-c', 'ls -la'], env=e) == full)
    # As `sh\\bash.exe`, one folder below: with the same daemon, settings and tools, and without bloodsh.exe there as plain Bash.
    os.mkdir(os.path.join(own, 'sh')); asbash = os.path.join(own, 'sh', 'bash.exe'); shutil.copy(SH, asbash)
    stop_host(e['BLOODSH_PIPE']); check('sh\\bash.exe', run(asbash, ['-c', 'ls -la'], env=e) == full); check('and it has the daemon', host(e['BLOODSH_PIPE']))
    open(os.path.join(own, 'compact'), 'w').close(); r = run(asbash, ['-c', 'ls -la'], env=e); check('sh\\bash.exe: the file above', r == (0, short, b''), r); os.remove(os.path.join(own, 'compact'))
    os.mkdir(os.path.join(own, 'tools')); open(os.path.join(own, 'tools', 'ours.exe'), 'wb').write(open(sys.executable, 'rb').read())
    for c in ('command -v ours', 'trap : EXIT; command -v ours'): r = run(asbash, ['-c', c], env=e); check('sh\\bash.exe: tools above: ' + c, r[1].lower().endswith(b'/own/tools/ours\n'), r)
    for s in (asbash, asbash.replace('\\', '/'), asbash.upper(), '/' + asbash[0].lower() + asbash[2:-4].replace('\\', '/')):
        for c in ('$SHELL -c "echo ok"', 'trap : EXIT; echo $SHELL', 'python -c "import os; print(os.environ[\'SHELL\'])"; echo ok', 'python -c "import os; print(os.environ[\'SHELL\'])" | cat; echo ok'):
            r = run(asbash, ['-c', c], env={**e, 'SHELL': s}); check(f'SHELL={s}: {c}', r[0] == 0 and b'own' not in r[1].lower() and r[1].strip().endswith((b'ok', b'bash')) and r[2] == b'', r)
    stop_host(e['BLOODSH_PIPE'])
    stats = os.path.join(top, 'stats.txt')
    for c in ('echo hi', 'python say.py', 'case x in [[.x.]]) exit 3;; esac', 'trap : EXIT; exit 4'): run(SH, ['-c', c], env={'BLOODSH_STATS': stats})
    run(SH, ['-c', 'echo off'])
    rows = stats_rows(stats, 4); check('stats', len(rows) == 4 and all(r[1] == 'shell' and r[3] == '1' for r in rows) and sorted(r[5] for r in rows) == ['0', '0', '1', '1'], rows)

def life():
    """One daemon for all, only for this user, that ends by itself and takes everything with it."""
    tmp = os.path.join(os.environ['TEMP'], 'bloodsh')
    # Many at once, and the first of them start it.
    stop_host(); began = time.time() - 1
    with ThreadPoolExecutor(24) as ex: got = list(ex.map(lambda i: run(SH, ['-c', f'echo {i}; case x in [[.x.]]) echo {i} >&2; exit {i};; esac']), range(24)))
    check('24 at once', got == [(i, b'%d\n' % i, b'%d\n' % i) for i in range(24)], got)
    pid = host(); check('a daemon runs', pid)
    mine = [p for p in processes().values() if p['Name'] == 'bloodsh.exe' and p['ProcessId'] == pid]
    check('and is one', len(mine) == 1 and '--daemon' in mine[0]['CommandLine'], mine)
    t = time.time()
    with ThreadPoolExecutor(24) as ex: list(ex.map(lambda i: run(SH, ['-c', 'python -c "import time; time.sleep(1)"']), range(24)))
    check('side by side', time.time() - t < 10, time.time() - t)
    check('still the same one', host() == pid)
    sid = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, text=True).stdout.strip().split('"')[3]
    def rights(s):
        """Whether the list is protected, and its entries: the kind (0 allows) and for whom. As text, Windows may write `LA` for a user."""
        how, rev, there, acl, dflt = w.WORD(), w.DWORD(), w.BOOL(), ctypes.c_void_p(), w.BOOL()
        if not A.GetSecurityDescriptorControl(s, ctypes.byref(how), ctypes.byref(rev)) or not A.GetSecurityDescriptorDacl(s, ctypes.byref(there), ctypes.byref(acl), ctypes.byref(dflt)) or not there or not acl: return None
        aces = []
        for i in range(ctypes.cast(acl, ctypes.POINTER(w.WORD))[2]):
            a, t = ctypes.c_void_p(), w.LPWSTR()
            if not A.GetAce(acl, i, ctypes.byref(a)) or not A.ConvertSidToStringSidW(ctypes.c_void_p(a.value + 8), ctypes.byref(t)): return None
            aces.append((ctypes.cast(a, ctypes.POINTER(ctypes.c_ubyte))[0], t.value))
        return bool(how.value & 0x1000), aces
    def of_pipe(h):
        s = ctypes.c_void_p(); A.GetSecurityInfo(w.HANDLE(h), 6, 4, None, None, None, None, ctypes.byref(s)); return rights(s)
    def of_text(t):
        s = ctypes.c_void_p(); return A.ConvertStringSecurityDescriptorToSecurityDescriptorW(t, 1, ctypes.byref(s), None) and rights(s)
    want = (True, [(0, sid)])
    acl = with_pipe(NAME, of_pipe); check('the pipe is for this user only', acl == want, (acl, sid))
    check('that is what one looks like', of_text(f'D:P(A;;GA;;;{sid})') == want)
    for t in (f'D:(A;;GA;;;{sid})', f'D:P(D;;GA;;;{sid})', 'D:P', 'D:P(A;;GA;;;WD)', *(f'D:P(A;;GA;;;{sid})(A;;GR;;;{x})' for x in ('WD', 'BU', 'AU', 'SY', 'BA'))): check('and others are seen: ' + t, of_text(t) != want, of_text(t))
    admin = of_text('D:P(A;;GA;;;LA)'); check('LA is a user with a number', admin and admin[1][0][1].endswith('-500'), admin)
    # Rubbish on the pipe harms nobody.
    for b in (b'', b'x', b'\0' * 20, b'BSH1' + b'\xff' * 16, b'BSH1' + b'\0' * 16):
        def send(h, b=b): n = w.DWORD(); K.WriteFile(w.HANDLE(h), b, len(b), ctypes.byref(n), None); return True
        with_pipe(NAME, send)
    check('after rubbish', run(SH, ['-c', 'echo ok'])[1] == b'ok\n' and host() == pid)
    # The same work again and again needs no more handles.
    def work(n):
        with ThreadPoolExecutor(4) as ex: list(ex.map(lambda i: run(SH, ['-c', ('echo hi', 'case x in [[.x.]]) echo a >&2;; esac', 'python say.py', 'ls | head -2', 'trap : EXIT')[i % 5]]), range(n)))
        time.sleep(1.5)
    work(60); before = handles(pid); work(200); after = handles(pid)
    check('no handles left open', after - before < 25, (before, after))
    for c in ('cat a.txt | tee z | perl -pe 1', 'echo a > z; cat z | perl -pe 1', 'trap : EXIT; echo ' + 'x' * 9000): same(['-c', c]) if len(c) < 8000 else run(SH, ['-c', c])
    time.sleep(.5); left = [f for f in os.listdir(tmp) if f.startswith(f'{pid}-') and os.path.getmtime(os.path.join(tmp, f)) > began]; check('no files left', not left, left)  # An older one is from another program that had this number.
    # Who stops the caller stops the command, whoever runs it.
    for i, c in enumerate(('/usr/bin/sleep 43.{}; touch after{}', 'case x in [[.x.]]) sleep 43.{}; touch after{};; esac', 'trap : INT; sleep 43.{}; touch after{}', 'python -c "import time; time.sleep(43.{})" after{}', 'echo a > b{0}{1}; /usr/bin/sleep 43.{0}; touch after{1}')):
        c = c.format(f'{i}17', i); p = subprocess.Popen([SH, '-c', c], cwd=d, env=BASE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def there(): return [q for q in processes().values() if q['ProcessId'] != p.pid and f'43.{i}17' in (q['CommandLine'] or '') and 'powershell' not in q['Name']]
        end = time.time() + 8
        while not there() and time.time() < end: pass
        check('runs: ' + c, there()); p.kill(); p.communicate()
        end = time.time() + 5
        while there() and time.time() < end: pass
        check('is stopped with its caller: ' + c, not there(), there())
    # The `sleep` in the daemon has no process: what comes after it must not happen.
    P = [subprocess.Popen([SH, '-c', c], cwd=d, env=BASE, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for c in ('sleep 2; touch woke1', 'echo a > z; sleep 2; touch woke2', 'for i in 1 2 3; do sleep 1; done; touch woke3')]
    time.sleep(.8); [p.kill() for p in P]; [p.wait() for p in P]; time.sleep(3.5); woke = [f for f in os.listdir(d) if f.startswith('woke')]; check('a sleep ends with its caller', not woke, woke)
    # A reader that goes away stops it too.
    p = subprocess.Popen([SH, '-c', 'case x in [[.x.]]) while :; do echo line; done;; esac'], env=BASE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE); p.stdout.readline(); p.stdout.close()
    try: p.wait(10); ok = True
    except subprocess.TimeoutExpired: ok = False; p.kill()
    check('ends without a reader', ok)
    check('and the next one works', run(SH, ['-c', 'case x in [[.x.]]) echo ok;; esac'])[1] == b'ok\n')
    # What a command leaves running lives on, as with Bash, and nobody waits for it.
    for c in ('sleep 4 >/dev/null 2>&1 & echo now', '(sleep 4 &) >/dev/null 2>&1; echo now', 'nohup sleep 4 >/dev/null 2>&1 & echo now', 'echo a > z; sleep 4 >/dev/null 2>&1 & echo now'):
        t = time.time(); r = run(SH, ['-c', c]); check('returns at once: ' + c, r == (0, b'now\n', b'') and time.time() - t < 2, (r, time.time() - t))
    same(['-c', '(sleep 0.7; echo late > left.txt) >/dev/null 2>&1 & echo now']); time.sleep(1.5); check('the background', os.path.exists(os.path.join(d, 'left.txt')))
    # The daemon dies: in the middle of a command that is said, and never run twice.
    p = subprocess.Popen([SH, '-c', 'case x in [[.x.]]) echo x >> twice.txt; sleep 3;; esac'], cwd=d, env=BASE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    end = time.time() + 5
    while not os.path.exists(os.path.join(d, 'twice.txt')) and time.time() < end: time.sleep(.02)
    stop_host(); out = p.communicate(timeout=20)
    check('a lost daemon', p.returncode == 255 and b'lost' in out[1] and open(os.path.join(d, 'twice.txt')).read() == 'x\n', (p.returncode, out))
    check('and a new one', run(SH, ['-c', 'echo ok'])[1] == b'ok\n' and host() not in (None, pid)); stop_host()
    # Nobody there to help: Bash does it.
    lone = os.path.join(top, 'lone'); os.mkdir(lone); shutil.copy(SH, lone)
    r = run(os.path.join(lone, 'bloodsh-sh.exe'), ['-c', 'echo ok; echo e >&2; exit 3'], env={'BLOODSH_PIPE': NAME + '-none'}); check('without bloodsh.exe', r == (3, b'ok\n', b'e\n'), r)
    r = run(SH, ['-c', 'echo ok'], env={'BLOODSH_PIPE': 'off'}); check('without a pipe', r == (0, b'ok\n', b''), r)
    # Nobody calls: it ends, and so does the Bash that waits.
    e = {'BLOODSH_PIPE': NAME + '-idle', 'BLOODSH_IDLE_MS': '1500'}
    for _ in range(3): run(SH, ['-c', 'case x in [[.x.]]) echo hi;; esac'], env=e)
    pid = host(e['BLOODSH_PIPE']); run(SH, ['-c', 'case x in [[.x.]]) echo hi;; esac'], env=e); time.sleep(.8)
    kids = [q['ProcessId'] for q in processes().values() if q['ParentProcessId'] == pid and q['Name'] == 'bash.exe']
    check('has Bash waiting', pid and kids, (pid, kids)); check('ends when idle', gone(pid)); time.sleep(.3)
    left = [q for q in processes().values() if q['ProcessId'] in (pid, *kids) and q['Name'] in ('bash.exe', 'bloodsh.exe')]; check('nothing is left', not left, left)

def sudden_end():
    """A bloodsh that ends, or is ended, while it starts Bash leaves none behind."""
    # Only of those started here: other tests may be ending theirs at this moment.
    mine = set()
    def orphans(all): return {i for i, p in all.items() if p['Name'] == 'bash.exe' and '__bloodsh_e' in (p['CommandLine'] or '') and 'printf W' in p['CommandLine'] and p['ParentProcessId'] in mine and p['ParentProcessId'] not in all}
    def one(i):
        m = Mcp([EXE], env={'BLOODSH_PIPE': 'off'}); mine.add(m.p.pid); m.call('run', cmd='trap : INT; echo'); time.sleep(i % 40 / 1000)
        if i % 2: m.p.kill()
        else: m.p.stdin.close()
        m.p.wait(10)
    with ThreadPoolExecutor(WORKERS) as ex: list(ex.map(one, range(120)))
    time.sleep(1); left = orphans(processes()); check('no Bash without a bloodsh', not left, left)

def with_mcp():
    """An MCP server answers shells as well: one process, one memory."""
    e = {'BLOODSH_PIPE': NAME + '-mcp', 'BLOODSH_STATS': 'off', 'BLOODSH_QUICK': '0'}; name = e['BLOODSH_PIPE']
    m = Mcp([EXE], env=e); other = Mcp([EXE], env=e)
    try:
        m.call('run', cmd='grep -rn foo .', cwd=d); r = run(SH, ['-c', 'grep -rn foo .'], env=e)
        check('MCP hosts', host(name) == m.p.pid or host(name) == other.p.pid, (host(name), m.p.pid)); check('and answers', r == run(BASH, ['-c', 'grep -rn foo .']), r)
        with ThreadPoolExecutor(16) as ex:
            a = [ex.submit(m.call, 'run', cmd=f'echo m{i}; case x in [[.x.]]) echo y;; esac', cwd=d) for i in range(16)]; b = [ex.submit(run, SH, ['-c', f'echo s{i}; case x in [[.x.]]) echo y;; esac'], e) for i in range(16)]
            check('both at once', [x.result() for x in a] == [f'm{i}\ny\n' for i in range(16)] and [x.result()[1] for x in b] == [b's%d\ny\n' % i for i in range(16)])
        first, second = (m, other) if host(name) == m.p.pid else (other, m)
        # It ends with its client, but not before a shell has its answer.
        got = []; t = threading.Thread(target=lambda: got.append(run(SH, ['-c', 'case x in [[.x.]]) sleep 1; echo ok;; esac'], env=e))); t.start(); time.sleep(.5)
        first.close(); t.join(); check('a shell gets its answer', got == [(0, b'ok\n', b'')], got); check('the server is gone', first.p.poll() is not None)
        r = run(SH, ['-c', 'echo ok'], env={**e, 'BLOODSH_IDLE_MS': '1500'}); check('then a daemon does it', r[1] == b'ok\n' and host(name) not in (None, first.p.pid, second.p.pid), r)
    finally:
        for x in (m, other):
            if x.p.poll() is None: x.close()
    pid = host(name); check('and ends too', not pid or gone(pid))
    # One of `--strict-nobash` answers them too, and never starts Bash itself.
    e = {**e, 'BLOODSH_PIPE': NAME + '-mcp2'}; name = e['BLOODSH_PIPE']; no = {**e, 'BLOODSH_NOBASH': '0'}
    m = Mcp([EXE, '--strict-nobash'], env=e)
    try:
        m.call('run', cmd='grep -rn foo .', cwd=d)
        with Watch(m.p.pid) as w:
            for c in ('grep -rn foo .', 'a=(1 2); echo "${a[1]}"', 'python say.py; echo $?', 'echo "$BASH_VERSION ${BASH_VERSINFO[0]}"'): r = run(SH, ['--strict-nobash', '-c', c], env=e); b = run(BASH, ['-c', c], env=e); check(f'a strict server and a strict shell: {c}', r == b, (r, b))
            r = run(SH, ['--strict-nobash', '-c', 'trap : INT; echo no'], env=e); check('and what only Bash can do', r[0] == 199 and b'trap' in r[2], r)
            # Another caller may have Bash: it starts that itself, not the server.
            for _ in range(3): r = run(SH, ['-c', 'trap : EXIT; echo yes'], env=no); check('a strict server and a shell with Bash', r == (0, b'yes\n', b''), r)
            r = run(SH, ['-c', 'ls | head -2; python say.py'], env=no); check('which is as quick', r == run(BASH, ['-c', 'ls | head -2; python say.py']), r); time.sleep(.5)
        check('it is one process', host(name) == m.p.pid, (host(name), m.p.pid)); check('and that starts no Bash', w.n > 20 and not w.seen, (w.n, w.seen))
    finally:
        m.close()


def bloody():
    """`--bloody`: the bundled Blood tools answer first, `jq` is always there, and with `--strict-nobash` no Bash starts."""
    # Every bundled tool is there and answers `--version` itself.
    put('b.txt', b'foo bar\nfoo\n')
    named = [('rg', 'rg.exe'), ('awk', 'awk.exe'), ('jq', 'jq.exe')] + [(n, os.path.join('bloody', n + '.exe')) for n in ('sed', 'diff', 'wc', 'du', 'fd', 'bat', 'bcsv', 'btoml', 'sqlite3', 'sd', 'loc', 'fzf', 'bmd', 'bbench', 'bproto', 'bpm', 'bhash', 'sort', 'bgrep', 'b3sum')]
    for name, sub in named:
        x = os.path.join(ROOT, 'tools', sub)
        check(f'bloody: {name} is bundled', os.path.isfile(x), x)
        if os.path.isfile(x):
            r = subprocess.run([x, '--version'], capture_output=True, timeout=30)
            check(f'bloody: {name} --version', r.returncode == 0 and r.stdout, (r.returncode, r.stdout[:80], r.stderr[:80]))
    # The flag, the variable and the file, and 0 beating them: `wc --version` says whose wc answered.
    def wc_version(args, env):
        return run(SH, [*args, '--strict-nobash', '-c', 'wc --version'], env=env)
    r = wc_version([], {}); check('bloody: without it, wc is Git', r[0] == 0 and r[1].startswith(b'wc (GNU'), r)
    r = wc_version(['--bloody'], {}); check('bloody: the flag', r[0] == 0 and r[1].startswith(b'bwc '), r)
    r = wc_version([], {'BLOODSH_BLOODY': '1'}); check('bloody: the variable', r[0] == 0 and r[1].startswith(b'bwc '), r)
    r = wc_version(['--bloody'], {'BLOODSH_BLOODY': '0'}); check('bloody: 0 beats the flag', r[0] == 0 and r[1].startswith(b'wc (GNU'), r)
    # Test the flag file in an isolated copy so parallel test shards (e.g. `order` in package.sh) never observe ROOT/bloody.
    own = os.path.join(top, 'bloody-flag')
    os.makedirs(os.path.join(own, 'tools', 'bloody'))
    shutil.copy(EXE, own); shutil.copy(SH, own)
    shutil.copy(os.path.join(ROOT, 'tools', 'bloody', 'wc.exe'), os.path.join(own, 'tools', 'bloody', 'wc.exe'))
    own_sh, own_env = os.path.join(own, 'bloodsh-sh.exe'), {'BLOODSH_PIPE': NAME + '-bloody'}
    open(os.path.join(own, 'bloody'), 'w').close()
    try:
        r = run(own_sh, ['--strict-nobash', '-c', 'wc --version'], env=own_env); check('bloody: the file', r[0] == 0 and r[1].startswith(b'bwc '), r)
        r = run(own_sh, ['--strict-nobash', '-c', 'wc --version'], env={**own_env, 'BLOODSH_BLOODY': '0'}); check('bloody: 0 beats the file', r[0] == 0 and r[1].startswith(b'wc (GNU'), r)
    finally:
        stop_host(own_env['BLOODSH_PIPE'])
    # `jq` needs no flag: it is at the end of PATH for everyone.
    # PATH is this folder alone, so a jq from elsewhere on the machine's PATH (Chocolatey's, which prints CRLF) cannot win over the bundled tools/jq.exe this is testing.
    r = run(SH, ['--strict-nobash', '-c', "echo '{\"a\":7}' | jq -c .a"], env={'PATH': r'C:\Windows\System32'}); check('bloody: jq without it', r == (0, b'7\n', b''), r)
    r = run(SH, ['--bloody', '--strict-nobash', '-c', 'sort --version']); check('bloody: sort is bsort', r[0] == 0 and r[1].startswith(b'bsort '), r)
    r = run(SH, ['--strict-nobash', '-c', 'sort --version']); check('bloody: without it, sort is Git', r[0] == 0 and r[1].startswith(b'sort (GNU'), r)
    r = run(SH, ['--bloody', '--strict-nobash', '-c', "printf 'b\\na\\n' | sort -o sout.txt; cat sout.txt; sort -k2,2n b.txt"]); check('bloody: sort writes and keys', r == (0, b'a\nb\nfoo\nfoo bar\n', b''), r)
    # `b3sum` is bhash (BLAKE3 by default, its --version says so); `bgrep` is itself. `grep`, `cat` and
    # `find` are deliberately not remapped: bgrep takes rg's flags not grep's, bat is not cat (its -n/-A
    # spellings differ, -b/-v/-e/-t are errors), and fd's arguments are not find's. `md5sum` stays Git's:
    # bhash knows only blake3 and sha256.
    r = run(SH, ['--bloody', '--strict-nobash', '-c', 'b3sum --version']); check('bloody: b3sum is bhash', r[0] == 0 and r[1].startswith(b'bhash '), r)
    r = run(SH, ['--bloody', '--strict-nobash', '-c', 'bgrep --version']); check('bloody: bgrep is bgrep', r[0] == 0 and r[1].startswith(b'bgrep '), r)
    r = run(SH, ['--bloody', '--strict-nobash', '-c', 'grep --version | head -1']); check('bloody: grep is not bgrep', r[0] == 0 and not r[1].startswith(b'bgrep'), r)
    r = run(SH, ['--bloody', '--strict-nobash', '-c', 'md5sum --version | head -1']); check('bloody: md5sum is Git', r[0] == 0 and r[1].startswith(b'md5sum (GNU'), r)
    # Real work with `--bloody --strict-nobash`, and no Bash starts for it.
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
    with Watch(os.getpid(), host()) as seen:
        for c in ("echo '{\"a\":7}' | jq -c .a", "printf 'b\na\n' | sort", "printf 'x\ny\n' | wc -l; wc --version", "echo hello | sed 's/hello/hi/'", "diff a.txt b.txt; echo rc=$?", "printf 'one two\n' | awk '{print $2}'", 'grep -rn foo src', 'fd a.txt', 'du -s . | head -1', 'rg foo src | head -1', 'bhash --sha256 a.txt | head -c 16; echo', 'sha256sum a.txt | head -c 16; echo', 'b3sum a.txt | head -c 16; echo', 'bgrep -c foo a.txt', 'bat a.txt | head -1', 'sqlite3 :memory: "select 42;"', "echo hello | sd hello hi", 'loc . | head -3', 'fzf --version', 'bmd --version', 'bcsv --version', 'btoml --version', 'bbench --version', 'bproto --version', 'bpm --version', 'sort --version | head -1', "printf 'b\na\n' | sort -V"):
            r = run(SH, ['--bloody', '--strict-nobash', '-c', c])
            check(f'bloody strict: {c}', r[0] in (0, 1) and r[2] == b'', r)
        r = run(SH, ['--bloody', '--strict-nobash', '-c', 'export PATH="/c/nonexistent:$PATH"; echo ok']); check('bloody strict: our own tools first in PATH', r == (0, b'ok\n', b''), r)
    check('bloody strict: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    # Without it, the tools only Git has are not there: parity is the default.
    # PATH is this folder alone, as for jq above: a machine whose PATH already has the bundled tools
    # (an install with bloody on) must not make them appear without the flag.
    r = run(SH, ['--strict-nobash', '-c', 'fd --version'], env={'PATH': r'C:\Windows\System32'}); check('bloody: no fd without it', r[0] == 127, r)
    r = run(SH, ['--strict-nobash', '-c', 'bat --version'], env={'PATH': r'C:\Windows\System32'}); check('bloody: no bat without it', r[0] == 127, r)
    # `b3sum` is not a Git program to hijack: without `--bloody` it is whatever PATH has (here, nothing: 127, never 199).
    r = run(SH, ['--strict-nobash', '-c', 'b3sum --version'], env={'PATH': r'C:\Windows\System32'}); check('bloody: no b3sum without it', r[0] == 127, r)

def win_argv():
    """`bloodsh-sh.exe` reads its command line as Windows wrote it, not as MSYS2 rewrites it.

    Everything else in this file compares byte for byte with Git Bash under BLOODSH_MSYS_ARGV=1; here the
    default reading is used, where the two differ on purpose: a backslash stands unless it runs up to a quote.
    """
    bs = chr(92)
    E0 = {'BLOODSH_MSYS_ARGV': '0'}
    want = ('C:' + bs + 'bloodsh\n').encode()
    # Native, strict, and handed to Git Bash (which halved it in every path before this).
    for label, args, env in (
        ('native', ['-c', 'echo C:' + bs*2 + 'bloodsh'], E0),
        ('strict', ['--strict-nobash', '-c', 'echo C:' + bs*2 + 'bloodsh'], E0),
        ('to Git Bash', ['-c', 'trap : INT; echo C:' + bs*2 + 'bloodsh'], E0),
        ('no pipe', ['-c', 'echo C:' + bs*2 + 'bloodsh'], {**E0, 'BLOODSH_PIPE': 'off'}),
    ):
        r = run(SH, args, env=env); check(f'win argv ({label})', r == (0, want, b''), r)
    # Python gets its backslashes back, word for word.
    for cmd, out in (('python -c "print(\'C:' + bs*4 + '\')"', ('C:' + bs + '\n').encode()),
                     ('python -c "print(repr(\'C:' + bs*4 + '\'))"', ("'C:" + bs*2 + "'\n").encode())):
        r = run(SH, ['-c', cmd], env=E0); check(f'win argv: {cmd}', (r[0], r[1].replace(b'\r\n', b'\n'), r[2]) == (0, out, b''), r)  # Python's text stdout ends lines CRLF here
    # The Git reading is still there, byte for byte.
    for c in ('echo a' + bs + 'b', 'echo C:' + bs*2 + 'x', 'C:' + bs + 'a' + bs + 'b'):
        same(['-c', c], env={'BLOODSH_MSYS_ARGV': '1'})
    # A lone backslash at the end is a literal one, as in Git Bash, strict included.
    for args in (['-c', 'echo a ' + bs], ['--strict-nobash', '-c', 'echo a ' + bs], ['--strict-nobash', '-c', 'echo a' + bs]):
        r = run(SH, args, env=E0); check(f'win argv: trailing backslash {args}', r[0] == 0 and r[2] == b'', r)
    check("win argv: trailing backslash is Git's", run(SH, ['-c', 'echo a ' + bs], env=E0) == run(BASH, ['-c', 'echo a ' + bs]))
    # Quoted script words with Windows paths round-trip, strict included.
    put('win.sh', b'for a in "$@"; do echo "<$a>"; done\n')
    for pre in ([], ['--strict-nobash']):
        r = run(SH, [*pre, 'win.sh', 'C:' + bs + 'a b' + bs + 'c', 'C:' + bs + 'dir' + bs], env=E0)
        check(f'win argv: script paths {pre}', r == (0, ('<C:' + bs + 'a b' + bs + 'c>\n<C:' + bs + 'dir' + bs + '>\n').encode(), b''), r)
    # Nested `bash -c`, `rm -f`, and a quoted ${...:?}: none of it starts Git Bash.
    put('a.tmp', b'x')
    sub = os.path.join(top, 'winrm'); os.makedirs(sub)
    shutil.copy(EXE, os.path.join(sub, 'bloodsh.exe')); shutil.copy(SH, os.path.join(sub, 'bloodsh-sh.exe'))
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'], env=E0)
    with Watch(os.getpid(), host()) as seen:
        for c, out in (("bash -c 'echo C:" + bs*2 + "bloodsh'", want),
                       ('bash -c "printf \'%s' + bs + 'n\' \'a' + bs + 'b\'"', ('a' + bs + 'b\n').encode()),
                       ("echo '${MISSING:?boom}'", b'${MISSING:?boom}\n')):
            r = run(SH, ['--strict-nobash', '-c', c], env=E0); check(f'win argv strict: {c}', r == (0, out, b''), r)
        r = run(SH, ['--strict-nobash', '-c', 'rm -f a.tmp b.tmp'], env=E0)
        check('win argv: rm -f, one there one not', r == (0, b'', b'') and not os.path.exists(os.path.join(d, 'a.tmp')), r)
        # `rm -f` of the running shell and daemon themselves (what `sh build.sh` does): their names go, as Git's rm leaves them.
        r = subprocess.run([os.path.join(sub, 'bloodsh-sh.exe'), '--strict-nobash', '-c', 'rm -f bloodsh.exe bloodsh-sh.exe'], cwd=sub, env={**BASE, **E0, 'BLOODSH_PIPE': NAME + '-winrm'}, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        check('win argv: rm -f of the running exes', (r.returncode, r.stdout, r.stderr) == (0, b'', b'') and sorted(os.listdir(sub)) == ['bloodsh-sh.exe.moved', 'bloodsh.exe.moved'], (r.returncode, r.stdout, r.stderr, os.listdir(sub)))
    check('win argv: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    stop_host(NAME + '-winrm')

top = temp_dir('bloodsh-shell-'); d = os.path.join(top, 'w'); began = time.time()
def diffs():
    """`diff` in-process (pkg/diff): normal, unified, `-q` and the ignore flags byte for byte as Git's, and no Bash in strict mode."""
    put('da.txt', b'one\ntwo\nthree\nfour\nfive\nsix\nseven\n'); put('db.txt', b'one\nTWO\nthree\nfour\nfive\nSIX\nseven\neight\n')
    put('dc.txt', b'one\ntwo\nthree'); put('dd.txt', b'one\ntwo\nthree\n'); put('de.txt', b'')
    put('dw1.txt', b'x  y\n'); put('dw2.txt', b'x y\n'); put('di1.txt', b'X\n'); put('di2.txt', b'x\n')
    C = ['diff da.txt db.txt; echo $?', 'diff -u da.txt db.txt; echo $?', 'diff -U1 da.txt db.txt; echo $?', 'diff -U0 --label=A --label=B da.txt db.txt; echo $?',
         'diff -q da.txt db.txt; echo $?', 'diff -q da.txt da.txt; echo $?', 'diff -u dc.txt dd.txt; echo $?', 'diff dc.txt dd.txt; echo $?',
         'diff -u de.txt dd.txt; echo $?', 'diff de.txt dd.txt; echo $?', 'diff -i da.txt db.txt; echo $?', 'diff -b dw1.txt dw2.txt; echo $?',
         'diff -w dw1.txt dw2.txt; echo $?', 'diff -b -u --label=A --label=B dw1.txt dw2.txt; echo $?', 'diff -i di1.txt di2.txt; echo $?',
         'diff -i -u di1.txt di2.txt; echo $?', 'diff <(head -3 da.txt) <(head -4 da.txt); echo $?', 'diff -u --label=A --label=B <(head -3 da.txt) <(head -4 da.txt); echo $?',
         'diff -q <(head -3 da.txt) <(head -4 da.txt); echo $?', 'diff da.txt /dev/null; echo $?', 'diff -u --label=A --label=B da.txt /dev/null; echo $?']
    for c in C: same(['-c', c])
    want = [run(BASH, ['-c', c]) for c in C]
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
    with Watch(os.getpid(), host()) as seen:
        for c, b in zip(C, want):
            r = run(SH, ['--strict-nobash', '-c', c])
            check(f'diff strict: {c}', r == b, (b, r))
    check('diff strict: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))

def archives():
    """`tar`/`gzip`/`zstd` in-process: bloodsh archives read by Git's tar and the other way round, in strict mode with no Bash."""
    put('adir/a.txt', b'hello\nworld\n'); put('adir/sub/b.txt', b'sub file\n'); put('atop.txt', b'top\n')
    want_names = b'adir/\nadir/a.txt\nadir/sub/\nadir/sub/b.txt\natop.txt\n'
    for arch, mk, lst in (('a1.tar', 'tar -cf a1.tar adir atop.txt', 'tar -tf a1.tar'),
                          ('a2.tgz', 'tar -czf a2.tgz adir atop.txt', 'tar -tzf a2.tgz'),
                          ('a3.tar.zst', 'tar --zstd -cf a3.tar.zst adir atop.txt', 'tar -tf a3.tar.zst')):
        r = run(SH, ['--strict-nobash', '-c', mk]); check(f'archive: {mk}', r == (0, b'', b''), r)
        if not arch.endswith('.zst') or shutil.which('zstd'):
            r = run(BASH, ['-c', lst]); check(f'archive: Git lists {arch}', r == (0, want_names, b''), r)
        r = run(SH, ['--strict-nobash', '-c', lst]); check(f'archive: ours lists {arch}', r == (0, want_names, b''), r)
        out = arch.replace('.tar.zst', '').replace('.tgz', '').replace('.tar', '') + 'out'
        x = ('tar -xf ' if arch.endswith('.tar') else 'tar -xzf ') + arch + f' -C {out}' if not arch.endswith('.zst') else f'tar -xf {arch} -C {out}'
        r = run(SH, ['--strict-nobash', '-c', f'mkdir -p {out}; {x}'])
        check(f'archive: extract {arch}', r == (0, b'', b'') and open(os.path.join(d, out, 'adir', 'a.txt'), 'rb').read() == b'hello\nworld\n', r)
        if not arch.endswith('.zst') or shutil.which('zstd'):
            r = run(BASH, ['-c', f'mkdir -p {out}g; tar -xf {arch} -C {out}g']); check(f'archive: Git extracts {arch}', r[0] == 0 and open(os.path.join(d, out + 'g', 'atop.txt'), 'rb').read() == b'top\n', r)
    # The other way round: Git's archives in ours, and a verbose listing byte for byte.
    r = run(BASH, ['-c', 'tar -czf g1.tgz adir atop.txt']); check('archive: Git made g1.tgz', r[0] == 0, r)
    r = run(SH, ['--strict-nobash', '-c', 'tar -tzf g1.tgz']); check('archive: ours lists Git gz', r == (0, want_names, b''), r)
    same(['-c', 'tar -tvf g1.tgz'])
    # A long owner (18 chars, as on GitHub's runner): GNU's running width, not a fixed size column.
    import io as _io2, tarfile as _tf2
    with _tf2.open(os.path.join(d, 'longowner.tar'), 'w') as tf:
        for name, size in (('zero.txt', 0), ('twelve.txt', 12), ('big.txt', 123456)):
            info = _tf2.TarInfo(name); info.size = size; info.uname = 'runneradmin'; info.gname = '197121'; info.mtime = 1700000000
            tf.addfile(info, _io2.BytesIO(b'x' * size) if size else None)
    same(['-c', 'tar -tvf longowner.tar'])
    same(['-c', 'tar -cvf a4.tar adir | head -2'])
    r = run(SH, ['--strict-nobash', '-c', 'mkdir -p sg; tar -xzf g1.tgz -C sg --strip-components=1; cat sg/a.txt'])
    check('archive: strip components', r == (0, b'hello\nworld\n', b''), r)
    r = run(SH, ['--strict-nobash', '-c', 'tar -C adir -cf a5.tar a.txt sub; tar -tf a5.tar'])
    check('archive: -C create', r == (0, b'a.txt\nsub/\nsub/b.txt\n', b''), r)
    # gzip and zstd round trips, both directions, byte-frames from the other side decompressed here.
    for c in ("printf 'round trip\\n' | gzip -c | gunzip -c", "printf 'round trip\\n' | gzip -9 -c | zcat", 'gzip -c atop.txt | gunzip -c'):
        same(['-c', c])
    # zstdcat/unzstd are ours alone: Git Bash has no such commands to compare with.
    for c in ("printf 'round trip\\n' | zstd -c | zstdcat", "printf 'round trip\\n' | zstd -19 -c | unzstd -c"):
        r = run(SH, ['--strict-nobash', '-c', c]); check(f'archive: {c}', r == (0, b'round trip\n', b''), r)
    r = run(BASH, ['-c', "printf 'from git\\n' > gm.txt; gzip gm.txt; printf 'zgit\\n' > zg.txt; zstd -q -f zg.txt"])
    if shutil.which('zstd'):
        check('archive: Git made gm/zg', r[0] == 0, r)
        r = run(SH, ['--strict-nobash', '-c', 'zcat gm.txt.gz; zstdcat zg.txt.zst; gzip -t gm.txt.gz; echo t=$?; zstd -t zg.txt.zst; echo tz=$?'])
        check('archive: ours reads Git frames', r == (0, b'from git\nzgit\nt=0\ntz=0\n', b''), r)
    else:
        r = run(SH, ['--strict-nobash', '-c', 'zcat gm.txt.gz; gzip -t gm.txt.gz; echo t=$?'])
        check('archive: ours reads Git gzip frame', r == (0, b'from git\nt=0\n', b''), r)
    # In-place forms.
    put('gp.txt', b'gzip me\n')
    r = run(SH, ['--strict-nobash', '-c', 'gzip gp.txt; echo rc=$?; ls gp*'])
    check('archive: gzip in place', r == (0, b'rc=0\ngp.txt.gz\n', b''), r)
    r = run(SH, ['--strict-nobash', '-c', 'gunzip gp.txt.gz; echo rc=$?; ls gp*; cat gp.txt'])
    check('archive: gunzip in place', r == (0, b'rc=0\ngp.txt\ngzip me\n', b''), r)
    r = run(SH, ['--strict-nobash', '-c', 'zstd gp.txt; echo rc=$?; ls gp*'])
    check('archive: zstd keeps source', r == (0, b'rc=0\ngp.txt\ngp.txt.zst\n', b''), r)
    r = run(SH, ['--strict-nobash', '-c', 'zstd -d gp.txt.zst -o gp2.txt; echo rc=$?; cat gp2.txt'])
    check('archive: zstd -o decompress', r == (0, b'rc=0\ngzip me\n', b''), r)
    # What tries to leave the folder is refused and changes nothing.
    import io as _io, tarfile as _tf
    evil = os.path.join(d, 'evil.tar')
    with _tf.open(evil, 'w') as tf:
        data = b'evil\n'; info = _tf.TarInfo('../evil.txt'); info.size = len(data); tf.addfile(info, _io.BytesIO(data))
        info = _tf.TarInfo('/tmp/abs-evil.txt'); info.size = len(data); tf.addfile(info, _io.BytesIO(data))
    r = run(SH, ['--strict-nobash', '-c', 'mkdir -p evout; tar -xf evil.tar -C evout; echo rc=$?'])
    check('archive: traversal refused', r[0] == 0 and r[1].startswith(b'rc=') and r[1] not in (b'rc=0\n',) and not os.path.exists(os.path.join(d, 'evil.txt')), r)
    # zip and xz in-process (pkg/zip, pkg/xz): round-trips with Python's zipfile/lzma and Git's tar/xz.
    r = run(SH, ['--strict-nobash', '-c', 'zip -q -r z1.zip adir atop.txt; echo rc=$?'])
    check('zip: create', r == (0, b'rc=0\n', b''), r)
    import zipfile as _zf
    names = _zf.ZipFile(os.path.join(d, 'z1.zip')).namelist()
    check('zip: Python reads ours', names == ['adir/', 'adir/a.txt', 'adir/sub/', 'adir/sub/b.txt', 'atop.txt'] and _zf.ZipFile(os.path.join(d, 'z1.zip')).read('adir/a.txt') == b'hello\nworld\n', names)
    with _zf.ZipFile(os.path.join(d, 'py.zip'), 'w', _zf.ZIP_DEFLATED) as zz:
        zz.writestr('x.txt', 'ex contents\n'); zz.writestr('dir/y.txt', 'why contents\n')
    r = run(SH, ['--strict-nobash', '-c', 'unzip -p py.zip x.txt; echo rc=$?'])
    check('unzip: -p ours reads Python', r == (0, b'ex contents\nrc=0\n', b''), r)
    r = run(SH, ['--strict-nobash', '-c', 'mkdir -p zout; unzip -q -o -d zout py.zip; echo rc=$?; cat zout/x.txt zout/dir/y.txt'])
    check('unzip: -d ours reads Python', r == (0, b'rc=0\nex contents\nwhy contents\n', b''), r)
    r = run(SH, ['--strict-nobash', '-c', 'unzip -l z1.zip'])
    check('unzip: -l lists ours', r[0] == 0 and r[1].startswith(b'Archive:  z1.zip\n') and b'adir/a.txt' in r[1] and r[1].endswith(b'5 files\n'), r)
    r = run(SH, ['--strict-nobash', '-c', 'zip -q -j junk.zip adir/a.txt adir/sub/b.txt && zip -q -0 stored.zip atop.txt; echo rc=$?'])
    check('zip: -j and -0', r == (0, b'rc=0\n', b'') and _zf.ZipFile(os.path.join(d, 'junk.zip')).namelist() == ['a.txt', 'b.txt'] and _zf.ZipFile(os.path.join(d, 'stored.zip')).infolist()[0].compress_type == 0, r)
    import lzma as _lz
    r = run(SH, ['--strict-nobash', '-c', "printf 'round trip\\n' | xz -c | xz -dc; echo rc=$?; printf 'ours xz\\n' | xz -c > ours.xz; xz -t ours.xz; echo t=$?"])
    check('xz: round trip', r == (0, b'round trip\nrc=0\nt=0\n', b'') and _lz.decompress(open(os.path.join(d, 'ours.xz'), 'rb').read()) == b'ours xz\n', r)
    open(os.path.join(d, 'pylz.txt.xz'), 'wb').write(_lz.compress(b'from python lzma\n', format=_lz.FORMAT_XZ))
    r = run(SH, ['--strict-nobash', '-c', 'xz -dc pylz.txt.xz; echo rc=$?; xz -k atop.txt; xzcat atop.txt.xz'])
    check('xz: ours reads Python, -k and xzcat', r == (0, b'from python lzma\nrc=0\ntop\n', b''), r)
    if shutil.which('xz'):
        p = subprocess.run(['xz', '-dc', 'ours.xz'], cwd=d, capture_output=True)
        check('xz: Git xz reads ours', p.returncode == 0 and p.stdout == b'ours xz\n', p)
    r = run(SH, ['--strict-nobash', '-c', 'tar -cJf a1.tar.xz adir atop.txt; echo rc=$?'])
    check('tar -J: create', r == (0, b'rc=0\n', b''), r)
    if os.path.exists(os.path.join(GIT, 'usr', 'bin', 'tar.exe')):
        p = subprocess.run([os.path.join(GIT, 'usr', 'bin', 'tar.exe'), '-tJf', 'a1.tar.xz'], cwd=d, capture_output=True)
        check('tar -J: Git tar lists ours', p.returncode == 0 and p.stdout == want_names, p)
        p = subprocess.run([os.path.join(GIT, 'usr', 'bin', 'tar.exe'), '-cJf', 'g1.tar.xz', 'adir', 'atop.txt'], cwd=d, capture_output=True)
        check('tar -J: Git tar creates', p.returncode == 0, p)
    r = run(SH, ['--strict-nobash', '-c', 'tar -tJf g1.tar.xz; tar -tf a1.tar.xz; mkdir -p jout; tar -xJf g1.tar.xz -C jout; echo rc=$?; cat jout/atop.txt'])
    check('tar -J: ours reads both, autodetect', r == (0, want_names + want_names + b'rc=0\ntop\n', b''), r)
    with _zf.ZipFile(os.path.join(d, 'evil.zip'), 'w') as zz:
        zz.writestr('../evil.txt', 'evil\n'); zz.writestr('/abs.txt', 'abs\n')
    r = run(SH, ['--strict-nobash', '-c', 'mkdir -p evout; unzip -o -d evout evil.zip; echo rc=$?'])
    check('unzip: traversal refused', r[0] == 0 and b'rc=2\n' in r[1] and not os.path.exists(os.path.join(d, 'evil.txt')) and not os.path.exists(os.path.join(d, 'evout', 'evil.txt')), r)
    with _zf.ZipFile(os.path.join(d, 'evil-link.zip'), 'w') as zz:
        for nm, tgt in (('link', '/etc/passwd'), ('sub/link2', '../../evil.txt')):
            zi = _zf.ZipInfo(nm); zi.create_system = 3; zi.external_attr = 0o120777 << 16; zz.writestr(zi, tgt)
        zz.writestr('ok.txt', 'ok\n')
    r = run(SH, ['--strict-nobash', '-c', 'mkdir -p evlout; unzip -o -d evlout evil-link.zip; echo rc=$?'])
    check('unzip: symlink escape refused before writing', r[0] == 0 and b'rc=2\n' in r[1] and not os.path.lexists(os.path.join(d, 'evlout', 'link')) and not os.path.lexists(os.path.join(d, 'evlout', 'sub', 'link2')) and not os.path.lexists(os.path.join(d, 'evlout', 'ok.txt')), r)
    # None of the strict archive work above started Bash.
    want = run(BASH, ['-c', 'tar -tzf a2.tgz'])
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
    with Watch(os.getpid(), host()) as seen:
        for c in ('tar -tzf a2.tgz', 'zcat a2.tgz | tar -tf - | head -2', 'gzip -c atop.txt | gunzip -c', "printf 'x\n' | zstd -c | zstdcat", 'tar -cf a6.tar adir; tar -tf a6.tar', 'tar -cJf a7.tar.xz adir; tar -tJf a7.tar.xz | head -2', 'xz -dc atop.txt.xz'):
            r = run(SH, ['--strict-nobash', '-c', c]); check(f'archive strict: {c}', r[0] == 0 and r[2] == b'', r)
        time.sleep(1.5)
    check('archive strict: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    check('archive: strict list is Git list', run(SH, ['--strict-nobash', '-c', 'tar -tzf a2.tgz']) == want, want)

def git_in():
    """Read-only git in-process (pkg/git): byte parity with Git Bash in every repository state, and no Bash in strict mode for the forms it knows."""
    repo = os.path.join(d, 'repo')
    for sub in ('sub/deep', 'newdir/nested'):
        os.makedirs(os.path.join(repo, sub), exist_ok=True)
    GITEXE = os.path.join(GIT, 'cmd', 'git.exe')
    E = {**os.environ, 'GIT_AUTHOR_NAME': 'A U Thor', 'GIT_AUTHOR_EMAIL': 'a@x', 'GIT_COMMITTER_NAME': 'A U Thor', 'GIT_COMMITTER_EMAIL': 'a@x', 'GIT_AUTHOR_DATE': '1700000000 +0000', 'GIT_COMMITTER_DATE': '1700000000 +0000'}
    def G(*a, cwd=None):
        r = subprocess.run([GITEXE, *a], capture_output=True, timeout=60, cwd=cwd or repo, env=E)
        assert r.returncode == 0, (a, r.stdout, r.stderr)
        return r
    def q(x):
        return x if re.fullmatch(r"[A-Za-z0-9_./=:-]+", x) else "'" + x.replace("'", "'\"'\"'") + "'"
    def both(args, cwd=None):
        same(['-c', 'git ' + ' '.join(q(x) for x in args)], cwd=cwd or repo)
    put('repo/top.txt', b'one\n'); put('repo/sub/inner.txt', b'inner\n'); put('repo/sub/deep/d.txt', b'deep\n'); put('repo/crlf.txt', b'a\r\nb\r\n')
    G('init', '-q'); G('config', 'user.email', 'a@x'); G('config', 'user.name', 'A')
    branch = G('branch', '--show-current').stdout.decode().strip()
    G('add', '.'); G('commit', '-qm', 'first commit\n\nbody line')
    put('repo/top.txt', b'one\ntwo\n'); G('add', 'top.txt'); G('commit', '-qm', 'second subject')
    CLEAN = [['status', '--short'], ['status', '--porcelain'], ['rev-parse', 'HEAD'], ['rev-parse', '--short', 'HEAD'], ['rev-parse', '--short=2', 'HEAD'], ['rev-parse', '--short=12', 'HEAD'], ['rev-parse', '--abbrev-ref', 'HEAD'], ['rev-parse', '--show-toplevel'], ['rev-parse', '--git-dir'], ['rev-parse', '--show-prefix'], ['rev-parse', '--is-inside-work-tree'], ['rev-parse', '--is-bare-repository'], ['rev-parse', 'HEAD', 'HEAD'], ['branch'], ['branch', '--show-current'], ['log', '--oneline', '-2'], ['log', '-1', '--pretty=oneline'], ['log', '-1', '--format=%h %s'], ['log', '-1', '--format=%H'], ['log', '-1', '--pretty=%s'], ['log', '--format=%an <%ae> %at', '-1'], ['log', '--format=%P|%p|%cn|%ce', '-1'], ['log', '--format=%x41%x42', '-1'], ['log', '--oneline'], ['log', 'HEAD~1..HEAD', '--oneline', '-5'], ['log', '^HEAD~1', '--oneline'], ['ls-files'], ['ls-files', '--cached'], ['diff', '--name-only'], ['diff', '--cached', '--name-only'], ['diff'], ['diff', '--cached'], ['diff', '--stat'], ['diff', '--cached', '--stat'], ['diff', '--name-only', 'HEAD'], ['diff', '--name-status', 'HEAD'], ['diff', '--stat', 'HEAD'], ['diff', 'HEAD'], ['diff', 'HEAD~1', 'HEAD', '--name-only'], ['diff', 'HEAD~1', 'HEAD', '--stat'], ['diff', 'HEAD~1', 'HEAD'], ['status']]
    for cwd in (repo, os.path.join(repo, 'sub'), os.path.join(repo, 'sub', 'deep')):
        for a in CLEAN: both(a, cwd)
    # Detached HEAD.
    G('checkout', '-q', '--detach', 'HEAD')
    for a in (['branch'], ['branch', '--show-current'], ['rev-parse', '--abbrev-ref', 'HEAD'], ['status', '--short'], ['log', '--oneline', '-1']): both(a)
    G('checkout', '-q', branch)
    # A dirty tree: staged and unstaged changes, a deletion, collapsed untracked folders, an ignored
    # file, and a CRLF file changed in content.
    put('repo/top.txt', b'one\ntwo\nthree\n')
    put('repo/staged.txt', b'staged\n'); G('add', 'staged.txt')
    put('repo/sub/inner.txt', b'inner\nx\n'); G('add', 'sub/inner.txt')
    put('repo/newdir/a.txt', b'u\n'); put('repo/newdir/nested/b.txt', b'u2\n'); put('repo/untracked.txt', b'u\n')
    put('repo/ignored.log', b'i\n'); put('repo/.gitignore', b'*.log\n')
    os.remove(os.path.join(repo, 'sub', 'deep', 'd.txt'))
    put('repo/crlf.txt', b'a\r\nb\r\nc\r\n')
    DIRTY = [['status'], ['status', '--short'], ['status', '--porcelain'], ['status', '-s'], ['ls-files'], ['diff', '--name-only'], ['diff', '--name-status'], ['diff', '--stat'], ['diff', '--cached', '--name-only'], ['diff', '--cached', '--name-status'], ['diff', '--cached', '--stat'], ['diff', '--name-only', 'HEAD'], ['diff', '--name-status', 'HEAD'], ['diff', '--stat', 'HEAD'], ['diff', 'HEAD'], ['diff'], ['diff', '--cached']]
    for cwd in (repo, os.path.join(repo, 'sub'), os.path.join(repo, 'sub', 'deep')):
        for a in DIRTY: both(a, cwd)
    # Pathspecs (bare and after `--`) and `--shortstat` from root and subdirectories.
    PATHS = [['diff', 'top.txt'], ['diff', '--stat', 'top.txt'], ['diff', '--shortstat'], ['diff', '--shortstat', 'top.txt'], ['diff', '--stat', 'top.txt', 'crlf.txt'], ['diff', '--name-only', 'sub'], ['diff', '--name-status', 'sub/'], ['diff', '--', 'top.txt'], ['diff', '--stat', '--', 'nonexistent_path'], ['diff', 'nonexistent_path'], ['diff', 'top.txt', 'nonexistent_path'], ['diff', 'top.txt', 'HEAD'], ['diff', '--cached', '--', 'sub/inner.txt'], ['diff', '--cached', '--', 'staged.txt'], ['diff', 'HEAD', '--', 'top.txt'], ['diff', 'HEAD~1', 'HEAD', '--', 'sub'], ['diff', '--stat', '--shortstat'], ['diff', '--', '*.txt']]
    for a in PATHS: both(a, repo)
    for a in (['diff', 'inner.txt'], ['diff', '--stat', 'inner.txt'], ['diff', '--stat', './inner.txt'], ['diff', '--stat', '--', '.'], ['diff', '--stat', '--', '../top.txt'], ['diff', '--name-only', 'deep']): both(a, os.path.join(repo, 'sub'))
    for a in (['diff', 'd.txt'], ['diff', '--stat', 'd.txt'], ['diff', '--', 'd.txt'], ['diff', '--stat', '--', 'd.txt'], ['diff', '--stat', '--', '../../top.txt']): both(a, os.path.join(repo, 'sub', 'deep'))
    # 2>&1: the CRLF warnings and the diff itself both survive the merge, and pathspecs only warn for matched files.
    G('config', 'core.autocrlf', 'true')
    same(['-c', 'git diff 2>&1'], cwd=repo); same(['-c', 'git diff --name-only 2>&1'], cwd=repo)
    same(['-c', 'git diff --stat 2>&1'], cwd=repo); same(['-c', 'git diff --stat HEAD 2>&1'], cwd=repo)
    same(['-c', 'git diff --stat top.txt 2>&1'], cwd=repo); same(['-c', 'git diff --shortstat top.txt 2>&1'], cwd=repo)
    same(['-c', 'git diff --stat | head -5'], cwd=repo)
    at = '/' + repo[0].lower() + repo[2:].replace('\\', '/')
    same(['-c', f'git -C {at} status --short'], cwd=d)
    # In strict mode the known forms need no Bash at all (answers computed with Git Bash beforehand).
    STRICT = [['status', '--short'], ['rev-parse', 'HEAD'], ['rev-parse', '--short', 'HEAD'], ['branch', '--show-current'], ['log', '--oneline', '-2'], ['ls-files'], ['diff', '--name-only'], ['diff'], ['diff', '--stat'], ['diff', '--shortstat'], ['diff', 'top.txt'], ['diff', '--stat', 'top.txt'], ['diff', '--stat', 'top.txt', 'crlf.txt'], ['diff', '--name-only', 'sub'], ['diff', '--name-status', 'sub/'], ['diff', '--', 'top.txt'], ['diff', '--stat', '--', 'nonexistent_path'], ['diff', '--cached', '--name-only'], ['diff', '--cached', '--stat'], ['diff', '--cached', '--', 'sub/inner.txt'], ['diff', '--name-only', 'HEAD'], ['diff', '--name-status', 'HEAD'], ['diff', '--stat', 'HEAD'], ['diff', 'HEAD'], ['diff', 'HEAD', '--', 'top.txt'], ['diff', '--stat', 'HEAD~1', 'HEAD'], ['diff', 'HEAD~1', 'HEAD', '--', 'sub']]
    STRICT_SUB = [['diff', 'inner.txt'], ['diff', '--stat', 'inner.txt'], ['diff', '--stat', '--', '.']]
    want = {}
    for a in STRICT:
        cmd = 'git ' + ' '.join(q(x) for x in a); want[cmd] = run(BASH, ['-c', cmd], cwd=repo)
    want_sub = {}
    for a in STRICT_SUB:
        cmd = 'git ' + ' '.join(q(x) for x in a); want_sub[cmd] = run(BASH, ['-c', cmd], cwd=os.path.join(repo, 'sub'))
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
    with Watch(os.getpid(), host()) as seen:
        for a in STRICT:
            cmd = 'git ' + ' '.join(q(x) for x in a)
            r = run(SH, ['--strict-nobash', '-c', cmd], cwd=repo); check(f'git_in strict: {cmd}', r == want[cmd], (r, want[cmd]))
        for a in STRICT_SUB:
            cmd = 'git ' + ' '.join(q(x) for x in a)
            r = run(SH, ['--strict-nobash', '-c', cmd], cwd=os.path.join(repo, 'sub')); check(f'git_in strict sub: {cmd}', r == want_sub[cmd], (r, want_sub[cmd]))
        time.sleep(1.5)
    check('git_in strict: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    # Ambiguous arg that is both a revision and a working-tree file falls back to git.exe.
    repo_amb = os.path.join(d, 'repo_amb'); os.makedirs(repo_amb)
    G('init', '-q', cwd=repo_amb); G('config', 'user.email', 'a@x', cwd=repo_amb); G('config', 'user.name', 'A', cwd=repo_amb)
    put('repo_amb/HEAD', b'file named head\n'); G('add', 'HEAD', cwd=repo_amb); G('commit', '-qm', 'amb', cwd=repo_amb)
    put('repo_amb/HEAD', b'file named head 2\n')
    both(['diff', 'HEAD'], cwd=repo_amb); both(['diff', '--', 'HEAD'], cwd=repo_amb)
    # Binary change under --stat falls back to real git.exe cleanly with exact parity.
    repo_bin = os.path.join(d, 'repo_bin'); os.makedirs(repo_bin)
    G('init', '-q', cwd=repo_bin); G('config', 'user.email', 'a@x', cwd=repo_bin); G('config', 'user.name', 'A', cwd=repo_bin)
    put('repo_bin/data.bin', b'\x00\x01\x02'); G('add', 'data.bin', cwd=repo_bin); G('commit', '-qm', 'bin', cwd=repo_bin)
    put('repo_bin/data.bin', b'\x00\x01\x03\x04')
    both(['diff', '--stat'], cwd=repo_bin)
    # Single-file insertions-only, deletions-only, mixed, and 0-line empty file --stat parity.
    repo_st = os.path.join(d, 'repo_st'); os.makedirs(repo_st)
    G('init', '-q', cwd=repo_st); G('config', 'user.email', 'a@x', cwd=repo_st); G('config', 'user.name', 'A', cwd=repo_st); G('config', 'core.autocrlf', 'false', cwd=repo_st)
    put('repo_st/f.txt', b'a\nb\nc\n'); G('add', 'f.txt', cwd=repo_st); G('commit', '-qm', 'init', cwd=repo_st)
    put('repo_st/f.txt', b'a\nb\nc\nd\n'); both(['diff', '--stat'], cwd=repo_st)
    put('repo_st/f.txt', b'a\nb\n'); both(['diff', '--stat'], cwd=repo_st)
    put('repo_st/f.txt', b'a\nx\nc\nd\n'); both(['diff', '--stat'], cwd=repo_st)
    put('repo_st/empty.txt', b''); G('add', 'empty.txt', cwd=repo_st); both(['diff', '--cached', '--stat'], cwd=repo_st); both(['diff', '--stat', 'HEAD'], cwd=repo_st)
    # CRLF and lone-CR diff --stat/--shortstat parity with core.autocrlf=false.
    put('repo_st/lf.txt', b'a\nb\n'); G('add', 'lf.txt', cwd=repo_st); G('commit', '-qm', 'lf', cwd=repo_st)
    for label, raw in (('CRLF', b'a\r\nb\r\n'), ('loneCR+LF', b'a\rb\n'), ('loneCR', b'a\rb\r')):
        put('repo_st/lf.txt', raw)
        for sub in (['diff', '--stat'], ['diff', '--shortstat']):
            both(sub, cwd=repo_st)
            cmd = 'git ' + ' '.join(sub)
            want_c = run(BASH, ['-c', cmd], cwd=repo_st)
            got_c = run(SH, ['--strict-nobash', '-c', cmd], cwd=repo_st)
            check(f'git_in strict {label}: {cmd}', got_c == want_c, (got_c, want_c))
    # git rm --cached (staged deletion + untracked file at the same path).
    G('checkout', '--', 'lf.txt', cwd=repo_st)
    G('rm', '-q', '--cached', 'lf.txt', cwd=repo_st)
    for sub in (['status'], ['status', '--short'], ['status', '--porcelain']):
        both(sub, cwd=repo_st)
        cmd = 'git ' + ' '.join(sub)
        want_rm = run(BASH, ['-c', cmd], cwd=repo_st)
        got_rm = run(SH, ['--strict-nobash', '-c', cmd], cwd=repo_st)
        check(f'git_in strict rm --cached: {cmd}', got_rm == want_rm, (got_rm, want_rm))
    # A staged rename is git.exe's to describe (similarity scores), in either mode.
    G('checkout', '--', 'top.txt'); G('mv', 'top.txt', 'renamed.txt')
    for a in (['status', '--short'], ['diff', '--cached', '--name-status'], ['diff', '--cached', '--name-only'], ['diff', '--cached']): both(a)
    # A fresh repository with no commits yet, then its first staged file.
    repo2 = os.path.join(d, 'repo2'); os.makedirs(repo2)
    G('init', '-q', cwd=repo2)
    put('repo2/new.txt', b'n\n')
    for a in (['status', '--short'], ['branch'], ['branch', '--show-current'], ['ls-files'], ['rev-parse', 'HEAD'], ['log', '--oneline', '-1']): both(a, cwd=repo2)
    G('add', 'new.txt', cwd=repo2)
    for a in (['status', '--short'], ['diff', '--cached', '--name-only'], ['diff', '--cached']): both(a, cwd=repo2)
    # Bare repositories and no repository at all.
    G('init', '-q', '--bare', 'bare.git', cwd=d)
    for a in (['rev-parse', '--is-bare-repository'], ['rev-parse', '--is-inside-work-tree'], ['rev-parse', '--git-dir'], ['branch'], ['status', '--short'], ['ls-files']): both(a, cwd=os.path.join(d, 'bare.git'))
    G('clone', '-q', '--bare', repo, os.path.join(d, 'bare2.git'), cwd=d)
    for a in (['branch'], ['rev-parse', 'HEAD'], ['log', '--oneline', '-1'], ['log', '--format=%s', '-1']): both(a, cwd=os.path.join(d, 'bare2.git'))
    # Long `git status` with an up-to-date upstream tracking branch (in-process) and 1-commit-ahead (falls back cleanly to git.exe).
    repo_up = os.path.join(d, 'repo_up')
    G('clone', '-q', os.path.join(d, 'bare2.git'), repo_up, cwd=d)
    G('config', 'user.email', 'a@x', cwd=repo_up); G('config', 'user.name', 'A', cwd=repo_up)
    both(['status'], cwd=repo_up)
    want_up = run(BASH, ['-c', 'git status'], cwd=repo_up)
    check('git_in up-to-date status mentions upstream', b"Your branch is up to date with 'origin/" in want_up[1], want_up)
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'], cwd=repo_up)
    with Watch(os.getpid(), host()) as seen:
        got_up = run(SH, ['--strict-nobash', '-c', 'git status'], cwd=repo_up)
        check('git_in strict up-to-date status', got_up == want_up, (got_up, want_up))
        time.sleep(0.5)
    check('git_in strict up-to-date status: no Bash was started', not seen.seen, seen.seen)
    put('repo_up/ahead.txt', b'ahead\n'); G('add', 'ahead.txt', cwd=repo_up); G('commit', '-qm', 'ahead', cwd=repo_up)
    both(['status'], cwd=repo_up)
    want_ah = run(BASH, ['-c', 'git status'], cwd=repo_up)
    got_ah = run(SH, ['--strict-nobash', '-c', 'git status'], cwd=repo_up)
    check('git_in strict 1-commit-ahead status', got_ah == want_ah and b'is ahead of' in got_ah[1], (got_ah, want_ah))
    for a in (['status', '--short'], ['rev-parse', '--show-toplevel'], ['rev-parse', '--is-inside-work-tree']): both(a, cwd=d)


def jq_in():
    """`jq` in-process: the everyday subset byte-for-byte against the bundled bjq (the oracle, as in
    bloody()), in strict mode with no Bash, and unsupported forms falling back to it exactly."""
    BGen = os.path.join(ROOT, 'tools', 'jq.exe')
    check('jq_in: bundled jq is there', os.path.exists(BGen), BGen)
    if not os.path.exists(BGen): return
    put('j1.json', b'{"b":1,"a":[1,2,3]}\n'); put('j2.json', b'"second"\n')
    P32 = {'PATH': r'C:\Windows\System32'}
    def q(x):
        return x if re.fullmatch(r"[A-Za-z0-9_./=:-]+", x) else "'" + x.replace("'", "'\"'\"'") + "'"
    def oracle(args, inp):
        r = subprocess.run([BGen, *args], input=inp, capture_output=True, timeout=60, cwd=d)
        return r.returncode, r.stdout, r.stderr
    def cmp(args, inp=b'', strict=True, name=''):
        cmd = 'jq ' + ' '.join(q(x) for x in args)
        want = oracle(args, inp)
        got = run(SH, ['--strict-nobash', '-c', cmd] if strict else ['-c', cmd], env=P32, data=inp)
        check(name or cmd, got == want, (got, want))
    CASES = [
        (["-c", "."], b'{"a":7}'), (["-c", ".a"], b'{"a":7}'), (["."], b'[1,2]'),
        (["-r", ".a"], b'{"a":"hi"}'), (["-S", "."], b'{"b":1,"a":2}'),
        (["--tab", "."], b'{"a":[1]}'), (["--indent", "4", "."], b'{"a":[1]}'), (["--indent=0", "."], b'{"a":1}'),
        (["-n", "-c", "1,2"], b'ignored'), (["-s", "-c", "."], b'1 2 3'), (["-s", "-c", "length"], b'1 2'), (["-c", "."], b'-0.5'), (["-c", "."], b'-0.001'), (["-c", "."], b'-0.0000001'),
        (["-c", ".foo.bar"], b'{"foo":{"bar":9}}'), (["-c", ".foo"], b'{}'), (["-c", ".foo"], b'null'),
        (["-c", ".[0]"], b'[10,20]'), (["-c", ".[-1]"], b'[10,20]'), (["-c", ".[10]"], b'[10]'),
        (["-c", ".[]"], b'[1,2]'), (["-c", ".[]"], b'{"b":1,"a":2}'), (["-c", ".[1:3]"], b'[0,1,2,3,4]'),
        (["-c", ".[1:]"], b'[0,1,2]'), (["-c", ".[:2]"], b'[0,1,2]'), (["-c", ".[-2:]"], b'[0,1,2]'),
        (["-c", ".[1:3]"], b'"abcdef"'), (["-c", ".[1.5:2.5]"], b'[0,1,2,3]'),
        (["-c", '[.[]|.]'], b'[1,2]'), (["-c", '{a:.x,b:{c:.y}}'], b'{"x":1,"y":2}'),
        (["-c", '{a:(1,2)}'], b'null'), (["-c", '{a,b}'], b'{"a":1,"b":2}'),
        (["-c", "keys"], b'{"b":1,"a":2}'), (["-c", "keys_unsorted"], b'{"b":1,"a":2}'), (["-c", "keys"], b'[5,6]'),
        (["-c", "length"], b'"h\\u00e9llo"'), (["-c", "length"], b'{"a":1}'), (["-c", "length"], b'null'), (["-c", "length"], b'-1.5'),
        (["-c", "type"], b'[1]'), (["-c", "values"], b'null'), (["-c", "values,1"], b'null'),
        (["-c", "empty"], b'1'), (["-c", 'has("a")'], b'{"a":1}'), (["-c", "has(1)"], b'[9,9]'),
        (["-c", "not"], b'false'), (["-c", "not"], b'0'), (["-c", "tostring"], b'{"a":1}'), (["-c", "tojson"], b'"x"'),
        (["-c", "tonumber"], b'"1.50"'), (["-c", "first"], b'[3,4]'), (["-c", "last"], b'[3,4]'), (["-c", "first"], b'[]'),
        (["-c", "first(.[])"], b'[3,4]'), (["-c", "last(.[])"], b'[3,4]'), (["-c", "reverse"], b'[1,2,3]'),
        (["-c", "unique"], b'[3,1,3,2,1]'), (["-c", "sort"], b'[3,1,2]'), (["-c", "sort"], b'["b","a"]'),
        (["-c", "add"], b'[1,2,3]'), (["-c", "add"], b'[0.1,0.2]'), (["-c", "add"], b'[]'), (["-c", "add"], b'[null,1]'),
        (["-c", "add"], b'[{"a":1},{"b":2,"a":3}]'), (["-c", "min"], b'[3,1,2]'), (["-c", "max"], b'[3,1,2]'),
        (["-c", "flatten"], b'[[1,[2]],3]'), (["-c", 'join(",")'], b'["a",1,null,true]'),
        (["-c", 'split(",")'], b'"a,,b,"'), (["-c", 'split("")'], b'"h\\u00e9"'),
        (["-c", 'startswith("he")'], b'"hello"'), (["-c", 'endswith("lo")'], b'"hello"'),
        (["-c", 'contains("ell")'], b'"hello"'), (["-c", 'contains([2])'], b'[1,2,3]'),
        (["-c", 'contains({"a":{"b":1}})'], b'{"a":{"b":1,"c":2}}'),
        (["-c", "ascii_downcase"], b'"AbC\\u00c9"'), (["-c", "ascii_upcase"], b'"aBc"'),
        (["-c", "to_entries"], b'{"b":1,"a":2}'), (["-c", "from_entries"], b'[{"key":"a","value":1},{"key":"b","value":2}]'),
        (["-c", "map(.)"], b'[1,2]'), (["-c", "select(.>1)"], b'2'), (["-c", "select(.>1)"], b'1'),
        (["-c", ".[]|select(.>1)"], b'[1,2,3]'),
        (["-c", ".a==1"], b'{"a":1}'), (["-c", "1<2,2<=2,3>4"], b'null'),
        (["-c", "true and false"], b'null'), (["-c", "false or null"], b'null'),
        (["-c", ".a // 5"], b'{}'), (["-c", ".a // 5"], b'{"a":false}'), (["-c", ".a // 5"], b'{"a":3}'),
        (["-c", "-."], b'5'), (["-c", "-."], b'-0'), (["-c", "-."], b'0.0'),
        (["-c", ".a?"], b'5'), (["-c", ".[]?"], b'null'), (["-c", "(.a)?"], b'5'),
        (["-c", "."], b'1 2 {"a":1}'), (["-c", "."], b''),
        (["-e", "-c", ".a"], b'{"a":false}'), (["-e", "-c", ".a"], b'{"a":1}'), (["-e", "-c", "empty"], b'1'),
        (["-c", "."], b'1.50'), (["-c", "."], b'1e2'), (["-c", "."], b'1.50e2'), (["-c", "."], b'150e-2'),
        (["-c", "."], b'0e5'), (["-c", "."], b'0.0000001'), (["-c", "."], b'123456789012345678901234567890'),
        (["-c", "."], b'{"a":1,"a":2}'), (["-c", "keys"], b'{"a":1,"a":2}'),
        (["-c", ".", "j1.json"], b''), (["-c", ".a", "j1.json", "j2.json"], b''), (["-c", ".", "-"], b'42'),
        (["-c", ".[1:3]"], b'"abcdef"'), (["-c", "[1,2]|map(.==2)"], b'null'),
    ]
    for args, inp in CASES: cmp(args, inp)
    # The same fast path in ordinary shell mode (bundled jq resolved through the appended tools folder).
    for args, inp in CASES[:12]: cmp(args, inp, strict=False)
    # Outside the subset, the bundled jq answers exactly, errors and exit codes included.
    for args, inp in [
        (["-c", ".a"], b'5'), (["-c", ".[]"], b'null'), (["-c", "."], b'{bad'),
        (["-c", "nosuchfn"], b'1'), (["-c", "reduce .[] as $x (0; .+$x)"], b'[1]'),
        (["--arg", "x", "1", "-c", ".a"], b'{"a":1}'),
        (["-c", "range(3)"], b'null'), (["-c", 'test("a")'], b'"a"'), (["-c", "sort_by(.)"], b'[2,1]'),
        (["-c", "@csv"], b'[1,2]'), (["-c", "def f: .; f"], b'1'), (["-c", "."], b'[1e400,2]'),
        (["-c", "add"], b'[1e308,1e308]'), (["-c", "{.a}"], b'{"a":1}'), (["-c", ".[0:1]"], b'"abc"'),
    ]: cmp(args, inp)
    # And no Bash starts for the in-process forms in strict mode.
    STRICT = CASES[:10]
    wants = {}
    for args, inp in STRICT:
        cmd = 'jq ' + ' '.join(q(x) for x in args); wants[cmd] = oracle(args, inp)
    stop_host(); run(SH, ['--strict-nobash', '-c', 'echo'])
    with Watch(os.getpid(), host()) as seen:
        for args, inp in STRICT:
            cmd = 'jq ' + ' '.join(q(x) for x in args)
            got = run(SH, ['--strict-nobash', '-c', cmd], env=P32, data=inp)
            check(f'jq_in strict: {cmd}', got == wants[cmd], (got, wants[cmd]))
        time.sleep(1.5)
    check('jq_in strict: no Bash was started', not seen.seen and seen.n > 5, (seen.seen, seen.n))
    # 2>&1 keeps both streams: the values jq printed, then its error.
    mg = subprocess.run([BGen, '-c', '.[] , error'], input=b'[1,2]\n', capture_output=True, timeout=60, cwd=d)
    want_m = (mg.returncode, mg.stdout + mg.stderr, b'')
    got_m = run(SH, ['--strict-nobash', '-c', "jq -c '.[] , error' 2>&1"], env=P32, data=b'[1,2]\n')
    check('jq_in 2>&1 keeps both streams', got_m == want_m, (got_m, want_m))


PARTS = (answers, inner, natively, quotes, order, scripts, claude, strict, own_rg, allowed, refused, command_lines, stdin, variables, life, sudden_end, with_mcp, bloody, win_argv, diffs, archives, git_in, jq_in)
others, want = sys.argv[1:2] == ['not'], [a for a in sys.argv[1:] if a != 'not']
if set(want) - {f.__name__ for f in PARTS}: sys.exit(f'no such part: {want}')
try:
    put('a.txt', b'foo one\nbar two\nfoo three\n\nbaz\n'); put('n.csv', b'a,1\nb,2\nc,3\n'); put('crlf.txt', b'a\r\nb\r\n'); put('bin.dat', b'foo\0bar\nfoo\n'); put('bad.txt', b'foo \xff\n'); put('uni.txt', 'caf\u00e9 foo\n\u65e5\u672c\n'.encode())
    put('src/m.py', b'import os\n# foo\n'); put('src/deep/z.py', b'foo = 1\n'); put('sp ace/f g.txt', b'sp foo\n'); put('caf\u00e9/x.txt', b'x\n')
    put('say.py', b'import sys\nprint("out")\nprint("err", file=sys.stderr)\n')
    put('loop.py', b'import os, sys\ni = 0\ntry:\n    while True: print("line", i); i += 1\nexcept OSError: os._exit(3)\n')
    for f in PARTS:
        if want and (f.__name__ in want) == others: continue
        t = time.time(); f(); print(f'  {f.__name__}: {time.time() - t:.0f} s', flush=True)
finally:
    for n in ('', '-none', '-idle', '-mcp', '-mcp2', '-own'): stop_host(NAME + n)
print(f'{checks[0] - len(bad)}/{checks[0]} checks of the shell passed ({" ".join(sys.argv[1:]) or "all"}), {time.time() - began:.0f} s')
sys.exit(bool(bad))
