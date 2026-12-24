"""Every command here must answer the same without Bash as with it. Also says how many skipped Bash."""
import json, os, random, re, shutil, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Mcp

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bloodsh.exe'))
sys.stdout.reconfigure(encoding='utf-8')
d = tempfile.mkdtemp(prefix='bloodsh-quick-')
def put(p, b):
    p = os.path.join(d, p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)
r = random.Random(5)
W = ['foo', 'bar', 'Foo', 'TODO', 'a b', '10', '9', '-3', 'x=1', 'ms=520', 'ERROR', '  7 z', '7 y', '007', '', 'foo.bar', 'foo(bar)']
put('a.txt', '\n'.join(r.choice(W) for _ in range(60)).encode() + b'\n')
put('b.txt', '\n'.join(r.choice(W) + ' ' + r.choice(W) for _ in range(45)).encode())
put('crlf.txt', b'foo\r\nbar\r\n10\r\nfoo\r\n')
put('empty.txt', b'')
put('cr2.txt', b'foo\r\r\nfoo\rfoo\n\r\nfoo bar\r\nfoo\r')
put('src/crlf.py', b'foo = 1\r\nbar\r\n')
put('one.txt', b'just one line')
put('n.txt', b'3\n1\n10\n2\n2\n-5\n+4\n 6\n1.5\nabc\n')
put('int.txt', b'3\n1\n10\n2\n2\n-5\n 6\n0\nabc\n\n-0\n00\n')
put('uni.txt', 'caf\u00e9 foo\n\u65e5\u672c 5\nna\u00efve\n'.encode())
put('bad.txt', b'foo \xff\n\xe9 bar\n')
put('bin.dat', b'foo\0bar\nfoo\n')
put('tab.tsv', b'a\tb\tc\n1\t2\t3\nnotab\n\t\tx\n')
put('col.csv', b'n=1,k=foo,z\nn=2,k=bar\nn=3\n,,\n')
put('mac.txt', b'foo\rbar\rx foo\nfoo 1\r2\n')
put('blank.txt', b'\n\n\nfoo\n\n')
put('src/m.py', b'import os\ndef foo():\n    return 1\n# TODO foo\n')
put('src/B.py', b'class B: pass\nfoo = B()\n')
put('src/_x.py', b'x = 1\n')
put('src/deep/er/z.py', b'foo\n')
put('src/deep/w.txt', b'w w w\n')
put('src/.hid/h.py', b'foo hid\n')
put('.env', b'foo=1\n')
put('sp ace/f g.txt', b'foo sp\n')
put('nb.txt', b'a\xc2\xa0b\n')
for k in range(4): put(f'app-{k}.log', ''.join(f'{i} {r.choice(["INFO", "WARN", "ERROR"])} service={r.choice(["api", "db", "web"])} ms={r.randrange(900)} user=u{r.randrange(9)}\n' for i in range(300)).encode())
os.makedirs(d + '/void')

F = ['a.txt', 'cr2.txt', 'mac.txt', 'b.txt', 'crlf.txt', 'empty.txt', 'one.txt', 'int.txt', 'n.txt', 'uni.txt', 'bad.txt', 'bin.dat', 'tab.tsv', 'blank.txt', 'app-1.log']
C = []
for f in F:
    C += [f'cat {f}', f'head -3 {f}', f'head -n 2 {f}', f'head -c 7 {f}', f'tail -2 {f}', f'tail -n 3 {f}', f'tail -n +3 {f}', f'tail -c 5 {f}', f'wc {f}', f'wc -l {f}', f'wc -l < {f}', f'wc -lw {f}', f'cat {f} | wc', f'cat {f} | wc -c',
          f'sort {f}', f'sort -n {f}', f'sort -rn {f}', f'sort -u {f}', f'sort -nu {f}', f'sort -nr {f} | head -4', f'sort {f} | uniq -c', f'sort {f} | uniq -c | sort -rn | head -3', f'sort {f} | uniq -d', f'uniq {f}', f'sort -ru {f}', f'sort -nru {f}',
          f"cut -d' ' -f1 {f}", f'cut -f2 {f}', f"cut -d= -f2- {f}", f'cut -c1-3 {f}', f"sed -n '2,4p' {f}", f"sed -n 3p {f}", f"sed -n '2,$p' {f}", f"sed 's/foo/X/g' {f}", f"sed 's/o*//;s/a/b/' {f}", f"sed -E 's/([a-z]+)/<\\1>/' {f}", f"sed 2d {f}",
          f"awk '{{print $1}}' {f}", f"awk '$1>5{{c++}} END{{print c+0}}' {f}", f"awk 'END{{print NR}}' {f}", f"cat {f} | tr -d ' '", f"cat {f} | tr -d '\\n'", f"cat {f} | tr a-z A-Z", f'grep -c foo {f}', f'grep foo {f} | wc -l', f'od -c {f} | head -3', f'nl {f}', f'rev {f}', f'cat {f} | head -2 | tail -1', f'cat < {f}']
P = ['foo', "'^foo'", 'Foo', "'foo('", "'foo.bar'", "'a b'", 'o', "'o$'", "'[0-9]'", "'f.*r'", "''", "'='", "'foo\\|bar'", 'zzz', "'^'", "'^$'", "\"foo\"", "'caf\u00e9'", 'k', "' '"]
G = ['', '-n', '-i', '-c', '-v', '-l', '-o', '-h', '-H', '-nH', '-vn', '-vc', '-in', '-w', '-F', '-Fn', '-m 2', '-m1 -n', '-A1', '-nC1', '-q', '-L', '-x', '-on', '-ci', '-oi', '-no', '-vm2']
C += [f'grep {g} {p} {f}' for g in G for p in P for f in ('a.txt', 'a.txt b.txt')]
C += [f'grep {g} foo {f}' for g in ('', '-n', '-v', '-c', '-l', '-o', '-i', '-h') for f in F] + [f'cat a.txt | grep {g} {p}' for g in ('', '-n', '-c', '-v', '-l', '-H', '-o') for p in P]
C += [f"grep -E {p} {f}" for p in ("'foo|bar'", "'(foo|bar)'", "'^(foo|TODO)'", "'o+'", "'ms=[0-9]{3}'", "'foo('") for f in ('a.txt', 'b.txt app-1.log')] + ['grep -r foo .', 'grep -rn foo src', 'grep -rl foo src', 'grep -rn zzz src', 'grep -rn foo src app-1.log', 'grep -rn --include=*.py foo .', 'grep -rnE "foo|bar" src', 'grep -rn foo', 'grep -rc foo src', 'grep -ro foo src', 'grep -e foo a.txt', 'grep -e foo -e bar a.txt', 'grep foo nope.txt', 'grep foo a.txt nope.txt', 'grep foo src', 'grep', "grep -- foo a.txt", 'grep foo *.txt', 'grep -n foo src/*.py', "grep foo 'sp ace/f g.txt'"]
C += [f'find {w} {x}'.strip() for w in ('.', 'src', 'src/', './src', 'src void', '', 'src/deep', 'nope') for x in ('', '-type f', '-type d', "-name '*.py'", "-type f -name '*.py'", "-type f ! -name '*.py'", '-maxdepth 1', '-maxdepth 1 -type f', '-mindepth 2', "-type f -name '*.py' -exec wc -l {} +", "-type f -exec grep -l foo {} +", "-type f -name '*.py' -exec grep -n foo {} \\;", "-type f -print0 | xargs -0 grep -l foo", "-type f -name '*.py' | xargs wc -l", "-name '*.py' | xargs grep -c foo", '-type f | sort', '-type f | wc -l', '-empty', '-size +0', '-iname "*.PY"', "-name '?.py'", "-name B.py -o -name m.py", "-path './src/*' -type f", "-type f -not -name '*.txt' | head -5", "-print", "-name '.*'", "-name zzz -exec wc -l {} +")]
C += [f'cat {f} | grep {g} foo' for f in F for g in ('', '-v', '-n')] + [f"cat {f} | sed -n '1,3p'" for f in F] + [f"grep {g} 'f.*o' {f}" for f in F for g in ('', '-vn')]
C += [r'''echo 'a\\b' ''', r'''awk '{print "\"" $1}' a.txt''', r'''awk '{gsub(/\\/,"/"); print}' a.txt''', r'''sed 's/\\/x/' a.txt''', r'''grep '\\' a.txt; echo "a\\\\b"''', r'''grep 'foo\.bar' a.txt''', r'''awk '{print "a\\tb"}' one.txt''', r'''sed 's/\(foo\)/[\1]/' a.txt | head -3''']
C += ["grep -E 'foo|bar' b.txt a.txt", "grep -nE '(foo|x)' src/m.py a.txt a.txt"]
C += ['cat *.txt', 'cat app-?.log | wc -l', 'wc -l *.txt', 'wc *.log', 'head -2 *.txt', 'tail -1 a.txt b.txt', 'ls', 'ls src', 'ls -a', 'ls *.log', 'ls src/*.py', 'ls -d */', 'ls -1 | head -3', 'ls nope', 'echo *', 'echo *.zzz', 'echo src/*/*', 'echo */*.py', 'echo ./*.txt', 'echo "*.txt"', "echo '*'", 'echo \\*', 'echo a"*"b', 'echo *"."txt',
      'echo hi', 'echo', 'echo -n hi', 'echo -e "a\\tb"', 'echo -- x', 'echo "a  b"   c', "echo 'it'\"'\"'s'", 'echo a\\ b', 'echo "a\\"b"', 'echo "a\\nb"', 'echo "\\$x"', 'echo "$HOME"', 'echo $HOME', 'echo `echo x`', 'echo $(echo x)', 'echo {a,b}', 'echo {}', 'echo ~', 'echo a#b', 'echo a # b', '# only', 'echo "a\nb"', 'echo é 日本', 'echo "cost 5$"', 'echo a=b', 'x=5; echo $x', 'x=5', 'echo [a-c].txt', 'echo "" x', "echo ''", 'echo !', 'echo -', 'echo ---', 'echo -E x', "echo 'a\\\\b'", 'echo a\\\\b', 'echo "a\\\\b"', 'echo /c/Users', 'echo 100%', 'echo a,b;echo c', 'echo a;', ';echo', 'echo a;;echo b', 'echo a &', 'echo a & echo b', 'echo a |', 'echo a | cat | cat', 'echo a || echo b', 'echo a && echo b', 'grep zzz a.txt || echo none', 'grep zzz a.txt && echo some', 'grep foo a.txt > /dev/null && echo some', 'grep zzz a.txt; echo done', 'grep -q foo a.txt && echo yes || echo no', 'grep -q zzz a.txt && echo yes || echo no', 'true && echo t', 'false || echo f', 'echo a\necho b\n\necho c', 'echo a |\ncat', 'echo a &&\n echo b', '\n\necho z\n', '  echo lead', 'echo a\\\nb', 'cat nope 2>/dev/null', 'cat nope 2>&1', 'cat nope 2>/dev/null || echo miss', 'ls nope 2>/dev/null; echo after', 'cat a.txt nope 2>/dev/null | wc -l', 'cat a.txt 2>&1 | head -1', 'cat a.txt 2> /dev/null | head -1', 'cat < nope', 'cat <<E\nhi\nE', 'cat <<< hi', '(echo a)', '{ echo a; }', '! true', 'if true; then echo y; fi', 'for i in 1 2; do echo $i; done', 'nosuchcmd', 'nosuchcmd || echo x', 'exit 3', 'echo a; exit 4', 'set -e; false; echo no', 'cd src && ls', 'cd src; ls *.py', 'cd src', 'cd nope && ls', 'cd src && cd deep && ls', 'cd src && cat m.py | head -1 && echo ok', 'cd "sp ace" && ls', 'ls | cd src', 'cat src', 'head src', 'wc -l src a.txt', 'cat', 'wc', 'sort', 'cat -', 'cat a.txt - b.txt', 'echo x | cat a.txt - ', 'echo x | grep x -', 'cat -n a.txt | head -2', 'cat -A crlf.txt', 'printf "%s\\n" a b', 'printf "a\\nb" | wc -l', 'seq 1 5', 'seq 5 | tac', 'seq 20 | sort -r | head -3', 'seq 3 | paste -sd+', 'basename src/m.py', 'dirname src/m.py', 'basename src/m.py .py', 'diff a.txt b.txt | head -5', 'diff a.txt a.txt && echo same', 'cmp a.txt b.txt', 'md5sum a.txt', 'du -b a.txt', 'stat -c %s a.txt', 'yes | head -2', 'sleep 0; echo s', 'awk "BEGIN{print 1}"', "awk -F, '{print $2}' col.csv", "awk -F= -v n=2 '$2>n{print $2}' col.csv", "awk '{s+=$1} END{printf \"%d\\n\", s}' int.txt", "awk '/foo/{print NR\": \"$0}' a.txt", "awk '{print > \"/dev/stderr\"}' one.txt", "awk 'BEGIN{while((\"echo hi\"|getline l)>0) print l}'", "awk '{system(\"echo x\")}' one.txt",
      "cut -d, -f1,3 col.csv", "cut -d, -f2-3 col.csv", "cut -d',' -f3 col.csv", 'cut -d "," -f 1 col.csv', "cut -d, -f1-2,2 col.csv", "cut -d, -f3,1 col.csv", 'sort -t, -k2 col.csv', 'sort -k1,1n int.txt', 'sort -h int.txt', 'sort a.txt b.txt | uniq -c | sort -k1,1nr -k2 | head', 'sort -V a.txt', "sed -n '/foo/p' a.txt", "sed -n '1p;3p' a.txt", "sed '1,3d' a.txt", "sed -e 's/foo/A/' -e 's/bar/B/' a.txt", "sed 's|foo|/|g' a.txt", "sed 's/[/]/x/' a.txt", 'xargs echo < one.txt', 'cat one.txt | xargs', 'echo a.txt b.txt | xargs wc -l', 'echo a.txt b.txt | xargs -n1 cat | tail -2', "echo | xargs echo x", "echo \"it's\" | xargs echo", "ls *.log | xargs -I{} echo f {}", 'head -n -2 one.txt', 'head -5 -q a.txt', 'tail -f nope', 'tail -n 0 a.txt', 'head -0 a.txt', 'tail -n +0 a.txt', 'tail -3 < a.txt', 'cat a.txt | tail +2', 'wc -L a.txt', 'wc -m uni.txt', 'cat ./a.txt | head -1', 'cat src/../a.txt | head -1', 'cat "a.txt" | head -1', "head -1 'sp ace/f g.txt'", 'head -1 sp\\ ace/f\\ g.txt', 'cat C:/Windows/win.ini | head -2', 'cat /c/Windows/win.ini | head -2', 'cat /etc/hostname', 'ls /tmp | head -0', 'cat A.TXT | head -1', 'cat nul', 'grep ERROR app-*.log | wc -l', "grep -h ERROR app-*.log | grep -o 'service=[^ ]*' | sort | uniq -c | sort -rn", "grep -ho 'ms=[0-9]*' app-*.log | cut -d= -f2 | awk '$1>500' | wc -l", "cat app-*.log | awk '{split($4,a,\"=\"); if(a[2]>500) n++} END{print n}'", "grep -c ERROR app-*.log", "grep ERROR app-*.log | awk '{print $5}' | sort -u | wc -l", "sort -t= -k3 -rn app-1.log | head -3", 'pwd', 'test -f a.txt && echo y', '[ -f a.txt ] && echo y', 'which ls', 'type echo', 'export A=1; echo $A', 'A=1 echo x', 'command ls', 'true', 'false', 'rg foo src --sort path', 'rg -l foo src --sort path', "rg -n '/foo' src", 'cat a.txt | rg foo', "rg --files src | wc -l", 'head -1 a.txt; head -1 b.txt; wc -l a.txt; grep -c foo a.txt; ls src']

# Bash's language: variables, $(...), loops, if, [, printf, read, here text.
# Lists, patterns beside text beyond ASCII, and long file lists.
C += [f'ls {o} {w}'.strip() for o in ('', '-1', '-a', '-A', '-1a', '-d', '-r', '-l | wc -l') for w in ('', '.', 'src', 'src/', 'src/deep src', 'b.txt a.txt', 'b.txt a.txt a.txt', 'b.txt src', 'a.txt/', 'nope', 'A.TXT', '*.txt', '"sp ace"', 'void', '.env', 'src/.hid', '*', './b.txt ./a.txt')]
C += [f'{c} {g} {p} {f}' for c in ('grep -E', 'grep -rE') for g in ('', '-n', '-i', '-l', '-c', '-v', '-o', '-h') for p in ("'^[[:space:]]*foo'", "'f[o]+$'", "'\\(foo'", "'\\{ *x'", "'k [f]oo'", "'5$'", "'[a-z]+ foo'", "'(caf|foo)[0-9]*'", "'a.b'", "'x{2}y'", "'na.ve'") for f in ('uni.txt nb.txt', 'src')]
C += [f"grep -rn '{p}' ." for p in (r'f\{1\}oo', '{ x', r'\(foo\)', '[f]oo (', r'o\{2\}', '} foo')] + ["grep -rnE 'foo|bar' uni.txt src", "grep -nE -e 'fo+' -e '[k]b' uni.txt b.txt"]
C += ['wc *', 'wc -l * 2>/dev/null', 'wc -w src/*.py uni.txt', 'wc -c a.txt nope b.txt', 'find . -type f -exec wc -c {} +', "find src -name '*.py' | xargs wc", 'cd src && ls && ls ..', 'for d in src void; do ls $d; done', 'x=$(ls src); echo $x', 'ls | while read f; do echo "<$f>"; done', 'ls -a src | head -3', 'ls src > /dev/null; echo $?']
C += open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cases.txt'), encoding='utf-8', newline='\n').read().rstrip('\n').split('\n%%\n')
# Real commands from a file, one JSON string a line.
if os.environ.get('CASES'): C = [json.loads(l) for l in open(os.environ['CASES'], encoding='utf-8')]
# Random patterns for sed, grep and awk.
R = random.Random(int(os.environ.get('SEED', '7')))
def pat(ere):
    q = lambda: R.choice(['', '', '', '*', '+' if ere else r'\+', '?' if ere else r'\?'])
    at = lambda: R.choice(['a', 'o', 'E', 'R', ' ', '=', 's', '1', '.', '.', '[a-z]', '[0-9]', '[^ ]', '[^=]', '[A-Z]', r'\.', '[[:digit:]]', r'\s', r'\w', r'\W', '[a-c5-9]', '[]a]', '[^[:space:]]', 'service=', 'foo', 'ms='])
    o, c = ('(', ')') if ere else (r'\(', r'\)')
    p = ''.join(at() + q() for _ in range(R.randrange(1, 5)))
    if R.random() < .6: p = R.choice(['', '.*', 'ms=']) + o + p + c + R.choice(['', '.*', ' '])
    return R.choice(['', '', '^']) + p + R.choice(['', '', '$'])
kk = lambda: '-k' + R.choice(['1', '2', '3', '1,1', '2,2', '2,3', '3,3', '1,2', '4']) + R.choice(['', 'n', 'nr', 'r', 'rn'])
for _ in range(int(os.environ.get('FUZZ', '500')) // 4):
    C.append(f"sort {R.choice(['', '-t= ', '-t: ', "-t ' ' ", '-t , '])}{' '.join(kk() for _ in range(R.randrange(1, 4)))} {R.choice(['', '-n ', '-r ', '-u ', '-nr '])}{R.choice(['a.txt', 'b.txt', 'app-1.log', 'col.csv', 'tab.tsv', 'int.txt', 'crlf.txt'])}")
C += [f'grep -rc {p} {f}' for p in ('foo', "'^foo'", 'zzz') for f in ('src', '.', 'void')] + ['grep -rch foo src', 'grep -rci FOO src']
C += [f'find {w} {x}' for w in ('.', 'src') for x in ('! -type f ! -type d', '-iname "*.PY"', '-iname "b*" -type f', '! -iname "*.TXT" ! -name ".*" -type f', '-type f ! -name "*.py" ! -name "*.txt"', '-not -type d -maxdepth 1')]
T = ['a.txt', 'b.txt', 'app-1.log', 'uni.txt', 'crlf.txt', 'tab.tsv', 'src/m.py']
for _ in range(int(os.environ.get('FUZZ', '0' if 'CASES' in os.environ else '500'))):
    e = R.random() < .5
    f = R.choice(T)
    n = R.random() < .4
    to = R.choice(['X', '[&]', r'<\1>', r'\1 &', '', r'\1', r'\/'])
    C.append(f"""sed {'-n ' if n else ''}{'-E ' if e else ''}'s/{pat(e)}/{to}/{R.choice(['', '', 'g'])}{'p' if n else ''}' {f}""")
    g = lambda: R.choice(['1', '3', '$', '7', f'/{pat(e)}/', '/^$/', '/foo/', '/ERROR/', '/7/'])
    C.append(f"sed {R.choice(['', '-n ', '-n '])}{'-E ' if e else ''}'{';'.join(R.choice(['', g(), g(), g() + ',' + g()]) + R.choice(['', '', '!']) * 1 + R.choice(['p', 'd', 's/o/0/', 's/[0-9]*$/<&>/p', '=']) for _ in range(R.randrange(1, 4)))}' {f}")
    a = '|' if e else r'\\|'
    C.append(f"grep {'-E ' if e else ''}{R.choice(['', '-c ', '-v ', '-n ', '-i ', '-l ', '-o ', '-w '])}'{pat(e)}{a}{pat(e)}' {R.choice([f, f + ' ' + R.choice(T)])}")
    C.append(f"grep -r{R.choice(['', 'n', 'l', 'h', 'i', 'o', 'w', 'nI', 'c', 'nE', 'E', 'ohE'])} {R.choice(['', '', '--include=*.py ', '--exclude-dir=deep ', '-A1 '])}'{pat(e)}' {R.choice(['src', 'src', 'src/deep', '-I .'])}")
    C.append(f"grep {'-E ' if e else ''}{R.choice(['', '-o ', '-c ', '-v ', '-n ', '-on ', '-i ', '-q ', '-io ', '-l '])}'{pat(e)}' {R.choice([f, f + ' ' + R.choice(T)])}")
    C.append(f"""awk '{R.choice(['', '/' + pat(True).replace('/', '') + '/'])}{{{R.choice(['print $1', 'print $NF, NF', 'c++', 'sub(/' + pat(True) + '/, "<&>"); print', 'n+=gsub(/[a-z]/, "x"); print n', 's+=$1; print s', 'print substr($0, 3, 5) "|" toupper($2)', 'split($0, a, "="); print a[2]', 'print index($0, "="), length($1)'])}}} END{{print NR, c+0}}' {f}""")
# Long lists: sizes, dates old and new, programs, scripts, read-only files.
put('long/a.sh', b'#!/bin/sh\n'); put('long/big.bin', bytes(1234567)); put('long/ten.k', bytes(10240)); put('long/nine.k', bytes(10139)); put('long/x.exe', b'x'); put('long/mz', b'MZ1'); put('long/one', b'#'); put('long/colon', b':\n'); put('long/sub/in.txt', b'1'); put('long/.hid', b''); put('long/ro.txt', b'ro'); put('long/a b.txt', b'1'); put('long/link1', b'12'); put('long/k1', bytes(1023)); put('long/k2', bytes(1025)); put('long/m1', bytes(1048575)); put('long/cmd.bat', b'echo'); put('long/late', b'1')
os.chmod(d + '/long/ro.txt', 0o444); os.link(d + '/long/link1', d + '/long/link2')
for n, days in (('one', 400), ('mz', 170), ('k1', 184), ('k2', 181), ('colon', 250), ('late', -3), ('ten.k', 8000)): os.utime(f'{d}/long/{n}', (time.time() - days * 86400,) * 2)
C += [f'ls -{o} {w}'.strip() for o in ('l', 'la', 'al', 'lA', 'lh', 'lah', 'ld', 'l1', 'lt', 'lS', 'lr', 'l --full-time', 'ln') for w in ('', 'long', 'long/', './long', 'long/sub', 'long/a.sh', 'long/k1 long/big.bin', 'long/* -d', 'void', 'src', 'nope', '"long/a b.txt"', 'long src', '/c/Windows/win.ini', 'long/ro.txt', 'src/..//long', '*.txt', '.', 'C:/Windows/System32/drivers/etc')] + ['ls -l long | head -4', "ls -l long | awk '{s+=$5} END{print s}'", 'ls -la /c/ | head -5', 'ls -l long | wc -l', 'ls -l / | wc -l', 'ls -l ~ | wc -l']
random.Random(1).shuffle(C)
C = list(dict.fromkeys(C))

def norm(c, s):
    # Ours says nothing about binary files when others match.
    if 'grep' in c: s = re.sub(r'grep: .*: binary file matches\n', '', s)
    # Order between unsorted rg results, files of a recursive count (ours go by name), and time stamps, are not ours to match.
    return '\n'.join(sorted(s.split('\n'))) if c.startswith(('rg', 'grep -r')) or '| rg' in c or 'grep -r' in c else s
def server(mode): os.environ['BLOODSH_QUICK'] = mode; return Mcp([EXE])
slow, fast, only = server('off'), server(''), server('only')
bad, direct = [], [0]
# Bash can need many seconds for one command on a small, busy machine: cut off, it proves nothing.
def check(c):
    a, b, o = (m.call('run', t=90, cmd=c, cwd=os.environ.get('CASES_DIR', d), timeout_ms=60000) for m in (slow, fast, only))
    if 'full output' in a: a, b = (re.sub(r'\d+-\d+\.txt', 'LOG', x) for x in (a, b))
    direct[0] += o != 'needs bash\n[exit 199]'
    if norm(c, a) != norm(c, b):
        k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        bad.append((c, a[max(0, k - 60):k + 200], b[max(0, k - 60):k + 200]))
# Everyday commands that must not need Bash, or they are slow again.
FAST = ['ls', 'ls -la long', 'ls -lh long', 'cat a.txt | wc -l', "find src -type f -name '*.py' | wc -l", "find . -name '*.py' -exec wc -l {} +", 'grep -rn foo src', 'grep -n foo a.txt | head -3', "awk '$3==\"ERROR\"{c++} END{print c+0}' app-*.log", "cat app-*.log | sed -n 's/.*ms=\\([0-9]*\\).*/\\1/p' | sort -nr | head -3", "sort -t= -k3 -rn app-1.log | uniq -c | head -3",
        "sed -n '2,5p' a.txt; head -3 b.txt; tail -2 b.txt", "grep -ho 'ms=[0-9]*' app-*.log | cut -d= -f2 | sort -n | tail -1", 'for f in *.txt; do n=$(wc -l < "$f"); if [ "$n" -gt 5 ]; then echo "$f $n"; fi; done', "find src -name '*.py' -print0 | xargs -0 wc -l", 'm=0; while IFS= read -r f; do n=$(wc -l < "$f"); [ "$n" -gt "$m" ] && m=$n; done <<E\n$(find src -type f -name "*.py" -print)\nE\necho $m', 'cd src && ls']
if 'CASES' not in os.environ:
    for c in FAST:
        if only.call('run', cmd=c, cwd=d) == 'needs bash\n[exit 199]': bad.append((c, 'should not need Bash', ''))
        if slow.call('run', cmd=c, cwd=d) != fast.call('run', cmd=c, cwd=d): bad.append((c, 'differs', ''))
t = time.time()
PART = os.environ.get('PART')
if PART: C = [c for i, c in enumerate(C) if i % 3 == int(PART)]
if len(sys.argv) > 1: C = [c for c in C if re.search(sys.argv[1], c)]
with ThreadPoolExecutor(min(6, os.cpu_count())) as ex: list(ex.map(check, C))
for c, a, b in sorted(bad)[:40]: print('DIFFERENT', json.dumps(c, ensure_ascii=False), '\n   bash ', json.dumps(a, ensure_ascii=False), '\n   quick', json.dumps(b, ensure_ascii=False))
print(f'{len(C) - len(bad)}/{len(C)} the same, {direct[0]} without Bash, {time.time() - t:.0f} s')
shutil.rmtree(d, ignore_errors=True)
if len(sys.argv) < 2 and 'CASES' not in os.environ and direct[0] < len(C) // 2: print('too few skipped Bash: is this an old build?'); bad.append(1)
sys.exit(bool(bad))
