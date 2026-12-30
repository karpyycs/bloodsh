"""Whether a program gets the same words from bloodsh as from Bash. Usage: python tests/args.py [path to bloodsh.exe] [words.json]"""
import json, os, random, re, shlex, sys
from mcp_client import Baselines, Later, Mcp, fixture_of_dir, stats_rows, temp_dir

EXE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'bloodsh.exe')
top = temp_dir('bloodsh-args-')
home = os.path.expanduser('~').replace('\\', '/')
c = '/c' + home[2:] if home[1:2] == ':' else home
open(os.path.join(top, 'show.py'), 'w').write('import os, sys, ctypes\nk = ctypes.windll.kernel32; k.GetCommandLineW.restype = ctypes.c_wchar_p\nsys.stdout.buffer.write((repr(sys.argv[1:]) + k.GetCommandLineW().split("show.py", 1)[1] + repr(os.environ.get("ZZ"))).encode("utf-8", "replace"))')
W = ['/dev/null', '//FI', '//f', '//pid', '//F1', '-o/dev/null', 'C:/Program Files (x86)/a', 'C:/a b/c,d', 'C:/a;b', 'C:/a=/x', 'C:/a -I/x', 'c:/a,/b', 'C:/x:/y', 'C://x', home, home + '/a b', c, c + '/', c + '/x y', c + '/no/such', c + '/..', c + '/./a', c + '/a.', c + '/.x', '/c', '/c/', '/C/Windows', '/c/windows/system32', '/tmp', '/tmp/x', '/usr/bin', '/', '//', '//a/b', '/x', '-I' + c, '--to=' + c, 'a=' + c, c + ':' + c, 'a:' + c, c + ';x', 'https://a.b/c?d=e&f=/c/x', 'http://127.0.0.1:80/a:b', 'HEAD:src/a.rs', 'tests/a.py::test_x', 'a/b', './a', '../a/b', 'a//b', '.', '..', '~/x', '~', ':/x', ':x/y',
     'x[0]', 'print(a / b)', 'a/b c', "require('" + home + "/x')", "f('/c/x')", 'x="/c/a"', '"/c/a"', "'/c/a'", '(/c/a)', '{"a":"/c/b"}', '{"a": "/c/b"}', '\n/c/a', ' /c/a', '\t/c/a', '/c/a\n', '/c/a\nb', 'a\\b', 'a\\', 'a b\\', '\\\\a\\b', 'C:\\a\\b', 'C:\\a b\\', 'a"b', 'a\\"b', '', ' ', '*', '*.py', 's*', '?', '[s]how.py', '/c/*', '-n', '/F', '/s/q', '/PID', '//F', '-c', '@a/b', 'a@@/b', '%PATH%', '$x/y', 'é/ü', c + '/é', c + '/a+b', c + '/a,b', c + '/a=b', c + '/(1)', c + '/a@b', '-e/x', '-o=/x', '--x', '-/x', '+/x', ',/x', 'a,/x', 'a;/x', '1/2', '1 /2', '=/x', '#/x', '!/x', '|/x', '&/x', '>/x']
random.seed(5)
W += ['C:/' + ''.join(random.choice(['/', 'c', '/c/', ' ', '=', '.', '..', '-', '"', '\\', 'ab', ';', ',', '(', '~', '@', '$', '%', '+', '&']) for _ in range(random.randint(1, 7))) for _ in range(150)]
for _ in range(700): W.append(''.join(random.choice(['/', '/', 'c', '/c/', ' ', ':', '=', '.', '..', '-', "'", '"', '\\', 'ab', 'C:/', ';', ',', '\n', '(', '~', '*', home, c, '@', '1', '$', 'x/y', '%']) for _ in range(random.randint(1, 6))))
if len(sys.argv) > 2: W += json.load(open(sys.argv[2], encoding='utf-8'))
W = [w for w in W if len(w) < 7000 and '\r' not in w]
STATS = os.path.join(top, 'stats.txt')
os.environ['BLOODSH_PLAIN'] = '1'
off = Later([EXE], env={'BLOODSH_QUICK': 'off'}); on = Mcp([EXE], env={'BLOODSH_QUICK': '0', 'BLOODSH_STATS': STATS})
bad = []; base = Baselines('args', temp=top, fixture=fixture_of_dir(top))
def pair(cmd):
    run = lambda m: lambda: re.sub(r'\d+-\d+\.txt', 'N', m.call('run', cmd=cmd, cwd=top, timeout_ms=20000, t=60))
    def differ(a, b):
        if a == b: return
        i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), 0)
        return cmd, a[max(0, i - 40):], b[max(0, i - 40):]
    r = base.check(cmd, run(off), run(on), differ)
    if r: bad.append(r)
for i in range(0, len(W), 1):
    pair('python show.py ' + shlex.quote(W[i]))
for w in W[:130] + W[-60:]: pair('export ZZ=' + shlex.quote(w) + '; python show.py x')
off.close(); on.close()
rows = stats_rows(STATS)
for x in bad[:30]: print('DIFFERENT', *(ascii(y)[:300] for y in x), sep='\n   ')
n = len(rows); note = base.done()
print(f'{n - len(bad)}/{n} the same, {sum(int(r[4]) for r in rows)} without Bash {note}')
sys.exit(bool(bad))
