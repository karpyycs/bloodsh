"""Every command here must answer the same without Bash as with it. Also says how many skipped Bash."""
import json, os, random, re, shutil, sys, time
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Baselines, Later, Mcp, fixture_of_dir, stats_rows, temp_dir

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bloodsh.exe'))
sys.stdout.reconfigure(encoding='utf-8')
# One folder further down: `ls -la` shows the time of `..` too, and any program may change that of the shared one.
top = temp_dir('bloodsh-quick-'); d = os.path.join(top, os.path.basename(top)); os.mkdir(d)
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
C += ['diff a.txt b.txt; echo $?', 'diff a.txt a.txt; echo $?', 'diff b.txt a.txt; echo $?', 'diff -q a.txt b.txt; echo $?', 'diff -q a.txt a.txt; echo $?',
      'diff --label=A --label=B -u a.txt b.txt; echo $?', 'diff -U1 --label=A --label=B a.txt b.txt; echo $?', 'diff -U0 --label=A --label=B a.txt b.txt; echo $?',
      'diff -U5 --label=A --label=B a.txt b.txt; echo $?', 'diff --unified=1 --label=A --label=B b.txt a.txt; echo $?',
      "diff <(printf 'x\\ny\\n') <(printf 'x\\nz\\n'); echo $?", "diff -u --label=A --label=B <(echo a) <(echo b); echo $?",
      "diff -q <(echo a) <(echo b); echo $?", "diff <(echo a) <(echo a); echo $?",
      "printf 'X\\n' > e1; printf 'x\\n' > e2; diff -i e1 e2; echo $?", "printf 'X\\n' > e1; printf 'x\\n' > e2; diff -i -u --label=A --label=B e1 e2; echo $?",
      "printf 'x  y\\n' > e1; printf 'x y\\n' > e2; diff -b e1 e2; echo $?", "printf 'x  y\\n' > e1; printf 'x y\\n' > e2; diff -w e1 e2; echo $?",
      "printf 'a\\n\\nb\\n' > e1; printf 'a\\nb\\n' > e2; diff -B e1 e2; echo $?",
      "printf 'x' > e1; printf 'x\\n' > e2; diff e1 e2; echo $?", "printf 'x' > e1; printf 'x\\n' > e2; diff -u --label=A --label=B e1 e2; echo $?",
      "printf '' > e1; printf 'x\\n' > e2; diff -u --label=A --label=B e1 e2; echo $?", 'diff /dev/null a.txt; echo $?', 'diff a.txt /dev/null; echo $?',
      "diff -iu --label=A --label=B a.txt b.txt; echo $?", "diff -qu a.txt b.txt; echo $?", 'cmp a.txt b.txt; echo $?', 'cmp -s a.txt b.txt; echo $?']
C += ['cat *.txt', 'cat app-?.log | wc -l', 'wc -l *.txt', 'wc *.log', 'head -2 *.txt', 'tail -1 a.txt b.txt', 'ls', 'ls src', 'ls -a', 'ls *.log', 'ls src/*.py', 'ls -d */', 'ls -1 | head -3', 'ls nope', 'echo *', 'echo *.zzz', 'echo src/*/*', 'echo */*.py', 'echo ./*.txt', 'echo "*.txt"', "echo '*'", 'echo \\*', 'echo a"*"b', 'echo *"."txt',
      'echo hi', 'echo', 'echo -n hi', 'echo -e "a\\tb"', 'echo -- x', 'echo "a  b"   c', "echo 'it'\"'\"'s'", 'echo a\\ b', 'echo "a\\"b"', 'echo "a\\nb"', 'echo "\\$x"', 'echo "$HOME"', 'echo $HOME', 'echo `echo x`', 'echo $(echo x)', 'echo {a,b}', 'echo {}', 'echo ~', 'echo a#b', 'echo a # b', '# only', 'echo "a\nb"', 'echo é 日本', 'echo "cost 5$"', 'echo a=b', 'x=5; echo $x', 'x=5', 'echo [a-c].txt', 'echo "" x', "echo ''", 'echo !', 'echo -', 'echo ---', 'echo -E x', "echo 'a\\\\b'", 'echo a\\\\b', 'echo "a\\\\b"', 'echo /c/Users', 'echo 100%', 'echo a,b;echo c', 'echo a;', ';echo', 'echo a;;echo b', 'echo a &', 'echo a & echo b', 'echo a |', 'echo a | cat | cat', 'echo a || echo b', 'echo a && echo b', 'grep zzz a.txt || echo none', 'grep zzz a.txt && echo some', 'grep foo a.txt > /dev/null && echo some', 'grep zzz a.txt; echo done', 'grep -q foo a.txt && echo yes || echo no', 'grep -q zzz a.txt && echo yes || echo no', 'true && echo t', 'false || echo f', 'echo a\necho b\n\necho c', 'echo a |\ncat', 'echo a &&\n echo b', '\n\necho z\n', '  echo lead', 'echo a\\\nb', 'cat nope 2>/dev/null', 'cat nope 2>&1', 'cat nope 2>/dev/null || echo miss', 'ls nope 2>/dev/null; echo after', 'cat a.txt nope 2>/dev/null | wc -l', 'cat a.txt 2>&1 | head -1', 'cat a.txt 2> /dev/null | head -1', 'cat < nope', 'tr a b < nope; echo $?', 'wc -l < nope; echo $?', 'python in.py < nope; echo $?', 'echo hi | cat < nope; echo $?', 'tr a b < nope 2>/dev/null; echo $?', 'cat <<E\nhi\nE', 'cat <<< hi', '(echo a)', '{ echo a; }', '! true', 'if true; then echo y; fi', 'for i in 1 2; do echo $i; done', 'nosuchcmd', 'nosuchcmd || echo x', 'exit 3', 'echo a; exit 4', 'set -e; false; echo no', 'cd src && ls', 'cd src; ls *.py', 'cd src', 'cd nope && ls', 'cd src && cd deep && ls', 'cd src && cat m.py | head -1 && echo ok', 'cd "sp ace" && ls', 'ls | cd src', 'cat src', 'head src', 'wc -l src a.txt', 'cat', 'wc', 'sort', 'cat -', 'cat a.txt - b.txt', 'echo x | cat a.txt - ', 'echo x | grep x -', 'cat -n a.txt | head -2', 'cat -A crlf.txt', 'printf "%s\\n" a b', 'printf "a\\nb" | wc -l', 'seq 1 5', 'seq 5 | tac', 'seq 20 | sort -r | head -3', 'seq 3 | paste -sd+', 'basename src/m.py', 'dirname src/m.py', 'basename src/m.py .py', 'diff a.txt b.txt | head -5', 'diff a.txt a.txt && echo same', 'cmp a.txt b.txt', 'md5sum a.txt', 'du -b a.txt', 'stat -c %s a.txt', 'yes | head -2', 'sleep 0; echo s', 'awk "BEGIN{print 1}"', "awk -F, '{print $2}' col.csv", "awk -F= -v n=2 '$2>n{print $2}' col.csv", "awk '{s+=$1} END{printf \"%d\\n\", s}' int.txt", "awk '/foo/{print NR\": \"$0}' a.txt", "awk '{print > \"/dev/stderr\"}' one.txt", "awk 'BEGIN{while((\"echo hi\"|getline l)>0) print l}'", "awk '{system(\"echo x\")}' one.txt",
      "cut -d, -f1,3 col.csv", "cut -d, -f2-3 col.csv", "cut -d',' -f3 col.csv", 'cut -d "," -f 1 col.csv', "cut -d, -f1-2,2 col.csv", "cut -d, -f3,1 col.csv", 'sort -t, -k2 col.csv', 'sort -k1,1n int.txt', 'sort -h int.txt', 'sort a.txt b.txt | uniq -c | sort -k1,1nr -k2 | head', 'sort -V a.txt', "sed -n '/foo/p' a.txt", "sed -n '1p;3p' a.txt", "sed '1,3d' a.txt", "sed -e 's/foo/A/' -e 's/bar/B/' a.txt", "sed 's|foo|/|g' a.txt", "sed 's/[/]/x/' a.txt", 'xargs echo < one.txt', 'cat one.txt | xargs', 'echo a.txt b.txt | xargs wc -l', 'echo a.txt b.txt | xargs -n1 cat | tail -2', "echo | xargs echo x", "echo \"it's\" | xargs echo", "ls *.log | xargs -I{} echo f {}", 'head -n -2 one.txt', 'head -5 -q a.txt', 'tail -f nope', 'tail -n 0 a.txt', 'head -0 a.txt', 'tail -n +0 a.txt', 'tail -3 < a.txt', 'cat a.txt | tail +2', 'wc -L a.txt', 'wc -m uni.txt', 'cat ./a.txt | head -1', 'cat src/../a.txt | head -1', 'cat "a.txt" | head -1', "head -1 'sp ace/f g.txt'", 'head -1 sp\\ ace/f\\ g.txt', 'cat C:/Windows/win.ini | head -2', 'cat /c/Windows/win.ini | head -2', 'cat /etc/hostname', 'ls /tmp | head -0', 'cat A.TXT | head -1', 'cat nul', 'grep ERROR app-*.log | wc -l', "grep -h ERROR app-*.log | grep -o 'service=[^ ]*' | sort | uniq -c | sort -rn", "grep -ho 'ms=[0-9]*' app-*.log | cut -d= -f2 | awk '$1>500' | wc -l", "cat app-*.log | awk '{split($4,a,\"=\"); if(a[2]>500) n++} END{print n}'", "grep -c ERROR app-*.log", "grep ERROR app-*.log | awk '{print $5}' | sort -u | wc -l", "sort -t= -k3 -rn app-1.log | head -3", 'pwd', 'test -f a.txt && echo y', '[ -f a.txt ] && echo y', 'which ls', 'type echo', 'export A=1; echo $A', 'A=1 echo x', 'command ls', 'true', 'false', 'rg foo src --sort path', 'rg -l foo src --sort path', "rg -n '/foo' src", 'cat a.txt | rg foo', "rg --files src | wc -l", 'head -1 a.txt; head -1 b.txt; wc -l a.txt; grep -c foo a.txt; ls src']

# Bash's language: variables, $(...), loops, if, [, printf, read, here text.
# Lists, patterns beside text beyond ASCII, and long file lists.
C += [f'ls {o} {w}'.strip() for o in ('', '-1', '-a', '-A', '-1a', '-d', '-r', '-l | wc -l') for w in ('', '.', 'src', 'src/', 'src/deep src', 'b.txt a.txt', 'b.txt a.txt a.txt', 'b.txt src', 'a.txt/', 'nope', 'A.TXT', '*.txt', '"sp ace"', 'void', '.env', 'src/.hid', '*', './b.txt ./a.txt')]
C += [f'{c} {g} {p} {f}' for c in ('grep -E', 'grep -rE') for g in ('', '-n', '-i', '-l', '-c', '-v', '-o', '-h') for p in ("'^[[:space:]]*foo'", "'f[o]+$'", "'\\(foo'", "'\\{ *x'", "'k [f]oo'", "'5$'", "'[a-z]+ foo'", "'(caf|foo)[0-9]*'", "'a.b'", "'x{2}y'", "'na.ve'") for f in ('uni.txt nb.txt', 'src')]
C += [f"grep -rn '{p}' ." for p in (r'f\{1\}oo', '{ x', r'\(foo\)', '[f]oo (', r'o\{2\}', '} foo')] + ["grep -rnE 'foo|bar' uni.txt src", "grep -nE -e 'fo+' -e '[k]b' uni.txt b.txt"]
C += ['wc *', 'wc -l * 2>/dev/null', 'wc -w src/*.py uni.txt', 'wc -c a.txt nope b.txt', 'find . -type f -exec wc -c {} +', "find src -name '*.py' | xargs wc", 'cd src && ls && ls ..', 'for d in src void; do ls $d; done', 'x=$(ls src); echo $x', 'ls | while read f; do echo "<$f>"; done', 'ls -a src | head -3', 'ls src > /dev/null; echo $?']
C += open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cases.txt'), encoding='utf-8', newline='\n').read().rstrip('\n').split('\n%%\n')
# Real commands from a file, one JSON string a line.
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
for _ in range(125):
    C.append(f"sort {R.choice(['', '-t= ', '-t: ', "-t ' ' ", '-t , '])}{' '.join(kk() for _ in range(R.randrange(1, 4)))} {R.choice(['', '-n ', '-r ', '-u ', '-nr '])}{R.choice(['a.txt', 'b.txt', 'app-1.log', 'col.csv', 'tab.tsv', 'int.txt', 'crlf.txt'])}")
C += [f'grep -rc {p} {f}' for p in ('foo', "'^foo'", 'zzz') for f in ('src', '.', 'void')] + ['grep -rch foo src', 'grep -rci FOO src']
C += [f'find {w} {x}' for w in ('.', 'src') for x in ('! -type f ! -type d', '-iname "*.PY"', '-iname "b*" -type f', '! -iname "*.TXT" ! -name ".*" -type f', '-type f ! -name "*.py" ! -name "*.txt"', '-not -type d -maxdepth 1')]
T = ['a.txt', 'b.txt', 'app-1.log', 'uni.txt', 'crlf.txt', 'tab.tsv', 'src/m.py']
for _ in range(500):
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
# Sorting and recursion of ls, and everything find can ask.
C += [f'ls -{o} {w}'.strip() for o in ('t', 'S', 'r', 'R', 'tr', 'Sr', 'lt', 'lS', 'ltr', 'lR', 'aR', 'AR', 'lhS', 'Rt', 'laR', 'd', 'tS') for w in ('', 'long', 'src', 'src/', './src', 'src long', 'a.txt src nope', 'nope', 'long/one long/k1 long/k2', 'void', 'src/deep src/m.py', 'nope nope2')]
C += ['find ' + x for x in ['. -name "*.py" -o -name "*.txt"', '. \\( -name "*.py" -o -name "*.txt" \\)', '. \\( -name "*.py" -o -name "*.txt" \\) -type f', '. -type f \\( -name "*.py" -o -name "*.txt" \\) -exec wc -l {} +', '. -type f ! -name "*.py" | sort | head -5', '. -path ./src -prune -o -type f -print', '. -name deep -prune -o -name "*.py" -print', '. -name deep -prune -o -name "*.py"', '. -name deep -prune', '. -not -path "*/deep/*"', '. -type f -not -path "./src/*" -print', '. -path "*/deep/*" -name "*.py"', '. -ipath "*/DEEP/*"', '. -size +1k', '. -size -2k', '. -size 0', '. -size 2c', '. -size +1M', '. -size -1M', '. -size 1', '. -size +100', '. -empty', '. -empty -type d', '. -type f -empty', '. -newer long/one', '. -newer nope', 'long -newer long/one', '. -mtime -1', '. -mtime +180', '. -mtime 250', '. -mmin -600 -type f', '. -mmin +600', 'long -mtime -200 -size +0', '. -maxdepth 1 -mindepth 1 -type d', '. -maxdepth 1 -name "*.txt" -print', '-name "*.py"', 'src long -name "*.py" -o -name one', 'nope', 'nope src', 'a.txt', 'a.txt -name "a*"', 'src/ -type d', '. -type f -a -name "*.py"', '. -type f -and -name "*.py"', '. -name "*.py" -or -name b.txt', '. -name "*.py" -print -o -name b.txt', '. -name "*.py" -print -print', '! -name "*.py"', '. ! -type d ! -name "*.txt"', '. -maxdepth 2', '. -name "*.py" -maxdepth 1', '. \\( -type f', '. -type f )', '. -o -name x', '. -name x -o', '. -name', '. \\( \\)', '. -print0 | tr "\\0" "x"', '/tmp/nope-bloodsh', 'src -type f | xargs grep -l foo', 'src | xargs grep -l foo', 'src | xargs grep foo', 'src | xargs wc -l', 'src | xargs cat', 'src | xargs head -1', 'src -name deep | xargs ls', 'src -exec grep -n foo {} +', 'src -exec wc -c {} +']]
# What is not there, and folders where a file should be.
for t in ('cat', 'wc', 'wc -l', 'wc -c', 'wc -lw', 'head -2', 'tail -1', 'grep foo', 'grep -n foo', 'grep -l foo', 'grep -c foo', 'grep -q foo', 'grep -h foo', 'grep -E "fo+|bar"', 'sort', 'cut -c1', 'nl', 'tac', 'md5sum', 'sed -n 1p', "sed 's/a/b/'", 'awk 1', 'ls', 'ls -l', 'stat -c %s', 'du -sh', 'realpath', 'dirname', 'basename'):
    C += [f'{t} {w}' for w in ('nope', 'src', 'a.txt nope', 'nope a.txt', 'nope src b.txt', 'src a.txt', 'nope/x', 'a.txt/x', '"no pe"', 'nope a.txt nope2 b.txt')]
    C += [f'{t} nope{x}' for x in (' 2>/dev/null', ' 2>&1', ' 2>&1 | cat -', ' | wc -l', ' 2>&1 | wc -l', ' 2>/dev/null | wc -l', ' >/dev/null', ' >/dev/null 2>&1', ' 2>&1 >/dev/null', ' || echo no', ' && echo yes', '; echo $?')]
    C += [f'x=$({t} nope); echo "[$x]"', f'x=$({t} nope 2>&1); echo "[$x]"', f'x=$({t} nope 2>/dev/null); echo "[$x]"', f'for f in a.txt nope b.txt; do {t} $f; done', f'for f in a.txt nope; do {t} $f; done 2>/dev/null | head -3', f'{{ {t} nope; echo x; }} 2>/dev/null', f'({t} nope; echo x) | cat -', f'{t} nope a.txt | head -2', f'{t} nope a.txt 2>&1 | head -2', f'if {t} nope; then echo y; else echo n; fi', f'! {t} nope']
C += [f'{t} {w}' for t in ('nl', 'nl -ba', 'tac', 'paste -sd,', 'paste -s -d+', "paste -sd' '", 'paste -s', 'md5sum', 'sha1sum', 'sha256sum', 'du -sh', 'du -s', 'du -h', 'du', 'du -d1', 'du -h --max-depth=1', 'realpath', 'readlink -f', 'readlink', 'dirname', "stat -c '%s %n'", "stat -c '%F|%a|%A|%Y|%y|%h'", "stat -c '%s %b %B'", "stat --format='%n'") for w in ('a.txt', 'b.txt', 'crlf.txt', 'cr2.txt', 'empty.txt', 'uni.txt', 'bad.txt', 'bin.dat', 'blank.txt', 'one.txt', 'src', 'src/', './src/deep', '.', 'src/../src', 'long', 'long/link1', 'long/ro.txt', 'long/a.sh', 'long/x.exe', 'long/x', 'long/late', '*.txt', 'src/*', 'long/one src long', '"long/a b.txt"', 'src/../a.txt', 'A.TXT', 'src src/deep', './', 'a.txt b.txt')]
C += [f"cat {f} | {t}" for f in ('a.txt', 'crlf.txt', 'uni.txt', 'empty.txt', 'blank.txt', 'one.txt') for t in ('tr a-z A-Z', "tr '[:lower:]' '[:upper:]'", "tr '[:upper:]' '[:lower:]'", 'tr -d "\\r"', "tr -d '\\r\\n'", "tr '\\n' ' '", "tr '\\n' ','", "tr -s ' '", "tr -s '\\n'", "tr -d '[:space:]'", "tr -cd '0-9'", "tr -cd '0-9\\n'", 'tr abc x', 'tr a-c xyz', "tr -d 'a-c0'", "tr ' ' '\\n'", 'tr a-z', "tr '[:digit:]' x", "tr -c a-z x", "tr -s a-z A-Z", "tr '[a-z]' '[A-Z]'", "tr z-a x", 'nl', 'nl -ba', 'tac', 'paste -sd+', 'paste -sd+ -', 'md5sum', 'sha256sum', 'xxd | head -3', 'column -t', 'nl -b a')]
C += ['seq ' + x for x in ('5', '2 5', '1 2 9', '5 1', '5 -2 -3', '0', '-3', '1.5', '08', '1 0 3', '-w 8 11', '-s, 3', '3 | paste -sd+', '')] + ['sleep 0; echo x', 'sleep 0.1 && echo y', 'sleep', 'sleep x', 'echo a; sleep 0.05; echo b', 'cat a.txt | xxd', 'xxd a.txt | head -2', 'od -c a.txt | head -2']
C += ["date '+%F'", 'date +%Y-%m-%d', "date '+%d %b %y %a %A %B'", 'date -u +%F', "date '+%q'", "date +%Y%m%d_x", 'date +%H%%'] + [f'{t} {w}' for t in ('which', 'command -v') for w in ('python', 'git', 'ls', 'nope', 'bash', 'python nope', 'cd', 'python git ls', 'python.exe', 'if', 'npm', 'node', 'cargo', './a.txt', 'echo', 'where', 'powershell', 'cmd', '[')] + ['command -v nope || echo none', 'command -v git >/dev/null && echo has', 'command -v git >/dev/null 2>&1 && echo has', 'command ls', 'type git', 'which']
C += ['dirname a/b/c', 'dirname a/b/', 'dirname /a', 'dirname /', 'dirname a//b', 'dirname x y/z', 'd=$(dirname src/deep/w.txt); ls $d', 'for f in src/*.py; do echo $(basename $f .py) $(dirname $f); done', 'cat /tmp/nope-bloodsh', 'ls /tmp/nope-bloodsh', 'ls -d /tmp', '[ -d /tmp ] && echo y', '[ -f /tmp/nope-bloodsh ] || echo n', 'cd /tmp && pwd']
C += [f'grep {o} --exclude-dir={x} {p} {w}' for o in ('-rn', '-rl', '-rc', '-rnE') for x in ('deep', 'src', 'de*', 'nope') for p in ('foo', "'[a-z]*o'") for w in ('src', 'src/deep', 'src/', '.', 'src/deep long')]
C += [f'{f} | grep -i{o} {p}' for f in ('grep -rn foo src', 'cat a.txt', 'ls') for o in ('', 'n', 'c', 'v') for p in ('FOO', 'nope', "'[A-C]'")]
C += ['pwd', 'cd src && pwd', 'cd src; pwd; cd ..; pwd', 'pwd | wc -c', 'echo $(pwd)', 'cd /tmp && pwd', 'cd / && pwd']
# awk one-liners that need no awk, and their neighbours that do.
A = ['{print $1}', '{print $2}', '{print $NF}', '{print $0}', '{print}', '{ print $1, $2 }', '{print $1,$NF}', '{print $2 " " $1}', '{print $1 ":" $2}', '{print $1$2}', '{print NR, $0}', '{print NR": "$1}', '{print NF}', '{print $1 $2, NF}', 'NR==2', 'NR>1', 'NR<=3', 'NR!=1', 'NR>=2{print $1}', 'NR==1 {print $2}', 'NR>1 {print $1}', '/foo/', '/foo/{print $2}', '/foo/ {print NR}', '/foo bar/', '/fo+/', '/a.b/', '$1=="foo"', '$2=="bar"{print $1}', '$1!="foo"', '$NF=="foo"', '$1 == "foo" {print $2}', '$1==""', '$9==""', '$2!=""', '{s+=$1} END {print s}', '{s+=$2} END{print s}', '{s+=$NF}END{print s}', '{n++} END {print n}', '{c++} END{print c+0}', '/foo/{c++} END{print c}', '/foo/{c++} END{print c+0}', '/nope/{c++} END{print c}', '/nope/{c++} END{print c+0}', 'END{print NR}', 'END {print NR, "lines"}', '{s+=$1} END {print "sum", s}', '{s+=$1} END {print s/NR}', '{s+=$1} END {print s, NR}', '{s+=$1;n++} END {print s}', '{print $1+0}', '{print $1-1}', '{print $1 -1}', '{print ($1)}', '{print $1;}', '{print $1; print $2}', '{print $01}', '{print $1.5}', '{print $1 2}', '{print "a" "b"}', '{print "a","b"}', '{print x}', '{print $1,}', '{print ,$1}', '{print $1 > 2}', '{print length}', '{print $1 length}', '{x+=$1} END {print x "" y}', '{NF++} END {print NF}', '{print $-1}', '{print $ 1}', '{print $(1)}', '{print$1}', '{print"a"}', 'print $1', '{print $1} {print $2}', '{print $1}END{print "x"}', '1', '0', 'NR', 'NR==1,NR==2', 'NR==1||NR==3', 'NR%2', '!/foo/', '$1>5', '$1==5', '', '{}', '{print $1', '{print $100}', '{s+=$1} END {printf "%d", s}', '{exit}', '{print "é", $1}', '{print $1 "\\t" $2}', '{print FILENAME}', '{next++} END {print next}', 'BEGIN{print 1}', '{print NR NF}', '{print NRx}', '{s += $1} END {print s}', '{s+= $1 } END { print s }']
C += [f"awk '{a}' {f}" for a in A for f in ('a.txt', 'int.txt', 'uni.txt', 'blank.txt')] + [f"cat {f} | awk '{a}'" for a in A[:46] for f in ('crlf.txt', 'one.txt', 'bad.txt', 'empty.txt', 'col.csv')]
C += [f"awk {s} '{a}' {f}" for s in ('-F,', "-F ','", "-F'\\\\t'", "-F' '", "-F:", "-F'|'", '-F=', "-F'='", '-Ft', '-F.', "-F', '", "-F ''", "-F'[,]'", '-v x=1') for a in ('{print $1}', '{print $2}', '{print $NF, NF}', '{s+=$3} END {print s}', '$1=="foo"{print $2}') for f in ('col.csv', 'a.txt', 'blank.txt')]
C += ["awk '{print $1}' nope", "awk '{print $1}' nope a.txt", "awk '{print $1}' src", "awk '{print $1}' a.txt b.txt", "awk 'END{print NR}' a.txt b.txt int.txt", "awk '{print FNR}' a.txt b.txt", "echo a b | awk '{print $2}'", "echo 'a  b' | awk '{print $2}'", "printf 'a\\tb c\\n' | awk '{print $2}'", "printf 'x y' | awk '{print $2}'", "awk '{print $1}' x=1 a.txt", "awk '{print $1}' < a.txt", "ls -l long | awk '{print $5, $9}'", "wc -l a.txt b.txt | awk '{print $1}'", "echo 1 -5 | awk '{s+=$2} END {print s}'", "echo 007 | awk '{s+=$1} END {print s}'", "echo 1.5 | awk '{s+=$1} END {print s}'", "echo 5ms | awk '{s+=$1} END {print s}'", "echo -0 | awk '{s+=$1} END {print s}'", "echo +5 | awk '{s+=$1} END {print s}'", "x=$(echo a b | awk '{print $2}'); echo $x", "ls *.nope", "ls -la *.nope", "ls *.nope 2>/dev/null", "ls *.nope a.txt", "ls src/*.nope 2>/dev/null | wc -l", "ls '?'"]
random.Random(1).shuffle(C)
C = list(dict.fromkeys(C))

def norm(c, s):
    # Ours says nothing about binary files when others match.
    if 'grep' in c: s = re.sub(r'grep: .*: binary file matches\n', '', s)
    # Order between unsorted rg results, files of a recursive count (ours go by name), background jobs, and time stamps, are not ours to match.
    return '\n'.join(sorted(s.split('\n'))) if c.startswith(('rg', 'grep -r')) or '| rg' in c or 'grep -r' in c or c == 'echo a & echo b' else s
def server(mode): os.environ['BLOODSH_QUICK'] = mode; return Mcp([EXE])
STATS = os.path.join(top, 'stats.txt')
slow, fast, only = Later([EXE], env={'BLOODSH_QUICK': 'off'}), Mcp([EXE], env={'BLOODSH_STATS': STATS, 'BLOODSH_QUICK': '0'}), server('only')
PART = os.environ.get('PART')
# Dates are other ones tomorrow, which file is newer is chance here, and what the environment holds is not for a file.
def fleeting(c, a): return bool(re.search(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) +\d+ +(\d\d:\d\d|\d{4})\b|\b20\d\d-\d\d-\d\d\b', a) or re.search(r'\bdate\b|%Y|\bls -\w*t|\b(env|printenv|set|export)\b *($|[|;&)])', c))
base = Baselines('quick_same' + (f'-{PART}' if PART else ''), [], d, fleeting, fixture=fixture_of_dir(d))
bad = []
# Bash can need many seconds for one command on a small, busy machine: cut off, it proves nothing.
def check(c):
    run = lambda m: lambda: m.call('run', t=90, cmd=c, cwd=d, timeout_ms=60000)
    def differ(a, b):
        if 'full output' in a: a, b = (re.sub(r'\d+-\d+\.txt', 'LOG', x) for x in (a, b))
        if norm(c, a) == norm(c, b): return
        k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return c, a[max(0, k - 60):k + 200], b[max(0, k - 60):k + 200]
    r = base.check(c, run(slow), run(fast), differ)
    if r: bad.append(r)
# Everyday commands that must not need Bash, or they are slow again.
FAST = ['ls', 'ls -la long', 'ls -lh long', 'cat a.txt | wc -l', "find src -type f -name '*.py' | wc -l", "find . -name '*.py' -exec wc -l {} +", 'grep -rn foo src', 'grep -n foo a.txt | head -3', "awk '$3==\"ERROR\"{c++} END{print c+0}' app-*.log", "cat app-*.log | sed -n 's/.*ms=\\([0-9]*\\).*/\\1/p' | sort -nr | head -3", "sort -t= -k3 -rn app-1.log | uniq -c | head -3",
        "sed -n '2,5p' a.txt; head -3 b.txt; tail -2 b.txt", "grep -ho 'ms=[0-9]*' app-*.log | cut -d= -f2 | sort -n | tail -1", 'for f in *.txt; do n=$(wc -l < "$f"); if [ "$n" -gt 5 ]; then echo "$f $n"; fi; done', "find src -name '*.py' -print0 | xargs -0 wc -l", 'm=0; while IFS= read -r f; do n=$(wc -l < "$f"); [ "$n" -gt "$m" ] && m=$n; done <<E\n$(find src -type f -name "*.py" -print)\nE\necho $m', 'cd src && ls',
        'pwd; ls -la', "find . -type f -iname '*.PY' ! -name '*.py'", 'grep -rn foo src | grep -i FOO']
for c in FAST:
    if only.call('run', cmd=c, cwd=d) == 'needs bash\n[exit 199]': bad.append((c, 'should not need Bash', ''))
    if base.check(c, lambda: slow.call('run', cmd=c, cwd=d), lambda: fast.call('run', cmd=c, cwd=d), lambda a, b: a != b): bad.append((c, 'differs', ''))
t = time.time()
if PART: C = [c for i, c in enumerate(C) if i % 3 == int(PART)]
if len(sys.argv) > 1: C = [c for c in C if re.search(sys.argv[1], c)]
with ThreadPoolExecutor(min(6, os.cpu_count())) as ex: list(ex.map(check, (c for c in C if ('$1 > 2}' not in c and '> e1' not in c))))
# These write a file `2` into the folder that all of them look at: after the others, one by one.
for c in C:
    if '$1 > 2}' in c or '> e1' in c: check(c)
for c, a, b in sorted(bad)[:40]: print('DIFFERENT', json.dumps(c, ensure_ascii=False), '\n   bash ', json.dumps(a, ensure_ascii=False), '\n   quick', json.dumps(b, ensure_ascii=False))
fast.close(); only.close()
direct = sum(int(r[4]) for r in stats_rows(STATS, least=len(C)))
print(f'{len(C) - len(bad)}/{len(C)} the same, {direct} without Bash, {time.time() - t:.0f} s {base.done()}')
if len(sys.argv) < 2 and direct < len(C) // 2: print('too few skipped Bash: is this an old build?'); bad.append(1)
sys.exit(bool(bad))
