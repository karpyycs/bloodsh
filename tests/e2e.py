"""Runs bloodsh.exe as an agent would. Usage: python tests/e2e.py [path to bloodsh.exe]"""
import atexit, ctypes, json, os, re, shutil, subprocess, sys, tempfile, time, winreg
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Mcp, stats_rows, remove, temp_dir
from watch_bash import Watch

EXE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'bloodsh.exe')
BEGAN = time.time() - 1
m = Mcp([EXE])
bad = []


def check(name, ok, seen=''):
    print('ok  ' if ok else 'FAIL', name, '' if ok else ascii(seen)[:300])
    if not ok:
        bad.append(name)


def timed(*a, **k):
    t = time.perf_counter()
    r = m.call(*a, **k)
    return r, time.perf_counter() - t


def alive(secs):
    """Whether a `sleep <secs>` started by a test is still running."""
    q = "Get-CimInstance Win32_Process -Filter \"Name='sleep.exe'\" | % CommandLine"
    out = subprocess.run(['powershell', '-NoProfile', '-Command', q], capture_output=True, text=True).stdout
    return any(line.rstrip().endswith(str(secs)) for line in out.splitlines())


def basics():
    names = [t['name'] for t in m.req('tools/list')['result']['tools']]
    check('two tools', names == ['run', 'run_batch'], names)

    r = m.call('run', cmd='echo hi')
    check('plain output', r == 'hi\n', r)
    r = m.call('run', cmd='ls /nope; exit 3')
    check('exit code and stderr', r.endswith('[exit 3]') and 'No such file' in r, r)
    r = m.call('run', cmd='true')
    check('no output', r == '[no output]', r)
    r = m.call('run', cmd='pwd', cwd='C:\\Windows')
    check('working folder', r == '/c/Windows\n', r)
    r = m.call('run', cmd='rg --version | head -1; type grep | head -1; echo "path /b" | grep -c /b')
    check('search tools are there', re.match(r'(b?grep|ripgrep) .*\ngrep is a function\n1\n$', r), r)
    r = m.call('run', cmd='pwd', cwd='C:\\nope')
    check('missing folder explains itself', 'could not start' in r, r)
    r = m.call('run', cmd="printf 'caf\\xc3\\xa9 \\xff \"q\" \\\\ \\t|'")
    check('odd bytes and quotes', r == 'caf\u00e9 \ufffd "q" \\ \t|', r)
    r = m.call('run', cmd="cat <<'E'\n$HOME `x` \"y\" 'z'\nE")
    check('heredoc is untouched', r == '$HOME `x` "y" \'z\'\n', r)
    r = m.call('run', cmd="echo '" + 'x' * 60000 + "' | wc -c")
    check('60,000 character command', r.strip() == '60001', r)
    # As an agent gets it: Antigravity files away a reply over about 9 KB.
    real = Mcp([EXE], env={'BLOODSH_PLAIN': ''})
    for cmds in (['seq 1 3000'] * 12, ['echo hi'] + ['cat main.blood'] * 8, ['seq 1 1600'], ['cat main.blood'] * 20):
        r = real.req('tools/call', {'name': 'run_batch', 'arguments': {'cmds': cmds, 'cwd': os.getcwd()}})
        size = len(json.dumps(r, separators=(',', ':'), ensure_ascii=False).encode())
        check(f'{len(cmds)} long outputs fit one reply', size < 9200, size)
        check(f'{len(cmds)} long outputs use the room', len(cmds) == 1 or size > 7000, size)
    roomy = Mcp([EXE], client='opencode', env={'BLOODSH_PLAIN': ''})
    r = roomy.call('run_batch', cmds=[f'sed -n 1,{n}p main.blood' for n in range(100, 200, 10)], cwd=os.getcwd())
    check('opencode gets a longer reply', 12000 < len(r) < 16000, len(r))
    got, cmd = '', 'cat quick.blood'
    for _ in range(40):
        r = real.call('run', cmd=cmd, cwd=os.getcwd())
        more = re.search(r'\[cut after line (\d+) of \d+, next: (.*)\]\n$', r)
        got += r[:more.start()] if more else r
        n = got.count('\n')
        cmd = more[2] if more else f"sed -n '{n + 1},{n + 200}p' quick.blood"
        if r == '[no output]':
            break
    whole = open('quick.blood', encoding='utf-8', newline='').read()
    check('a long file can be read on from each cut', got == whole + '[no output]', len(got))
    r = real.call('run', cmd='mkdir -p a/long/one; touch a/long/one/x a/long/one/y a/long/one/z; find a -type f | sort; find a -type f | sort | tail -1', cwd=temp_dir('bloodsh-e2e-'))
    check('a list names its folder once', r == 'a/long/one/:\n x\n y\n z\n z\n', r)
    # Compact runs BEFORE fit(): a ~10 KB ls -la or grep -rn that compacts under 8.9 KB returns uncut.
    cd = temp_dir('bloodsh-compact-uncut-')
    for i in range(160):
        open(os.path.join(cd, f'item_{i:03d}.txt'), 'w').write('x\n')
    r_ls = real.call('run', cmd='ls -la', cwd=cd)
    check('10 KB ls -la compacts under 8.9 KB uncut', '[... ' not in r_ls and 'item_000.txt' in r_ls and 'item_159.txt' in r_ls and len(r_ls) < 8900, (len(r_ls), r_ls[:160]))
    gd = os.path.join(cd, 'src', 'components', 'deep', 'module')
    os.makedirs(gd, exist_ok=True)
    open(os.path.join(gd, 'very_long_component_filename.py'), 'w').write(''.join(f'hit_token = {i}\n' for i in range(180)))
    r_gr = real.call('run', cmd='grep -rn hit_token src', cwd=cd)
    check('10 KB grep -rn compacts under 8.9 KB uncut', '[... ' not in r_gr and '1:hit_token = 0' in r_gr and '180:hit_token = 179' in r_gr and len(r_gr) < 8900, (len(r_gr), r_gr[:160]))
    # BLOODSH_PLAIN=1 leaves compacting completely off.
    r_plain = m.call('run', cmd='ls -la', cwd=cd)
    check('BLOODSH_PLAIN=1 does not compact 10 KB ls -la', ' cut, full output:' in r_plain, r_plain[:200])
    r = m.call('run', cmd='if then')
    check('syntax error', 'syntax error' in r and '[exit 2]' in r, r)


def stats():
    path = os.path.join(temp_dir('bloodsh-e2e-'), 'stats.txt')
    env = {'BLOODSH_STATS': path}
    show = lambda *a: subprocess.run([EXE, '--stats', *a], env={**os.environ, **env}, capture_output=True, text=True, encoding='utf-8').stdout
    check('stats before any call', 'Nothing yet' in show(), show())
    apps = [Mcp([EXE], client=c, env=env) for c in ('opencode', 'antigravity')]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda i: apps[i % 2].call('run', cmd='echo hi', cwd='C:\\Windows'), range(200)))
    apps[0].call('run_batch', cmds=['seq 1 20000', 'false', 'awk "BEGIN{print 1}" | bash -c cat'], cwd='C:\\Windows')
    lines = ['\t'.join(r) for r in stats_rows(path, 201)]
    check('one whole line per call', len(lines) == 201 and all(len(x.split('\t')) == 12 for x in lines), lines[-2:])
    check('no commands in it', not re.search('echo|seq|awk', open(path).read()))
    out = show()
    check('stats page', all(x in out for x in ('203 commands in 201 calls (2 turns avoided, 1 batches', '1 failed, 0 out of time, 1 long outputs cut', 'opencode', 'antigravity', 'Windows', 'smaller')), out)
    check('stats for a day', '(24h)' in show('24h') and '203 commands' in show('24h'), show('24h'))
    for a in apps: a.close()
    # `--clear` empties the log and the one before it, and says so again when already empty.
    open(path + '.old', 'w').close()
    clear = lambda: subprocess.run([EXE, '--stats', '--clear'], env={**os.environ, **env}, capture_output=True, text=True, encoding='utf-8')
    r = clear()
    check('stats --clear', r.returncode == 0 and r.stdout == 'Cleared.\n' and not os.path.exists(path) and not os.path.exists(path + '.old'), (r.returncode, r.stdout, r.stderr))
    check('stats after --clear', 'Nothing yet' in show(), show())
    r = clear()
    check('stats --clear when empty', r.returncode == 0 and r.stdout == 'Cleared.\n', (r.returncode, r.stdout, r.stderr))
    r = subprocess.run([EXE, '--stats', '--bogus'], env={**os.environ, **env}, capture_output=True, text=True, encoding='utf-8')
    check('stats usage names --clear', r.returncode == 2 and 'bloodsh --stats [24h|7d|all|--clear]' in r.stdout, (r.returncode, r.stdout, r.stderr))


def hangs():
    r, t = timed('run', cmd='sleep 47 & echo hi')
    check('background program does not hold the call', r == 'hi\n' and t < 2, (r, t))
    check('and it ends with the call', not alive(47))
    r, t = timed('run', cmd='sleep 6 & echo hi', keep=True)
    check('keep returns at once', r == 'hi\n' and t < 2, (r, t))
    check('keep leaves it running', alive(6))
    r, t = timed('run', cmd='sleep 5; echo no', keep=True, timeout_ms=600)
    check('keep in the foreground is let go', 'left on' in r and t < 2, (r, t))
    r, t = timed('run', cmd='echo code 12; sleep 3; echo in', keep=True, timeout_ms=1000)
    check('a login that waits shows its code', r.startswith('code 12\n[still running') and t < 2.5, (r, t))
    time.sleep(3)
    r = m.call('run', cmd=f"cat '{re.search(r'output: (.*)]', r)[1]}'")
    check('and finishes later', r == 'code 12\nin\n', r)
    r, t = timed('run', cmd='cat; echo eof')
    check('input is empty, not awaited', r == 'eof\n' and t < 2, (r, t))
    r, t = timed('run', cmd='python -c "input()"; echo done')
    check('python input() is not awaited', 'done' in r and t < 3, (r, t))
    r, t = timed('run', cmd='echo start; sleep 48; echo no', timeout_ms=700)
    check('time limit keeps earlier output', r.startswith('start\n[stopped after 700 ms]') and 'keep: true' in r and t < 2, (r, t))
    check('time limit ends the program', not alive(48))


def seen_before():
    """Bugs that were there once."""
    d = temp_dir('bloodsh-once-')
    put = lambda name, text: open(os.path.join(d, name), 'w', newline='\n').write(text)
    look = lambda name: open(os.path.join(d, name)).read()
    b = Mcp([EXE], client='kimi-code', env={'BLOODSH_PLAIN': ''})
    run = lambda cmd, ms=20000: b.call('run', cmd=cmd, cwd=d, timeout_ms=ms)
    put('bytes.py', "import sys; sys.stdout.buffer.write(b'\\xff' * 9000)")
    check('a long line of bytes that are no text', '[... ' in run('python bytes.py') and run('echo hi') == 'hi\n')
    put('child.py', "import os, time; open('pid', 'w').write(str(os.getpid())); time.sleep(20)")
    put('parent.py', "import subprocess, sys; subprocess.run([sys.executable, 'child.py'])")
    run('echo x | python parent.py', 2500)
    time.sleep(.5)
    out = subprocess.run(['tasklist', '/FI', 'PID eq ' + look('pid')], capture_output=True, text=True).stdout
    check('the time limit ends what a piped program started', 'python' not in out.lower(), out)
    os.mkdir(os.path.join(d, 'find'))
    put('find/list', 'src/lib/a.c\nsrc/lib/b.c\nsrc/lib/c.c\n')
    check('a file is shown as it is', run('head -3 find/list') == look('find/list'), run('head -3 find/list'))
    put('a.txt', 'foo\n'); put('b.txt', 'foo\n')
    k = ctypes.windll.kernel32; k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(os.path.join(d, 'b.txt'), 0x80000000, 1, None, 3, 0, None)
    run("sed -i 's/foo/foobar/' a.txt b.txt")
    check('sed -i changes a file once when the next is locked', look('a.txt') == 'foobar\n', look('a.txt'))
    k.CloseHandle(ctypes.c_void_p(h))
    put('desktop.ini', '[x]\nfoo=1\n'); subprocess.run(['attrib', '+s', '+h', os.path.join(d, 'desktop.ini')])
    r = run('grep -rl foo .')
    check('grep passes a system file', sorted(r.split()) == ['./a.txt', './b.txt', './child.py', './desktop.ini'][:2] + ['./desktop.ini'], r)
    check('kimi gets a longer reply', len(b.call('run_batch', cmds=['seq 1 1500'] * 5, cwd=d)) > 9500)
    b.close()


def children(pid, name='bash.exe'):
    """The programs that process started and that still run."""
    q = f"Get-CimInstance Win32_Process -Filter \"ParentProcessId={pid} and Name='{name}'\" | % ProcessId"
    return [int(x) for x in subprocess.run(['powershell', '-NoProfile', '-Command', q], capture_output=True, text=True).stdout.split()]


# Each needs Bash, and must come out the same from one that waited and from one started for it.
WARM = ['case x in [[.x.]]) exit 7;; esac', 'if', 'echo a\nif x', 'x=(1 2', 'case x in [[.x.]]) (exit 300);; esac', 'case x in [[.x.]]) foo_no; echo $? $LINENO;; esac', 'set -u; case x in [[.x.]]) echo $nope;; esac; echo z',
        'case x in [[.x.]]) exec echo hi;; esac', 'case x in [[.x.]]) cat; read y; echo "$? [$y]";; esac', 'case x in [[.x.]]) echo é ü 日本;; esac', 'case x in [[.x.]]) kill $$;; esac', 'case x in [[.x.]]) echo a >&2; echo b; echo c >&2;; esac',
        'echo a } ; case x in [[.x.]]) echo b;; esac', 'case x in [[.x.]]) cat <<E;; esac\nhi $((1+1))\nE', 'set -x; case x in [[.x.]]) echo hi;; esac', 'trap "echo bye" INT; echo hi', 'case x in [[.x.]]) cd /nope; echo $?;; esac',
        'f() { return 3; }; f; case $? in [3]) (sleep .1; echo late) & wait; echo $?;; esac', 'case x in [[.x.]]) printf "%s\\n" "a  b" | cat;; esac', '# only this', 'case x in [[.x.]]) echo hi;; esac \\', 'printf() { echo no; }; case x in [[.x.]]) echo hi;; esac']


def warm():
    """Bash that waits ahead of time must be no different from one started for the command."""
    d = temp_dir('bloodsh-warm-'); a = Mcp([EXE]); off = Mcp([EXE], env={'BLOODSH_QUICK': 'off'})
    run = lambda cmd, **k: (time.sleep(.15), a.call('run', cmd=cmd, cwd=d, **k))[1]
    only = Mcp([EXE], env={'BLOODSH_QUICK': 'only'}); own = [c for c in WARM if '[[.x.]]' in c and only.call('run', cmd=c, cwd=d) != 'needs bash\n[exit 199]']; only.close()
    check('what is tried here needs Bash', not own, own)
    run('echo'); time.sleep(.5)
    check('native runs start no Bash', children(a.p.pid) == [], children(a.p.pid))
    run('case x in [[.x.]]) echo hi;; esac'); time.sleep(.5)
    check('a few wait', 1 <= len(children(a.p.pid)) <= 4, children(a.p.pid))
    t = []
    for _ in range(10):
        time.sleep(.1); s = time.perf_counter(); a.call('run', cmd='case x in [[.x.]]) echo ok;; esac', cwd=d); t.append(time.perf_counter() - s)
    check('one that waits is quick', sorted(t)[4] < .012, t)
    run('cd /c; X=1; export Y=2; f() { echo f; }; alias q=ls; set -eu -o pipefail; shopt -s nullglob; umask 077; case x in [[.x.]]) true;; esac')
    see = 'case x in [[.x.]]) pwd; echo "[$X][$Y][$-][$OLDPWD][$SECONDS][$#]"; type f q 2>&1; shopt nullglob; umask; set -o | grep pipefail;; esac'
    norm_s = lambda s: re.sub(r'(\[\]\[\]\[[a-zA-Z]+\]\[\]\[)[01](\]\[0\])', r'\g<1>0\g<2>', s)
    want = norm_s(off.call('run', cmd=see, cwd=d))
    got = [run(see) for _ in range(4)]
    check('nothing is left for the next', all(norm_s(g) == want for g in got), (want, [g for g in got if norm_s(g) != want][:1]))
    for cmd in WARM:
        w, want = run(cmd), off.call('run', cmd=cmd, cwd=d)
        check(f'warm: {ascii(cmd[:50])}', w == want, (want, w))
    r = run('case x in [[.x.]]) echo start; sleep 46 & sleep 45;; esac', timeout_ms=700)
    check('its time limit', r.startswith('start\n[stopped after 700 ms]') and not alive(45) and not alive(46), r)
    r = run('case x in [[.x.]]) sleep 44 & echo hi;; esac')
    check('what it left in the background ends', r == 'hi\n' and not alive(44), r)
    r = run('case x in [[.x.]]) echo hi; echo there > f.txt;; esac')
    # An earlier bloodsh had the same number, and left its files.
    tmp = os.path.join(tempfile.gettempdir(), 'bloodsh'); old = [os.path.join(tmp, f'{a.p.pid}-{i}.txt') for i in range(200)]; old = [p for p in old if not os.path.exists(p)]
    for p in old: open(p, 'w').write('from before\n' * 9)
    rs = [run(c) for c in ('case x in [[.x.]]) echo hi;; esac', 'case x in [[.x.]]) exit 7;; esac', 'perl -e "print 5" | cat', 'python -c "print(6)"')]
    check('nothing of an old file is left', rs == ['hi\n', '[exit 7]', '5', '6\n'] or rs == ['hi\n', '[exit 7]', '5', '6\r\n'], rs)
    for p in old:
        if os.path.exists(p): os.remove(p)
    # Windows renames no folder that a program is still in.
    os.rename(d, d + '-moved'); atexit.register(remove, d + '-moved')
    check('it lets go of the folder', r == 'hi\n' and os.path.exists(os.path.join(d + '-moved', 'f.txt')), r)
    r = a.call('run', cmd='case x in [[.x.]]) pwd;; esac', cwd=d)
    check('a folder that is gone', 'could not start' in r, r)
    for p in children(a.p.pid): subprocess.run(['taskkill', '/F', '/PID', str(p)], capture_output=True)
    rs = [a.call('run', cmd=f'case x in [[.x.]]) echo {i};; esac') for i in range(6)]
    check('killed ones are replaced', rs == [f'{i}\n' for i in range(6)], rs)
    time.sleep(.5); mine = children(a.p.pid); a.close(); off.close(); time.sleep(.3)
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq bash.exe', '/FO', 'CSV', '/NH'], capture_output=True, text=True).stdout
    check('no Bash is left when the client goes', mine and not [p for p in mine if f'"{p}"' in out], (mine, out))
    tmp = os.path.join(tempfile.gettempdir(), 'bloodsh'); files = [f for f in os.listdir(tmp) if f.startswith(f'{a.p.pid}-') and os.path.getmtime(os.path.join(tmp, f)) > BEGAN]  # An older one is from another program that had this number.
    check('and no file', not files, files)


def quick_mode():
    """Quick mode is on by default (and with --quick): what Bash is asked for otherwise is done here.
    With BLOODSH_QUICK=0, BLOODSH_QUICK=exact or --exact every byte is checked as Bash would."""
    d = temp_dir('bloodsh-fast-'); os.mkdir(os.path.join(d, 'sub'))
    open(os.path.join(d, 'args.py'), 'w').write('import os, sys\nprint(os.path.basename(os.getcwd()), *sys.argv[1:])\n')
    open(os.path.join(d, 'n.txt'), 'w', newline='\n').write('a 1\nb 2\na 3\nc 4\nb 5\n')
    open(os.path.join(d, 'bin.dat'), 'wb').write(b'\0only here\n')
    top = os.path.basename(d); loop = "awk '{s[$1] += $2} END {for (k in s) print k, s[k]}' n.txt"
    asks = [('cd .. && python args.py up', 'sub', f'{top} up\n', True), ('python args.py --flag=/c/x -I/c/inc', '', f'{top} --flag=C:/x -IC:/inc\n', True),
            (loop, '', 'a 4\nb 7\nc 4\n', True), ('grep -rn "only here" .', '', '[exit 1]', True), ('grep -rn "a 3" .', '', './n.txt:3:a 3\n', True),
            ('shopt -q extglob; echo $BASHOPTS | grep -c .', '', '1\n', False)]
    for name, argv, qenv in (('default', [], ''), ('--quick', ['--quick'], ''), ('env0', [], '0'), ('envexact', [], 'exact'), ('--exact', ['--exact'], '')):
        log = os.path.join(d, f'stats-{name}.tsv'); a = Mcp([EXE] + argv, env={'BLOODSH_STATS': log, 'BLOODSH_QUICK': qenv})
        for n, (cmd, sub, want, fast) in enumerate(asks, 1):
            r = a.call('run', cmd=cmd, cwd=os.path.join(d, sub)); row = stats_rows(log, n)[-1]
            r = r.replace('\r', '')
            if qenv in ('0', 'exact') or '--exact' in argv:
                if 'only here' in cmd: check(f'{name}: a binary file is named', 'inary file' in r, r)
                elif 'python' in cmd: check(f'{name}: the same: {cmd[:30]}', r == want, r)
            else: check(f'quick ({name}): {cmd[:40]}', '\n'.join(sorted(r.split('\n'))) == '\n'.join(sorted(want.split('\n'))) and (row[4] == '1') == fast, (r, row))
        a.close()


def no_bash():
    """`--strict-nobash`: no Bash waits, none starts, and what only Bash can do is an error that says so."""
    d = temp_dir('bloodsh-strict-'); open(os.path.join(d, 'a.txt'), 'w', newline='').write('foo\nbar\n'); ARRAY = 'declare -A m=([a]=2); echo ${m[a]}'; REFUSE = 'trap "echo bye" INT'
    CMD_FWD = d.replace('\\', '/') + '/cmd/tool.cmd'; CMD_WIN = d + '\\cmd\\tool.cmd'
    for how, env in ((['--strict-nobash'], {'CUSTOM_TEST_VAR': 'hello123', 'T3_ACP_MCP_NODE': 'nodeval', 'TEST_CMD_FWD': CMD_FWD, 'TEST_CMD_WIN': CMD_WIN}), ([], {'BLOODSH_NOBASH': '1', 'CUSTOM_TEST_VAR': 'hello123', 'T3_ACP_MCP_NODE': 'nodeval', 'TEST_CMD_FWD': CMD_FWD, 'TEST_CMD_WIN': CMD_WIN})):
        with Watch() as seen:
            a = Mcp([EXE, *how], env=env); seen.below.add(a.p.pid); call = lambda c, **k: a.call('run', cmd=c, cwd=d, **k)
            check('strict: plain ones work', (call('echo hi'), call('grep -n foo a.txt | head -1'), call('for f in *.txt; do echo x > $f.new; done; ls')) == ('hi\n', '1:foo\n', 'a.txt\na.txt.new\n'))
            # An ordinary variable from outside, a command held in one, `git` outside a repository,
            # and `ps`: none of them needs Bash behind bloodsh (#29, #30).
            os.makedirs(os.path.join(d, 'cmd'), exist_ok=True); open(os.path.join(d, 'cmd', 'tool.cmd'), 'wb').write(b'@echo off\r\necho got %1\r\necho second hit\r\n')
            r = (call('echo "NODE=$CUSTOM_TEST_VAR"'), call("printf '%s\\n' \"$CUSTOM_TEST_VAR\""), call('echo "[$T3_ACP_MCP_NODE]"'))
            check('strict: an ordinary variable from outside', r == ('NODE=hello123\n', 'hello123\n', '[nodeval]\n'), r)
            r = tuple(x.replace('\r', '') for x in (call('echo hi | "$TEST_CMD_WIN" arg'), call('"$TEST_CMD_FWD" arg'), call('"$TEST_CMD_WIN" arg 2>&1 | grep -n hit | head -1')))
            check('strict: a command from a variable', r == ('got arg\nsecond hit\n', 'got arg\nsecond hit\n', '2:second hit\n'), r)
            r = call('git status --porcelain; echo rc=$?'); check('strict: git outside a repository', 'not a git repository' in r and r.rstrip().endswith('rc=128') and 'exit 199' not in r, r)
            r = call('ps aux | grep -v grep | head -2'); check('strict: ps runs', 'PID' in r and 'exit 199' not in r, r)
            # Backticks, read-only `find` (Git's own where ours declines a form), `cd` in a compound chain,
            # GNU `timeout`, and `python3` where only the Store alias is on PATH: none of them needs Bash.
            r = (call('echo `echo hi`'), call('echo "`echo hi`"'), call("echo '`echo hi`'"), call('echo "\\`echo hi\\`"'), call('x=`echo hi`; echo "[$x]"'))
            check('strict: backticks run, quoted ones do not', r == ('hi\n', 'hi\n', '`echo hi`\n', '`echo hi`\n', '[hi]\n'), r)
            r = (call('cd "{}" && echo hi'.format(d)), call('cd /c && pwd'), call('cd -; echo rc=$?'), call('cd .. && echo up'))
            check('strict: cd in compound chains', r == ('hi\n', '/c\n', '/usr/bin/bash: line 1: cd: OLDPWD not set\nrc=1\n', 'up\n'), r)
            r = call('cd "{}" && python -c "print(3)" 2>&1 | tail -1 ; echo mid ; ls *.txt 2>&1 | head -2'.format(d)).replace('\r', '')
            check('strict: a cd chain like the report', r == '3\nmid\na.txt\n', r)
            r = (call('find "{}" -maxdepth 1 -name a.txt'.format(d)), call('find . -maxdepth 1 -type l; echo rc=$?'), call('find . -maxdepth 1 -name "a[.]txt" -printf "%f\\n"'))
            check('strict: read-only find falls back to Git', r == (d + '/a.txt\n', 'rc=0\n', 'a.txt\n'), r)
            for c in ('find . -name x -delete', 'find . -name x -exec sh -c "echo hi" ;', 'find . -name x -fprint out.txt'):
                r = call(c); check(f'strict: mutating find stays refused: {c}'[:100], 'bloodsh (--strict-nobash): `find' in r and '[exit 199' in r, r)
            r = (call('timeout -k 1 5 python -c "print(1)"'), call('cd "{}" && timeout -k 1 5 python -c "print(2)" 2>&1 | tail -2'.format(d)))
            check('strict: GNU timeout runs what Bash runs', tuple(x.replace('\r', '') for x in r) == ('1\n', '2\n'), r)
            if shutil.which('python') or shutil.which('python3'):
                r = call('python3 -c "print(7)"'); check('strict: python3 runs the python that is there', r.replace('\r', '') == '7\n', r)
            r = call('sleep 0.1 & wait'); check('strict: background & stays refused', 'a command in the background (&)' in r and '[exit 199' in r, r)
            # Forms ours declines, and read-only programs that speak on stderr, keep Git's own words
            # and exit code here instead of a refusal: there is no Bash to send them to.
            r = (call('grep -A2 foo a.txt nope 2>&1; echo $?'), call('grep -A2 foo nope; echo $?'), call("grep -P 'foo' a.txt; echo $?"), call('whoami /groups; echo $?'), call('sha256sum nope; echo $?'), call('sort nope; echo $?'))
            check('strict: declined and speaking programs keep Git words', r[0] == 'a.txt:foo\na.txt-bar\ngrep: nope: No such file or directory\n2\n' and r[1] == 'grep: nope: No such file or directory\n2\n' and r[2] == 'foo\n0\n' and 'whoami: extra operand' in r[3] and r[3].endswith('\n1\n') and r[4] == 'sha256sum: nope: No such file or directory\n1\n' and r[5] == 'sort: cannot read: nope: No such file or directory\n2\n', r)
            for c, why in ((REFUSE, 'trap INT'), ("trap 'echo a' INT", 'trap INT'), ('echo <(ls)', 'process substitution <(...)')):
                r = call(c); check(f'strict: {c}', f'bloodsh (--strict-nobash): {why}' in r and '[exit 199' in r, r)
            r = (call(ARRAY), call("trap 'echo a' EXIT; echo hi")); check('strict: associative arrays and an EXIT trap work', r == ('2\n', 'hi\na\n'), r)
            # `export PATH=...`, inline `PATH=... cmd`, `env`, and a `<` from a file that is not there answer natively.
            r = (call('export PATH="/c/nonexistent:$PATH"; echo ok'), call('PATH="$PWD:$PATH" echo inline'), call("echo \"$PATH\" | tr ':' '\\n' | head -3"), call('env | grep -i PATH | head -1'), call("export FOO=bar; env | grep '^FOO='"))
            check('strict: PATH and env', r[0] == 'ok\n' and r[1] == 'inline\n' and '/usr/bin' in r[2].splitlines() and 'PATH=' in r[3] and r[4] == 'FOO=bar\n', r)
            miss = '/usr/bin/bash: line 1: nope: No such file or directory\n'
            r = (call('tr a b < nope; echo $?'), call('cat < nope; echo $?'), call('wc -l < nope; echo $?'), call('tr a b < nope 2>/dev/null; echo $?'), call('echo hi | cat < nope; echo $?'), call('cat < .; echo $?'))
            check('strict: a < from missing', r == (miss + '1\n', miss + '1\n', miss + '1\n', miss + '1\n', miss + '1\n', '/usr/bin/bash: line 1: .: Is a directory\n1\n'), r)
            r = call('bash -c "trap \'echo bye\' INT"'); check('strict: nested bash stays strict', '[exit 199' in r and 'trap INT' in r, r)
            r = call('diff <(echo a) <(echo b); bash -c "echo $((1+2)); exit 3"; echo $?'); check('strict: <(...) and bash -c', r == '1c1\n< a\n---\n> b\n3\n3\n', r)
            r = call('if x'); check('strict: a syntax error', 'syntax error' in r and '[exit 2' in r, r)
            r = call('echo a; ' + REFUSE); check('strict: one line of two', 'trap INT' in r and '[exit 199' in r, r)
            r = call('python -c "print(5)"', keep=True); check('strict: keep', r.startswith('5'), r)
            r = a.call('run_batch', cmds=['echo 1', REFUSE, 'python -c "print(3)"'], cwd=d); check('strict: a batch', '1' in r and 'trap INT' in r and '3' in r, r)
            tools = json.dumps(a.req('tools/list')); check('strict: the app knows', 'Git Bash on Windows' not in tools and '"run_batch"' in tools, tools[:300])
            shutil.rmtree(os.path.join(d, 'cmd'), ignore_errors=True)
            time.sleep(.5); check('strict: no Bash waits', children(a.p.pid) == [], children(a.p.pid)); a.close()
        check('strict: no Bash was started', not seen.seen and seen.n > 20, (seen.seen, seen.n))
    # A PATH with the quirks a real registry PATH has: doubled separators, a quoted folder, an 8.3 short name.
    # None of it may refuse `$PATH` (or an `export PATH` built on it) where no Bash stands behind.
    messy = os.environ['PATH'] + r';C:\Windows\\System32;"C:\Windows";C:\PROGRA~1\NonExistent'
    with Watch() as seen:
        a = Mcp([EXE, '--strict-nobash'], env={'PATH': messy}); seen.below.add(a.p.pid); call = lambda c, **k: a.call('run', cmd=c, cwd=d, **k)
        r = (call('echo "$PATH"'), call('export PATH="/c/nonexistent:$PATH"; echo ok'), call('PATH="$PWD:$PATH" echo inline'))
        check('strict: a messy PATH', '/c/PROGRA~1/NonExistent' in r[0] and '/c/Windows/System32' in r[0] and '"' not in r[0] and r[1] == 'ok\n' and r[2] == 'inline\n', r)
        os.makedirs(os.path.join(d, 'sub'), exist_ok=True); open(os.path.join(d, 'sub', 'tool.cmd'), 'w', newline='').write('@echo off\r\necho TOOLOK\r\n')
        r = (call('cd sub && python -c "print(5)"', keep=True), call('cd sub && tool.cmd', keep=True), call("FOO=zet python -c \"import os; print(os.environ.get('FOO'))\"", keep=True))
        check('strict keep: cd, a batch file, env in front of one program', r[0].startswith('5') and 'TOOLOK' in r[1] and r[2].startswith('zet'), r)
        time.sleep(.5); check('strict messy: no Bash waits', children(a.p.pid) == [], children(a.p.pid)); a.close()
    check('strict messy: no Bash was started', not seen.seen and seen.n > 2, (seen.seen, seen.n))
    for h in ('--help', '-h'):
        t = subprocess.run([EXE, h], capture_output=True, text=True, stdin=subprocess.DEVNULL); check(h, t.returncode == 0 and all(x in t.stdout for x in ('--version', '--stats', '--report', '--benchmark', '--update', 'BLOODSH_REFUSED_LOG', '--quick', '--exact', '--strict-nobash', '--compact', '--daemon', '-c "command"', 'BLOODSH_NOBASH', 'BLOODSH_QUICK')) and t.stderr == '', t)
    log = os.path.join(d, 'refused.log'); read = lambda: open(log, encoding='utf-8').read() if os.path.exists(log) else ''
    a = Mcp([EXE, '--strict-nobash'], env={'BLOODSH_REFUSED_LOG': log}); call = lambda c: a.call('run', cmd=c, cwd=d)
    call('echo hi'); check('refused.log: nothing that worked', read() == '', read())
    call('curl -H "Authorization: Bearer sk-secret-12345" <(echo hi)'); call('if x'); a.call('run_batch', cmds=['echo 1', 'TOKEN=abc123 declare -A m=([k]=secret)', 'echo secret; trap "secret" EXIT'], cwd=d); a.close(); t = read()
    check('refused.log: MCP', t.count('--- BLOODSH ERROR 199 ---\n') == 3 and t.count('--- BLOODSH ERROR 2 ---\n') == 1 and t.count('source:   mcp\nsettings: quick, nobash\n') == 4 and 'reason:   process substitution <(...)\nshape:    curl <arg> <( echo <arg> )\n' in t and 'reason:   syntax near `(`\nshape:    <var>=<arg> declare -A <var>=( <arg> )\n' in t, t)
    check('refused.log: MCP, no secrets', not re.search('secret|abc123|12345|TOKEN', t), t)
    a = Mcp([EXE], env={'BLOODSH_REFUSED_LOG': log}); a.call('run', cmd=REFUSE, cwd=d); a.close(); check('refused.log: only in strict mode', read() == t, read()[len(t):])
    a = Mcp([EXE, '--strict-nobash'], env={'BLOODSH_NOBASH': '0'}); r = a.call('run', cmd=ARRAY, cwd=d); check('BLOODSH_NOBASH=0 beats the flag', r == '2\n', r); a.close()

def benchmark():
    """`--benchmark`: its own fixture and daemon, gone when it ends, and no stats or refusals written."""
    ver = subprocess.run([EXE, '--version'], capture_output=True, text=True).stdout.strip().split()[-1]
    daemons = lambda: set(subprocess.run(['powershell', '-NoProfile', '-Command', "Get-CimInstance Win32_Process -Filter \"Name='bloodsh.exe'\" | ? CommandLine -like '*--daemon*' | % ProcessId"], capture_output=True, text=True).stdout.split())
    before = (daemons(), {f for f in os.listdir(tempfile.gettempdir()) if f.startswith('bloodsh-bench-')})
    stats = os.path.join(tempfile.gettempdir(), f'bloodsh-bench-stats-{os.getpid()}.tsv'); refused = stats + '.log'
    env = {**os.environ, 'BLOODSH_STATS': stats, 'BLOODSH_REFUSED_LOG': refused}
    t = subprocess.run([EXE, '--benchmark', '--runs', '1'], capture_output=True, text=True, env=env, timeout=180)
    check('benchmark: table', t.returncode == 0 and all(x in t.stdout for x in ('benchmark', 'Git Bash', 'bloodsh shell', 'bloodsh MCP', 'echo hi', 'ls -la', 'TODO', 'parallel burst', 'faster than Git Bash')), t)
    t = subprocess.run([EXE, '--bench', '--runs', '1', '--json'], capture_output=True, text=True, env=env, timeout=180)
    try: j = json.loads(t.stdout)
    except Exception: j = {}
    cmds = j.get('commands', [])
    check('benchmark: json', t.returncode == 0 and j.get('version') == ver and j.get('runs') == 1 and len(cmds) == 7 and cmds[0].get('cmd') == 'echo hi' and all(isinstance(c.get(k), (int, float)) for c in cmds for k in ('git_bash_ms', 'bloodsh_shell_ms', 'bloodsh_mcp_ms')) and set(j.get('totals_ms', {})) == {'git_bash', 'bloodsh_shell', 'bloodsh_mcp'} and set(j.get('burst_ms', {})) == {'git_bash', 'bloodsh_shell', 'bloodsh_mcp'} and set(j.get('speedup_vs_git_bash', {})) == {'bloodsh_shell', 'bloodsh_mcp'}, (t.returncode, t.stdout[:400], t.stderr[:200]))
    check('benchmark: no stats or refusals written', not os.path.exists(stats) and not os.path.exists(refused), (stats, refused))
    t = subprocess.run([EXE, '--benchmark', '--runs', 'nope'], capture_output=True, text=True, env=env, timeout=60)
    check('benchmark: usage', t.returncode == 2 and '--benchmark [--runs N] [--json]' in t.stdout, t)
    time.sleep(.5)
    after = (daemons(), {f for f in os.listdir(tempfile.gettempdir()) if f.startswith('bloodsh-bench-')})
    check('benchmark: nothing left behind', after == before, (before, after))


def update():
    """`--update` against a local server: up to date, available, SHA256SUMS.txt fallback, and unverified/wrong checksums refused."""
    ver = subprocess.run([EXE, '--version'], capture_output=True, text=True).stdout.strip().split()[-1]
    import hashlib, http.server, threading
    fake = b'MZ fake bloodsh-setup.exe for tests\n'; good = hashlib.sha256(fake).hexdigest()
    hits = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(s):
            hits.append(s.path)
            base = f'http://127.0.0.1:{s.server.server_port}'
            def rel(tag, digest=None, with_sums=False):
                setup = {'name': 'bloodsh-setup.exe', 'browser_download_url': f'{base}/dl/bloodsh-setup.exe'}
                if digest is not None: setup['digest'] = 'sha256:' + digest
                assets = [setup]
                if with_sums: assets.append({'name': 'SHA256SUMS.txt', 'browser_download_url': f'{base}/dl/SHA256SUMS.txt'})
                return json.dumps({'tag_name': tag, 'html_url': f'{base}/rel', 'assets': assets}).encode()
            body = {
                '/latest': rel('v' + ver, good),
                '/latest-new': rel('v0.99.0', good),
                '/latest-bad': rel('v0.99.0', '0' * 64),
                '/latest-nodigest': rel('v0.99.0', None, False),
                '/latest-sums': rel('v0.99.0', None, True),
                '/latest-sums-bad': json.dumps({'tag_name': 'v0.99.0', 'html_url': f'{base}/rel', 'assets': [
                    {'name': 'bloodsh-setup.exe', 'browser_download_url': f'{base}/dl/bloodsh-setup.exe'},
                    {'name': 'SHA256SUMS.txt', 'browser_download_url': f'{base}/dl/SHA256SUMS-bad.txt'},
                ]}).encode(),
                '/dl/bloodsh-setup.exe': fake,
                '/dl/SHA256SUMS.txt': f'{good}  bloodsh-setup.exe\n'.encode(),
                '/dl/SHA256SUMS-bad.txt': f'{"0" * 64}  bloodsh-setup.exe\n'.encode(),
            }.get(s.path)
            if body is None: s.send_response(404); s.end_headers(); return
            s.send_response(200); s.send_header('Content-Type', 'application/json'); s.send_header('Content-Length', str(len(body))); s.end_headers(); s.wfile.write(body)
        def log_message(s, *a): pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    leftovers = lambda: {f for f in os.listdir(tempfile.gettempdir()) if f.startswith('bloodsh-update-')}
    before = leftovers()
    def run(path, *extra):
        return subprocess.run([EXE, '--update', *extra], capture_output=True, text=True, timeout=120, env={**os.environ, 'BLOODSH_UPDATE_URL': f'http://127.0.0.1:{port}{path}'})
    try:
        t = run('/latest', '--check'); check('update: up to date', t.returncode == 0 and f'bloodsh {ver} is up to date.' in t.stdout, t)
        t = run('/latest-new', '--check'); check('update: available (--check downloads nothing)', t.returncode == 0 and f'Update available: {ver} -> 0.99.0' in t.stdout and '/rel' in t.stdout and 'Run `bloodsh --update` to install.' in t.stdout and '/dl/bloodsh-setup.exe' not in hits, (t, hits))
        hits.clear()
        t = run('/latest-nodigest'); check('update: missing checksum is refused without downloading', t.returncode == 1 and 'no valid SHA-256' in t.stdout and 'refusing to run' in t.stdout and '/dl/bloodsh-setup.exe' not in hits, (t, hits))
        t = run('/latest-bad'); check('update: a wrong checksum is refused', t.returncode == 1 and 'checksum mismatch' in t.stdout and 'refusing to run' in t.stdout, t)
        t = run('/latest-sums-bad'); check('update: a wrong SHA256SUMS.txt checksum is refused', t.returncode == 1 and 'checksum mismatch' in t.stdout and 'refusing to run' in t.stdout, t)
        t = run('/latest-sums'); check('update: SHA256SUMS.txt fallback verifies before running', 'checksum mismatch' not in t.stdout and 'refusing to run' not in t.stdout and 'the installer failed' in t.stdout, t)
        check('update: temp files deleted', leftovers() == before, (before, leftovers()))
        t = run('/latest', '--nope'); check('update: usage', t.returncode == 2 and '--update [--check]' in t.stdout, t)
    finally:
        srv.shutdown()
    check('update: --help says it', '--update' in subprocess.run([EXE, '--help'], capture_output=True, text=True).stdout)


def bloody_pack():
    """`--bloody-install`/`--bloody-remove` against a local server, on a copy of bloodsh.exe in its own folder."""
    ver = subprocess.run([EXE, '--version'], capture_output=True, text=True).stdout.strip().split()[-1]
    import hashlib, http.server, io, threading, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('sed.exe', b'MZ fake sed\n'); z.writestr('sort.exe', b'MZ fake sort\n'); z.writestr('BLOOD-LICENSE.txt', b'license\n')
    pack = buf.getvalue(); good = hashlib.sha256(pack).hexdigest(); name = f'bloodsh-bloody-{ver}-windows-x64.zip'
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(s):
            rel = lambda digest, with_digest=True: json.dumps({'tag_name': 'v' + ver, 'html_url': 'http://127.0.0.1/rel', 'assets': [
                {'name': 'bloodsh-setup.exe', 'browser_download_url': f'http://127.0.0.1:{s.server.server_port}/dl/setup.exe', 'digest': 'sha256:' + '0' * 64},
                {'name': name, 'browser_download_url': f'http://127.0.0.1:{s.server.server_port}/dl/pack.zip', **({'digest': 'sha256:' + digest} if with_digest else {})},
                {'name': 'SHA256SUMS.txt', 'browser_download_url': f'http://127.0.0.1:{s.server.server_port}/dl/SHA256SUMS.txt'}]}).encode()
            body = {'/rel': rel(good), '/rel-bad': rel('0' * 64), '/rel-sums': rel('', False), '/dl/pack.zip': pack, '/dl/SHA256SUMS.txt': f'{good}  {name}\n'.encode(), '/dl/setup.exe': b'MZ fake setup'}.get(s.path)
            if body is None: s.send_response(404); s.end_headers(); return
            s.send_response(200); s.send_header('Content-Length', str(len(body))); s.end_headers(); s.wfile.write(body)
        def log_message(s, *a): pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    leftovers = lambda: {f for f in os.listdir(tempfile.gettempdir()) if f.startswith('bloodsh-bloody-')}
    before = leftovers()
    def fresh():
        d = temp_dir('bloodsh-pack-'); shutil.copy(EXE, os.path.join(d, 'bloodsh.exe')); return d
    def run(d, *a, path='/rel'):
        return subprocess.run([os.path.join(d, 'bloodsh.exe'), *a], capture_output=True, text=True, timeout=120, env={**os.environ, 'BLOODSH_UPDATE_URL': f'http://127.0.0.1:{port}{path}'})
    try:
        d = fresh(); bloody = os.path.join(d, 'tools', 'bloody', 'sed.exe')
        t = run(d, '--bloody-install'); check('bloody-install: installs', t.returncode == 0 and 'Installed 2 Blood tools' in t.stdout and open(bloody, 'rb').read() == b'MZ fake sed\n' and os.path.exists(os.path.join(d, 'bloody')), t)
        t = run(d, '--bloody-remove', path=''); check('bloody-remove: takes it out', t.returncode == 0 and not os.path.exists(os.path.dirname(bloody)) and not os.path.exists(os.path.join(d, 'bloody')), t)
        d = fresh(); t = run(d, '--bloody-install', path='/rel-bad')
        check('bloody-install: a wrong checksum is refused', t.returncode == 1 and 'checksum mismatch' in t.stdout and 'refusing to install' in t.stdout and not os.path.exists(os.path.join(d, 'tools', 'bloody')) and not os.path.exists(os.path.join(d, 'bloody')), t)
        d = fresh(); t = run(d, '--bloody-install', path='/rel-sums')
        check('bloody-install: SHA256SUMS.txt says it when no digest does', t.returncode == 0 and os.path.exists(os.path.join(d, 'tools', 'bloody', 'sort.exe')), t)
        t = run(d, '--bloody-install', 'extra'); check('bloody-install: usage', t.returncode == 2 and '--bloody-install' in t.stdout, t)
        check('bloody-install: temp files deleted', leftovers() == before, (before, leftovers()))
    finally:
        srv.shutdown()
    check('bloody-install: --help says it', '--bloody-install' in subprocess.run([EXE, '--help'], capture_output=True, text=True).stdout and '--bloody-remove' in subprocess.run([EXE, '--help'], capture_output=True, text=True).stdout)


def new_program():
    """One installed while bloodsh runs. The key stands in for the one with your PATH."""
    key, d = r'Software\bloodsh-path-test', temp_dir('new prog ')
    shutil.copy(os.path.join(os.environ['SystemRoot'], r'System32\where.exe'), os.path.join(d, 'brandnew.exe'))
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, 'Path', 0, winreg.REG_EXPAND_SZ, r'C:\nothing')
        a = Mcp([EXE], env={'BLOODSH_PATH_KEY': key})
        r = a.call('run', cmd='brandnew /?')
        check('not there yet', 'not found' in r, r)
        winreg.SetValueEx(k, 'Path', 0, winreg.REG_EXPAND_SZ, 'C:\\nothing;' + d.replace(os.environ['TEMP'], '%TEMP%'))
        r = a.call('run', cmd='brandnew cmd.exe; which brandnew')
        w = a.call('run', cmd='case x in [[.x.]]) brandnew cmd.exe;; esac')
        check('and by a Bash that waits', 'cmd.exe' in w, w)
        check('a program installed meanwhile is found', 'cmd.exe' in r and 'new prog' in r and 'not found' not in r, r)
        a.close()
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


def load():
    r, t = timed('run', cmd='seq 1 2000000')
    path = re.search(r'full output: (.+?) \.\.\.\]', r)
    size = os.path.getsize(path.group(1)) if path else 0
    check('14 MB output is cut and saved', len(r) < 17000 and r.startswith('1\n2\n') and r.endswith('2000000\n') and size == 14888896, (len(r), size, t))

    r, t = timed('run_batch', cmds=['sleep 1; echo %d' % i for i in range(12)])
    check('12 commands run together', t < 2.5 and [int(x) for x in re.findall(r'^\d+$', r, re.M)] == list(range(12)), (t, r))
    r = m.call('run_batch', cmds=['echo a', 'exit 4', 'echo c'])
    check('one failure does not stop the rest', r == '== 1: echo a\na\n== 2: exit 4\n[exit 4]\n== 3: echo c\nc\n', r)
    r = m.call('run_batch', cmds=['echo a', {'cmd': 'pwd', 'cwd': 'C:\\Windows'}, {'cmd': 'echo t', 'timeout_ms': 5000}], cwd=os.getcwd())
    check('batch items can bring their own folder and limit', r == '== 1: echo a\na\n== 2: pwd\n/c/Windows\n== 3: echo t\nt\n', r)
    r = m.call('run_batch', cmds=[{'cmd': 'echo x', 'cwd': 'C:\\nope'}, 'echo y'], cwd=os.getcwd())
    check('a bad folder in one item leaves the rest', 'could not start' in r and r.endswith('== 2: echo y\ny\n'), r)
    r, t = timed('run_batch', cmds=['seq 1 100000'] * 5)
    check('batch output stays small', len(r) < 18000, len(r))

    slow = m.start('tools/call', {'name': 'run', 'arguments': {'cmd': 'sleep 3; echo slow'}})
    r, t = timed('run', cmd='echo quick')
    check('a slow call does not block another', r == 'quick\n' and t < 1, (r, t))
    check('and the slow one still answers', slow.get(timeout=10)['result']['content'][0]['text'] == 'slow\n')
    qs = [m.start('tools/call', {'name': 'run', 'arguments': {'cmd': f'echo {i}'}}) for i in range(200)]
    got = [q.get(timeout=60)['result']['content'][0]['text'] for q in qs]
    check('200 calls at once, none mixed up', got == [f'{i}\n' for i in range(200)], got[:5])
    qs = [m.start('tools/call', {'name': 'run_batch', 'arguments': {'cmds': [f'echo {i}-{j}' for j in range(8)]}}) for i in range(24)]
    ok = all(all(f'\n{i}-{j}\n' in q.get(timeout=60)['result']['content'][0]['text'] if j == 0 else True for j in range(8)) for i, q in enumerate(qs))
    check('24 batches at once', ok)

    check('unknown tool', 'error' in m.call('nope'))
    check('missing argument', 'error' in m.call('run'))
    check('unknown method', m.req('resources/list')['error']['code'] == -32601)
    check('only JSON on stdout', not m.bad, m.bad)


# The first two groups don't affect each other's timing; the load tests run alone.
with ThreadPoolExecutor() as pool:
    for job in [pool.submit(basics), pool.submit(hangs)]:
        job.result()
new_program()
warm()
no_bash()
benchmark()
update()
bloody_pack()
quick_mode()
seen_before()
load()
stats()

m.start('tools/call', {'name': 'run', 'arguments': {'cmd': 'sleep 49'}})
time.sleep(.5)
m.p.stdin.close()
m.p.wait(5)
time.sleep(.3)
check('closing the client ends everything', not alive(49))
left = [f for f in os.listdir(os.path.join(tempfile.gettempdir(), 'bloodsh')) if f.startswith(f'{m.p.pid}-') and os.path.getmtime(os.path.join(tempfile.gettempdir(), 'bloodsh', f)) >= BEGAN]
print(f'{len(left)} output files left behind')
print('FAILED: ' + ', '.join(bad) if bad else 'all passed')
sys.exit(bool(bad))
