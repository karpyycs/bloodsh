"""bloodsh in a sandbox that lets programs write to one folder only, made as DSH makes its own: a token of low integrity that
may write where its own id is allowed, in a group that ends with its first program. Git's own programs can't start there."""
import ctypes, msvcrt, os, shutil, subprocess, sys, threading, time
from ctypes import wintypes as w
from mcp_client import remove, temp_dir

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.stdout.reconfigure(encoding='utf-8')
K, A = ctypes.WinDLL('kernel32', use_last_error=True), ctypes.WinDLL('advapi32', use_last_error=True)
class SidAttr(ctypes.Structure): _fields_ = [('sid', ctypes.c_void_p), ('attr', w.DWORD)]
class Startup(ctypes.Structure): _fields_ = [('cb', w.DWORD), ('a', w.LPVOID * 3), ('b', w.DWORD * 7), ('flags', w.DWORD), ('show', w.WORD), ('cb2', w.WORD), ('c', w.LPVOID), ('i', w.HANDLE), ('o', w.HANDLE), ('e', w.HANDLE)]
class Proc(ctypes.Structure): _fields_ = [('p', w.HANDLE), ('t', w.HANDLE), ('pid', w.DWORD), ('tid', w.DWORD)]
K.GetCurrentProcess.restype = K.CreateJobObjectW.restype = w.HANDLE
for f in (K.CloseHandle, K.ResumeThread): f.argtypes = [w.HANDLE]
K.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]; K.GetExitCodeProcess.argtypes = [w.HANDLE, w.LPVOID]; K.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
K.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]; K.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
A.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, w.LPVOID]; A.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID]
A.SetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]; A.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, w.LPVOID]
A.CreateRestrictedToken.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.LPVOID]
A.CreateProcessAsUserW.argtypes = [w.HANDLE, w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD, w.LPVOID, w.LPCWSTR, w.LPVOID, w.LPVOID]
A.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, w.LPVOID, w.LPVOID]; A.SetFileSecurityW.argtypes = [w.LPCWSTR, w.DWORD, w.LPVOID]
A.ConvertSidToStringSidW.argtypes = [w.LPVOID, w.LPVOID]; A.GetSecurityDescriptorDacl.argtypes = [w.LPVOID] * 4
def must(ok):
    if not ok: raise ctypes.WinError(ctypes.get_last_error())
def sid(text): p = ctypes.c_void_p(); must(A.ConvertStringSidToSidW(text, ctypes.byref(p))); return p
def token_for(own):
    """`own` is an id that only the folders of this sandbox let in."""
    mine, new, n, groups = w.HANDLE(), w.HANDLE(), w.DWORD(), ctypes.create_string_buffer(512)
    must(A.OpenProcessToken(K.GetCurrentProcess(), 0xF01FF, ctypes.byref(mine)))
    must(A.GetTokenInformation(mine, 28, groups, 512, ctypes.byref(n)))  # the id of this sign-in
    logon = SidAttr.from_buffer(groups, 8)
    ids = (SidAttr * 3)((logon.sid, 0), (sid('S-1-1-0').value, 0), (sid(own).value, 0))
    must(A.CreateRestrictedToken(mine, 1 | 8, 0, None, 0, None, 3, ids, ctypes.byref(new)))
    level = SidAttr(sid('S-1-16-4096').value, 0x20)
    must(A.SetTokenInformation(new, 25, ctypes.byref(level), ctypes.sizeof(level) + 12))
    # It may open what it makes itself, without which no program gets far.
    text, rights, has, usual, acl = w.LPWSTR(), ctypes.c_void_p(), w.BOOL(), w.BOOL(), ctypes.c_void_p()
    must(A.ConvertSidToStringSidW(logon.sid, ctypes.byref(text)))
    must(A.ConvertStringSecurityDescriptorToSecurityDescriptorW(f'D:(A;;GA;;;{text.value})(A;;GA;;;SY)', 1, ctypes.byref(rights), None))
    must(A.GetSecurityDescriptorDacl(rights, ctypes.byref(has), ctypes.byref(acl), ctypes.byref(usual)))
    must(A.SetTokenInformation(new, 6, ctypes.byref(acl), 8))
    K.CloseHandle(mine)
    return new
def box(name, own):
    d = os.path.join(top, name); os.makedirs(d)
    rights = ctypes.c_void_p()
    # All who may use this PC, as elsewhere, and of what runs in a sandbox only this one.
    must(A.ConvertStringSecurityDescriptorToSecurityDescriptorW(f'D:(A;OICI;FA;;;AU)(A;OICI;FA;;;SY)(A;OICI;0x1301bf;;;{own})S:(ML;OICI;NW;;;LW)', 1, ctypes.byref(rights), None))
    must(A.SetFileSecurityW(d, 0x14, rights))
    os.makedirs(os.path.join(d, 'tmp'))
    return d, token_for(own)
def run(where, cmd, env={}, data=b''):
    """What it says goes to files that are open already, so the sandbox needs no right to them."""
    d, token = where
    env = {**{k: v for k, v in os.environ.items() if not k.upper().startswith('BLOODSH') and k.upper() not in ('TEMP', 'TMP', 'LANG') and not k.upper().startswith('LC_')}, 'TEMP': d + '\\tmp', 'TMP': d + '\\tmp', 'BLOODSH_IDLE_MS': '500', 'BLOODSH_NOBASH': '1', 'BLOODSH_STATS': 'off', 'BLOODSH_REFUSED_LOG': 'off', 'BLOODSH_PIPE': f'bloodsh-box-{os.getpid()}-{time.perf_counter_ns()}', **env}
    # With an `rg` of its own on the PATH, ours is not used.
    env['PATH'] = ';'.join(p for p in os.environ['PATH'].split(';') if not os.path.exists(os.path.join(p, 'rg.exe')))
    block = ctypes.create_unicode_buffer(''.join(f'{k}={v}\0' for k, v in sorted(env.items(), key=lambda x: x[0].upper())) + '\0')
    files = [os.path.join(top, f'{threading.get_ident()}-{x}') for x in 'ioe']
    open(files[0], 'wb').write(data)
    f = [open(files[0], 'rb'), open(files[1], 'wb'), open(files[2], 'wb')]
    for x in f: os.set_inheritable(x.fileno(), True)
    s, p, job = Startup(), Proc(), K.CreateJobObjectW(None, None)
    s.cb, s.flags = ctypes.sizeof(s), 0x100
    s.i, s.o, s.e = (msvcrt.get_osfhandle(x.fileno()) for x in f)
    limit = (ctypes.c_byte * 144)(); ctypes.c_uint32.from_buffer(limit, 16).value = 0x2000
    must(K.SetInformationJobObject(job, 9, limit, 144))
    # Held until it is in its group.
    must(A.CreateProcessAsUserW(token, SH, ctypes.create_unicode_buffer(subprocess.list2cmdline([SH, '-c', cmd])), None, None, True, 0x08000404, block, d, ctypes.byref(s), ctypes.byref(p)))
    must(K.AssignProcessToJobObject(job, p.p)); K.ResumeThread(p.t)
    late, code = K.WaitForSingleObject(p.p, 60000), w.DWORD()
    K.GetExitCodeProcess(p.p, ctypes.byref(code))
    for h in (p.t, p.p, job): K.CloseHandle(h)
    for x in f: x.close()
    return ('late' if late else code.value, *(open(x, encoding='utf-8', errors='replace').read().replace('\r\n', '\n') for x in files[1:]))
bad, n = [], [0]
def check(name, ok, seen=''):
    n[0] += 1
    if not ok: bad.append(name); print('FAIL', name, repr(seen)[:600], flush=True)
def slashes(p): return p.replace('\\', '/')

top = temp_dir('bloodsh-box-')
try:
    # As installed.
    os.makedirs(os.path.join(top, 'app', 'sh')); shutil.copytree(os.path.join(ROOT, 'tools'), os.path.join(top, 'app', 'tools'))
    for a, b in (('bloodsh.exe', 'bloodsh.exe'), ('bloodsh-sh.exe', 'bloodsh-sh.exe'), ('bloodsh-sh.exe', 'sh\\bash.exe')): shutil.copy(os.path.join(ROOT, a), os.path.join(top, 'app', b))
    SH = os.path.join(top, 'app', 'sh', 'bash.exe')
    a, b = box('a', f'S-1-4-{os.getpid()}-1'), box('b', f'S-1-4-{os.getpid()}-2')
    with open(os.path.join(a[0], 'f.txt'), 'w', newline='') as f: f.write('hi\nyo\n')
    git = lambda *x: subprocess.run(['git', '-C', a[0], '-c', 'user.name=t', '-c', 'user.email=t@t', *x], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    git('init', '-q'); git('add', 'f.txt'); git('commit', '-qm', 'first')
    # What `ls -l` calls the owner is known from outside, as it is once bloodsh was used there.
    known = os.path.join(top, 'local', 'Temp', 'bloodsh'); os.makedirs(known)
    with open(os.path.join(known, 'owner.txt'), 'w') as f: f.write('Me Us')
    for cmd, want in (('echo hi; echo e >&2; exit 3', (3, 'hi\n', 'e\n')), ('sort -r f.txt | head -1', (0, 'yo\n', '')), ('echo x > n && cat n && rm n', (0, 'x\n', '')),
                      ('git log --format=%s | cat', (0, 'first\n', '')), ('x=$(git log --format=%s); echo "$x."', (0, 'first.\n', '')), ('git rev-parse --is-inside-work-tree', (0, 'true\n', '')),
                      ('rg yo f.txt', (0, 'yo\n', '')), ('cat f.txt | rg hi', (0, 'hi\n', '')), ('python -c "print(5)" | cat', (0, '5\n', '')), ('for i in 1 2; do echo $i | tr 1 9; done', (0, '9\n2\n', '')),
                      ('mkdir -p d/e && cp f.txt d/e && ls d/e && rm -r d', (0, 'f.txt\n', '')), ("ls -l f.txt | awk '{print $3, $4, $5}'", (0, 'Me Us 6\n', ''))):
        got = run(a, cmd, {'LOCALAPPDATA': os.path.join(top, 'local')}); check(cmd, got == want, got)
    got = run(a, 'declare -A m; m[a]=1; echo ${m[a]}'); check('associative arrays in the sandbox', got == (0, '1\n', ''), got)
    got = run(a, 'trap "echo bye" INT'); check('what needs Bash is refused', got[0] == 199 and 'trap INT' in got[2], got)
    got = run(a, 'tar -czf f.tgz f.txt && tar -tzf f.tgz && mkdir -p x && tar -xzf f.tgz -C x && cat x/f.txt', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('archives in the sandbox: tar', got == (0, 'f.txt\nhi\nyo\n', ''), got)
    got = run(a, 'gzip -k f.txt && ls && zcat f.txt.gz', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('archives in the sandbox: gzip', got == (0, 'f.tgz\nf.txt\nf.txt.gz\ntmp\nx\nhi\nyo\n', ''), got)
    got = run(a, "printf 'zz\\n' | zstd -c | zstdcat", {'LOCALAPPDATA': os.path.join(top, 'local')}); check('archives in the sandbox: zstd', got == (0, 'zz\n', ''), got)
    got = run(a, 'tar --zstd -cf f.tar.zst f.txt && tar -tf f.tar.zst', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('archives in the sandbox: tar --zstd', got == (0, 'f.txt\n', ''), got)
    got = run(a, 'zip -q -r f.zip f.txt && unzip -p f.zip f.txt && mkdir -p z && unzip -q -o -d z f.zip && cat z/f.txt', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('zip in the sandbox', got == (0, 'hi\nyo\nhi\nyo\n', ''), got)
    got = run(a, 'tar -cJf f.tar.xz f.txt && tar -tJf f.tar.xz && mkdir -p j && tar -xJf f.tar.xz -C j && cat j/f.txt', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('tar -J in the sandbox', got == (0, 'f.txt\nhi\nyo\n', ''), got)
    head = subprocess.run(['git', '-C', a[0], 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout
    short = subprocess.run(['git', '-C', a[0], 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout
    br = subprocess.run(['git', '-C', a[0], 'branch', '--show-current'], capture_output=True, text=True).stdout
    got = run(a, 'git status --short', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('git in the sandbox: status clean', got[0] == 0 and got[1].splitlines() == [x for x in got[1].splitlines() if x.startswith('??')], got)
    got = run(a, 'git rev-parse HEAD', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('git in the sandbox: rev-parse HEAD', got == (0, head, ''), got)
    got = run(a, 'git branch --show-current', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('git in the sandbox: branch --show-current', got == (0, br, ''), got)
    got = run(a, 'git log --oneline -1', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('git in the sandbox: log --oneline', got == (0, short.strip() + ' first\n', ''), got)
    got = run(a, 'echo more >> f.txt; git status --short', {'LOCALAPPDATA': os.path.join(top, 'local')}); check('git in the sandbox: status modified', got[0] == 0 and ' M f.txt' in got[1] and all(x.startswith('??') or x == ' M f.txt' for x in got[1].splitlines()), got)
    got = run(a, "echo '{\"a\":7}' | jq -c .a", {'LOCALAPPDATA': os.path.join(top, 'local')}); check('jq in the sandbox: pipe', got == (0, '7\n', ''), got)
    got = run(a, "echo '{\"a\":7}' > j.json; jq -c .a j.json; rm j.json", {'LOCALAPPDATA': os.path.join(top, 'local')}); check('jq in the sandbox: file', got == (0, '7\n', ''), got)
    out = os.path.join(top, 'out.txt')
    for cmd in (f"echo bad > '{slashes(out)}'", f"cp f.txt '{slashes(out)}'"):
        got = run(a, cmd); check('nothing is written outside: ' + cmd[:8], got[0] != 0 and not os.path.exists(out), got)
    # Pipes can be listed, so another sandbox may well know the name.
    name, first = {'BLOODSH_PIPE': f'bloodsh-box-{os.getpid()}-shared'}, []
    t = threading.Thread(target=lambda: first.append(run(a, 'echo mine > own; sleep 3; echo done', name))); t.start()
    end = time.time() + 20
    while not os.path.exists(os.path.join(a[0], 'own')) and time.time() < end: time.sleep(.05)
    stolen = os.path.join(a[0], 'stolen')
    got = run(b, f"echo x > '{slashes(stolen)}'", name); t.join()
    check('one sandbox has nothing done by the daemon of another', got[0] != 0 and not os.path.exists(stolen), got)
    check('and does not disturb it', first == [(0, 'done\n', '')], first)
finally:
    remove(top)
print(f'{n[0] - len(bad)}/{n[0]} sandbox checks')
sys.exit(bool(bad))
