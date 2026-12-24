"""Files change between searches, in ways that are easy to miss. Every search must see it."""
import hashlib, os, random, shutil, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp_client import Mcp
EXE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bloodsh.exe')
R = random.Random(5); d = tempfile.mkdtemp(prefix='bloodsh-changed-'); m = Mcp([EXE]); only = Mcp([EXE], env={'BLOODSH_QUICK': 'only'})
WORDS = ['alpha', 'Beta', 'gamma', 'needle', 'NEEDLE', 'delta x', 'k', 'str']
def text(n): return ''.join(' '.join(R.choice(WORDS) for _ in range(4)) + '\n' for _ in range(n)).encode()
def body(): return R.choice([lambda: text(R.randint(0, 20)), lambda: text(1500), lambda: b'\0' + text(9), lambda: b'\0' * 40000 + text(900)])()
files, held, bad, asked, quick = [], {}, [], 0, 0
def path(p): return os.path.join(d, *p.split('/'))
def put(p, b, how='wb'):
    os.makedirs(os.path.dirname(path(p)), exist_ok=True)
    with open(path(p), how) as f: f.write(b)
    if p not in files: files.append(p)
for i in range(300): put(f'{R.choice("abc")}{R.randint(0, 9)}/{R.choice(["x/", ""])}f{i}.{R.choice(["txt", "py"])}', body())

def truth(all, want, fold, ext, list_only):
    """What grep says, worked out the plain way. None when only a binary file matches."""
    out, only_binary, w = [], False, (want.lower() if fold else want).encode()
    for p, b, small in all:
        if (ext and not p.endswith(ext)) or w not in (small if fold else b): continue
        if list_only: out.append(p)
        elif b'\0' in b[:32768]: only_binary = True
        else: out += [f'{p}:{n}:{l.decode()}' for n, l in enumerate(b.split(b'\n'), 1) if w in (l.lower() if fold else l)]
    return None if only_binary and not out else out
def check(why):
    global asked, quick
    asks = [(w, f, e, l) for w in ('needle', 'delta x', 'zz-nothing', 'mark') for f in (0, 1) for e in ('', '.py') for l in (0, 1)]
    all = [(p, open(path(p), 'rb').read()) for p in sorted(files, key=lambda p: [x.upper() for x in p.split('/')])]
    all = [(p, b, b.lower()) for p, b in all]
    def one(a):
        w, f, e, l = a; c = f"grep -r{'l' if l else 'n'}{'i' if f else ''} {f'--include=*{e} ' if e else ''}'{w}'"
        return c, m.call('run', cmd=f'{c} | md5sum', cwd=d), truth(all, *a), only.call('run', cmd=c, cwd=d)
    with ThreadPoolExecutor(6) as ex: rs = list(ex.map(one, asks))
    for c, got, want, direct in rs:
        asked += 1; quick += 'needs bash' not in direct
        if want is None: continue
        if got.split()[0] != hashlib.md5(''.join(x + '\n' for x in want).encode()).hexdigest(): bad.append((why, c, len(want)))

check('new'); time.sleep(2.3); check('settled'); check('remembered')
for turn in range(4):
    for p in R.sample(files, 60):
        if p in held: continue
        q = path(p); s = os.stat(q); old = open(q, 'rb').read(); k = R.randint(0, 8)
        if k == 0: put(p, text(5), 'ab')
        elif k == 1 and len(old) > 9: put(p, b'mark ' + old[5:]); os.utime(q, ns=(s.st_atime_ns, s.st_mtime_ns))        # same size, old date
        elif k == 2: held[p] = open(q, 'ab', buffering=0); held[p].write(b'mark while open\n')                            # stays open
        elif k == 3 and len(old) > 9: held[p] = open(q, 'r+b', buffering=0); held[p].write(b'mark ')                        # same size, stays open
        elif k == 4: os.remove(q); files.remove(p)
        elif k == 5: n = p + '.py'; os.replace(q, path(n)); files.remove(p); files.append(n)
        elif k == 6: put(p, body())
        elif k == 7: t = q + '.tmp'; open(t, 'wb').write(b'mark new\n'); os.utime(t, ns=(s.st_atime_ns, s.st_mtime_ns)); os.replace(t, q)
        elif k == 8: put(f'new{turn}/{len(files)}.py', b'mark needle\n')
    check(f'turn {turn}, at once'); time.sleep(2.3); check(f'turn {turn}, later')
    for p in list(held):
        if R.random() < .5: held[p].write(b'needle again\n'); held.pop(p).close()
    check(f'turn {turn}, closed')
for f in held.values(): f.close()
m.close(); only.close(); shutil.rmtree(d, ignore_errors=True)
for b in bad[:20]: print('WRONG', *b)
print(f'{asked - len(bad)}/{asked} searches right after changes, {quick} without Bash')
sys.exit(bool(bad) or quick < asked // 3)
