"""Checks that grep inside bloodsh finds what the real grep finds."""
import os, re, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Baselines, Mcp, fixture_of_dir, temp_dir

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bloodsh.exe'))
d = temp_dir('bloodsh-grep-')
out = temp_dir('bloodsh-grep-')  # outside d, or a search of . would read its own output
def put(p, b):
    p = os.path.join(d, 't', p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)
put('a.py', b'import os\nfoo(bar)\nFOO = 1\nfoo.bar\nx = a|b\nTODO: fix\n')
put('b.txt', b'foo bar\r\nfoobar\r\nTODO\r\n')
put('sub/c.py', b'def foo():\n    return "Dep { name: x }"\nfoo\nno newline foo')
put('sub/deep/d.md', 'caf\u00e9 foo\n\u65e5\u672c foo\n'.encode())
put('sub/latin.txt', b'caf\xe9 foo\nfoo \xff\xfe end\n')
put('u16.txt', 'foo wide\n'.encode('utf-16'))
put('bom.txt', b'\xef\xbb\xbffoo first\nfoo second\n')
put('bin.dat', b'foo\n\0\1\2 foo\nmore foo\n')
put('late.bin', b'foo line\n' * 9000 + b'\0 foo\n')
put('.hidden/e.py', b'foo hidden\n')
put('.gitignore', b'ignored/\n*.log\n')
put('.git/config', b'foo = git\n')
put('ignored/f.py', b'foo ignored\n')
put('x.log', b'foo log\n')
put('node_modules/m/index.js', b'foo module\n')
put('with space/g h.py', b'foo spaced\n')
put('empty.py', b'')
put('[odd]/{x}.py', b'foo odd\n')
put('blank.txt', b'\n\nfoo\n\n')
put('cr.txt', b'foo\rfoo old mac')

pats = ["foo", "FOO", "'foo('", "'foo.bar'", "'^foo'", "'^def foo'", "'f.*r'", "'{ name: x'", "TODO", "'a|b'", "'foo$'", "'fo\\+'", "'foo\\|TODO'",
        "'[fF]oo'", "zzz", "'caf\u00e9'", "'\"Dep'", "'foo '", "' foo'", "'^'", "'.'", "'o*'", "'x?'", "'a+'", "'/foo'", "'\\bfoo\\b'", "'^^foo'", "'f..'", "'^.*foo'", "'*foo'", "-- foo", "-e foo", "-e foo -e TODO"]
epats = ["'foo|TODO'", "'(foo|TODO)'", "'^(def|import) '", "'foo+'", "'foo|'", "'fo{2}'", "'^foo|^TODO'", "'(foo'", "'foo\\('", "'.*'"]
flags = ["-rn", "-r", "-rl", "-rni", "-rnw", "-rnF", "-Rn", "-rc", "-rno", "-rnv", "-rnH", "-rh", "-rnI", "-rs", "-rn -m 1", "-rn -A1", "-rn -C 2", "-rnB1", "-rL", "-rq", "-n -r", "--recursive", "-rnE", "-rniw"]
filt = ["", "--include=*.py", "--include='*.py' --include='*.txt'", "--exclude=*.log", "--exclude-dir=node_modules", "--exclude-dir=.git --exclude-dir=ignored", "--include=*.{py,md}", "--include=*.PY", "--exclude=a*", "--exclude-dir='*od*'", "--include=c.py", "--exclude-dir=sub --include=*.py", "--include='[ab].*'"]
places = [("t", ""), (".", ""), ("t/sub", ""), ("t t/sub", ""), ("t/a.py", ""), ("t/a.py t/sub", ""), ("", ""), ("t/", ""), ("./t", ""), ("nope", ""), ("t/*", ""), ("'t/with space'", ""), ("t/ignored", ""), ("t/node_modules", ""), ("t/empty.py t", "")]
cases = [f"grep {f} {p} t" for f in flags for p in pats]
cases += [f"grep {f} {p} t" for f in ("-rnE", "-rlE", "-rniE", "-rnwE") for p in epats]
cases += [f"grep -rn {i} {p} t" for i in filt for p in ("foo", "'^foo'", "TODO")] + [f"grep -rl foo t {i}" for i in filt]
cases += [f"grep {f} foo {w}" for f in ("-rn", "-rl", "-r") for w, _ in places]
cases += ["grep -rn foo t | grep -v sub", "grep -rn foo t/sub | wc -l", "grep -rn TODO t | wc -l", "grep -rl foo t | wc -l", "grep -rn wide t/ | wc -l", "grep -rn 'more foo' t | wc -l", "grep -rn 'more foo' t && echo yes", "cat t/a.py | grep foo", "cat t/a.py | grep -r foo", "grep foo t/a.py", "grep -c foo t/a.py", "grep -rn", "grep -r foo -n t", "grep -rn \"foo\" t 2>/dev/null",
          "x=foo; grep -rn \"$x\" t", "grep -rn '' t", "grep -rn -e -foo t", "cd t && grep -rn foo sub", "grep -rn 'foo' t && echo yes || echo no", "grep -rnE foo -A 2 t", "find t -name '*.py' | xargs grep -n foo"]
# `-r`/`-R` with files in hand: searched as without `-r`, names and counts as the rules say (one file
# unnamed unless `-H`, several files named in the order given), a missing file or a filter keeping the
# recursive walk, and binary words kept as grep's.
cases += ["grep -rnH foo t/a.py", "grep -rnh foo t/a.py", "grep -Rn foo t/a.py t/b.txt", "grep -rn foo t/b.txt t/a.py",
          "grep -rc foo t/a.py", "grep -rc foo t/a.py t/b.txt", "grep -rno foo t/a.py", "grep -rnv foo t/a.py",
          "grep -rn foo t/sub/c.py", "grep -rn foo t/empty.py", "grep -rn foo t/bin.dat", "grep -rn foo t/a.py t/bin.dat",
          "grep -rIn foo t/bin.dat", "grep -rn -A1 foo t/a.py", "grep -rn --include=*.py foo t/b.txt",
          "cat t/b.txt | grep -rn foo t/a.py -", "grep -rn foo t/a.py nope", "grep -rn foo nope t/a.py"]

def norm(s):
    """Sorted lines, without what the two may word or place differently: text shown before a NUL byte
    is met, group separators, and the text of a pattern error."""
    out = []
    for l in s.replace('\ufffd', '?').split('\n'):
        # bloodsh mentions binary files only when nothing else matched.
        if re.search(r'binary file matches|stopped searching binary file', l): continue
        elif re.match(r'(bgrep: regex|grep: Unmatched)', l): l = 'BAD PATTERN'
        elif re.match(r'(\./)?t/(late|bin)\.\w+[-:]', l) or l == '--': continue
        out.append(l)
    return sorted(out)

m = Mcp(EXE, env={'BLOODSH_QUICK': '0'})
bad, ran, base = [], [0], Baselines('grep_same', temp=d, fixture=fixture_of_dir(d))
def check(cwd, cs):
    # Four independent groups at a time, three greps each, so the PC stays usable.
    with ThreadPoolExecutor(4) as ex:
        for f in [ex.submit(group, cwd, cs[i:i + 3], f'g{i}-') for i in range(0, len(cs), 3)]: f.result()
def group(cwd, part, tag):
    file = lambda k, j: f'{out}/{tag}{2 * k + j}'.replace('\\', '/')
    def cmd(k, j): return f'{"BLOODSH_RG= ; " * (not j)}{{ {part[k]} ; }} > {file(k, j)} 2>&1; echo rc $? >> {file(k, j)}'
    def batch(cmds): m.call('run_batch', t=90, cmds=cmds, cwd=cwd, timeout_ms=60000)
    def said(k, j):
        s = open(file(k, j), encoding='utf-8', errors='replace').read(); os.remove(file(k, j))
        if j: ran[0] += '\nrc ' in '\n' + s
        return norm(s)
    def real(k):
        # Not in the batch when its answer was cached: then it is wanted after all.
        if not os.path.exists(file(k, 0)): batch([cmd(k, 0)])
        return said(k, 0)
    batch([cmd(k, j) for k, c in enumerate(part) for j in (0, 1) if j or c not in base])
    for k, c in enumerate(part):
        r = base.check(c, lambda: real(k), lambda: said(k, 1), lambda a, b: a != b and (c, sorted(set(a) ^ set(b))[:4], len(a), len(b)))
        if r: bad.append(r)
sys.stdout.reconfigure(encoding='utf-8')
check(d, cases)
n = len(cases)
for b in bad[:40]: print('DIFFERENT', *b, sep='\n    ')
print(f'{n - len(bad)}/{n} the same, {ran[0]} ran {base.done()}')
sys.exit(bool(bad) or ran[0] != n)
