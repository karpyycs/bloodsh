"""Programs started without Bash must get the same words, folder and settings, and answer the same."""
import json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Baselines, Later, Mcp, fixture_of, stats_rows, temp_dir

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bloodsh.exe'))
sys.stdout.reconfigure(encoding='utf-8')
d = temp_dir('bloodsh-direct-')
FIX = {}
def put(p, s):
    FIX[p] = s; os.makedirs(os.path.dirname(os.path.join(d, p)), exist_ok=True); open(os.path.join(d, p), 'w', encoding='utf-8', newline='\n').write(s)
put('say.py', 'import sys, os\nprint(ascii(sys.argv), os.getcwd())\nprint("err", file=sys.stderr, flush=True)\n')
put('code.py', 'import sys\nsys.exit(int(sys.argv[1]))\n')
put('in.py', 'import sys\nprint(repr(sys.stdin.read()))\n')
put('sub dir/say.py', 'import os; print(os.getcwd())\n')
put('tests/test_a.py', 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertEqual(1, 1)\n')
for a in (['init', '-q'], ['config', 'core.autocrlf', 'false'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'one']): subprocess.run(['git', *a], cwd=d, check=True, capture_output=True)

WORDS = ['a', "'a b'", '"a b"', '"a\\"b"', "'a\\b'", "'a\\\\'", "'a b\\'", '""', "''", 'a\\ b', "'$HOME'", '"it\'s"', 'é', "'日本 x'", "'*'", "'a *'", '*.py', '/c/Windows', '--x=/c/a', '-I/c/a', 'a/b', './a', '../a', 'C:/a', 'a:b', 'a/b:c/d', 'https://x.y/z', "'%PATH%'", "'a&b|c'", "'^a'", "'a\nb'", '{a,b}', '~', '-', '--', "'a=b c'", "'\"'", "'\\\"'", "'a,/b'", '@x', '$x', "'!'", '#x', 'x#y', "'[a]'", "'(a)'"]
C = [f'python say.py {w}' for w in WORDS] + [f'python say.py {a} {b}' for a, b in zip(WORDS, reversed(WORDS))]
C += [f'python code.py {n}' for n in (0, 1, 2, 3, 127, 255)]  # Bash calls 256 a success and -1 127
C += ['python say.py 2>&1', 'python say.py 2>/dev/null', 'python say.py >/dev/null', 'python say.py > /dev/null 2>&1', 'python in.py', 'python nope.py', 'python -c "print(1)"', "python -c 'import sys; print(sys.version_info[0]); print(2 * 3)'", 'python -c "\nimport os\nprint(os.sep, 7 // 2)\n"',
      'cd "sub dir" && python say.py', 'cd nope && python say.py', 'cd "sub dir"; python say.py', 'cd .. && python say.py', 'python say.py && echo x', 'python say.py | head -1', 'python say.py; echo $?', '! python code.py 0', 'X=1 python say.py', 'python -m unittest discover tests 2>&1 | grep OK', 'python -c "import os; print(sorted(k for k in os.environ if k.upper() in (\'HOME\', \'PATH\', \'TEMP\', \'USERPROFILE\', \'MSYSTEM\')))"', 'python -c "import os; print(os.path.normcase(os.environ[\'HOME\']))"', 'python -c "import shutil; print(shutil.which(\'git\'), shutil.which(\'sed\'))"', 'python3 say.py a', 'py -c "print(1)"',
      'git log --oneline --format=%s', 'git show HEAD:say.py', 'git nope', 'git add say.py', 'git commit -m "none"', 'git config user.name', 'git checkout -b x/y', 'git branch', 'git diff --stat', 'git rev-parse --show-toplevel', 'git config --global --list | wc -l', 'cargo --version', 'node -v', 'git stash', 'nosuchprogram a']
bad = []; base = Baselines('direct', temp=d, fixture=fixture_of(FIX))
def pair(c):
    run = lambda m: lambda: m.call('run', cmd=c, cwd=d, timeout_ms=60000, t=90)
    # Those of git see and change the one folder both share, so Bash always has its turn there.
    r = base.check(c, run(off), run(on), lambda a, b: a != b and (c, a, b), keep=c not in turn)
    if r: bad.append(r)
STATS = os.path.join(d, '.git', 'stats.txt')
off = Later([EXE], env={'BLOODSH_QUICK': 'off'})
os.environ['BLOODSH_QUICK'] = '0'; on = Mcp([EXE], env={'BLOODSH_STATS': STATS, 'BLOODSH_QUICK': '0'})
# Those that change the repo run in order, the others side by side.
turn = [c for c in C if c.startswith('git')]
with ThreadPoolExecutor(min(6, os.cpu_count())) as ex: list(ex.map(pair, (c for c in C if c not in turn)))
subprocess.run(['git', 'branch', '-f', 'main2'], cwd=d)
for c in turn:
    pair(c)
    if 'checkout' in c: bad = [b for b in bad if b[0] != c]  # the second finds the branch there
off.close(); on.close()
rows = stats_rows(STATS)
without = sum(int(r[4]) for r in rows)
# What agents run all day must take the short way.
for c in ('python say.py a', 'python -m unittest discover tests', 'cd "sub dir" && python say.py', 'git add say.py', 'python say.py 2>&1'):
    one = STATS + '1'
    if os.path.exists(one): os.remove(one)
    m = Mcp([EXE], env={'BLOODSH_STATS': one}); m.call('run', cmd=c, cwd=d); rows = stats_rows(one); m.close()
    if not rows or rows[0][4] != '1': bad.append((c, 'should not need Bash', ''))
for c, a, b in bad: print('DIFFERENT', json.dumps(c, ensure_ascii=False), '\n   bash  ', json.dumps(a, ensure_ascii=False)[:400], '\n   direct', json.dumps(b, ensure_ascii=False)[:400])
print(f'{len(C) - len(bad)}/{len(C)} programs the same, {without} without Bash {base.done()}')
sys.exit(bool(bad))
