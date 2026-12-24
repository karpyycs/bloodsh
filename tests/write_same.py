"""Commands that change files must leave the same files and say the same with and without Bash."""
import json, os, re, shutil, stat, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Mcp, stats_rows

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bloodsh.exe'))
sys.stdout.reconfigure(encoding='utf-8')
top = tempfile.mkdtemp(prefix='bloodsh-write-')
FILES = {'a.txt': 'one\ntwo\nthree\n', 'b.txt': 'foo bar\nfoo\n', 'crlf.txt': 'a\r\nb\r\n', 'no-end.txt': 'x\ny', 'ro.txt': 'keep\n', 'sp ace.txt': 's\n', 'src/m.py': 'import os\nprint("m")\n', 'src/deep/z.py': 'z = 1\n', 'src/n.txt': 'n\n', 'out/old.txt': 'old\n', 'x.exe': 'exe\n', 'uni.txt': 'é ü 日本\n',
         'say.py': 'import sys\nprint("args", sys.argv[1:])\nprint("err", file=sys.stderr, flush=True)\n', 'in.py': 'import sys\nd = sys.stdin.read()\nprint(len(d), repr(d[:60]))\n', 'code.py': 'import sys\nprint("c")\nsys.exit(int(sys.argv[1]))\n', 'count.py': 'open("runs.txt", "a").write("x")\nfor i in range(30): print("line", i)\n', 'env.py': 'import os\nprint(os.environ.get("FOO"), os.environ.get("BAR"))\n'}
def make(d):
    for p, s in FILES.items():
        p = os.path.join(d, p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w', encoding='utf-8', newline='').write(s)
    os.makedirs(os.path.join(d, 'empty')); os.chmod(os.path.join(d, 'ro.txt'), stat.S_IREAD)
def look(d):
    r = {}
    for a, ds, fs in os.walk(d):
        for x in ds: r[os.path.relpath(os.path.join(a, x), d) + '/'] = ''
        for x in fs:
            p = os.path.join(a, x); r[os.path.relpath(p, d)] = [tidy(open(p, 'rb').read().decode('latin1'), os.path.dirname(d)), bool(os.stat(p).st_mode & stat.S_IWRITE)]
    return r

T = ['new.txt', 'a.txt', 'out/new.txt', 'nodir/new.txt', 'src', 'ro.txt', '"sp ace.txt"', '"n w.txt"', 'x', './new', 'A.TXT', "'q*.txt'", 'src/../new.txt', '../w/new.txt', '/dev/null']
C = [f'{c} {r} {t}' for t in T for r in ('>', '>>') for c in ('echo hi', 'cat a.txt b.txt', 'python say.py 1', 'grep foo b.txt', 'echo -n', 'printf "a\\nb"')]
C += [f'{c}; cat new.txt' for c in ('echo a > new.txt; echo b >> new.txt', 'cat a.txt > new.txt && echo ok', 'grep nope a.txt > new.txt; echo $?', 'cat nope > new.txt', 'cat nope > new.txt 2>&1', 'cat nope a.txt > new.txt 2>&1', 'cat nope > new.txt 2>/dev/null', 'python say.py > new.txt 2>&1', 'python say.py > new.txt', 'python say.py > new.txt 2>/dev/null', 'python nope.py > new.txt 2>&1 || echo bad', 'sort b.txt a.txt > new.txt', 'cat a.txt | sort | head -2 > new.txt', 'python say.py | cat > new.txt', 'echo a > new.txt > b.txt', 'echo a 2> new.txt', 'echo a &> new.txt', '{ echo a; echo b; } > new.txt', '(echo a; echo b) > new.txt', 'for i in 1 2 3; do echo $i; done > new.txt', 'for i in 1 2 3; do echo $i >> new.txt; done', 'x=new; echo "$x" > $x.txt', 'echo a > $(echo new).txt', '> new.txt', ': > new.txt', 'true > new.txt', "sed 's/o/0/' a.txt > new.txt", 'awk "{print NR}" a.txt > new.txt', 'ls > new.txt', 'find . -name "*.txt" > new.txt', 'cat new.txt > new.txt', 'cat a.txt >> new.txt; cat a.txt >> new.txt', 'wc -l a.txt > new.txt; rm a.txt', 'cat < a.txt > new.txt', 'python in.py < a.txt > new.txt', 'head -c 3 a.txt > new.txt')]
H = "<<'EOF'\nline $x `a`\n\n  two\nEOF"
C += [f'cat > new.txt {H}\ncat new.txt', f'cat {H} > new.txt\ncat new.txt', f'cat >> a.txt {H}\ncat a.txt', f'cat > out/n.py {H}\npython in.py < out/n.py', f'mkdir -p p/q && cat > p/q/n.txt {H}\nls -R p', 'x=5; cat > new.txt <<EOF\nv $x\nEOF\ncat new.txt', f'python in.py {H}', f'python - {H.replace("line $x `a`", "print(1)").replace("  two", "print(2)")}', f'cat > new.txt {H}\nnosuch a; cat new.txt', f'cat > new.txt {H}\ntee t.txt < new.txt\necho end', f'cat > one.txt {H}\ncat > two.txt {H}\nperl -pe 1 one.txt two.txt', f'tee new.txt {H}\necho x', f'python in.py {H}\ntee t.txt {H}\necho x', f'cat > new.txt {H} && python in.py < new.txt && perl -e "print 5"', f'python in.py {H} | cat -A | tee t.txt', f'echo a > n; cat {H} | tee t.txt; echo b']
C += ['mkdir ' + x for x in ('d1', 'd1 d2', '-p d1/d2/d3', '-p d1/{a,b,c}', 'empty', '-p empty', 'nodir/x', 'a.txt', '-p a.txt', '-p a.txt/x', 'd1/', '-p d1/ d1/x', '-p src/deep', '-m 755 d1', '-v d1', '"d 1"', '-p "d 1/x y"', '', '-p ./d1/../d2', '-p d1 && cd d1 && pwd | wc -l', '-p d1 && echo hi > d1/f && cat d1/f', 'd1 && rmdir d1 && ls', 'd1; mkdir d1; echo $?')]
C += ['touch ' + x for x in ('new', 'new a.txt', 'nodir/new', 'src', 'src/new', 'ro.txt', 'x', '-c new', 'new && rm new && ls', '"n w"', 'd/ ', 'a.txt && cat a.txt', '{a,b,c}.new', '')]
C += ['rm ' + x for x in ('a.txt', 'nope', '-f nope', '-f nope a.txt', 'a.txt nope b.txt', 'src', '-r src', '-rf src out nope', '-rf src/', '-rf ./src', '-rf .', '-rf ..', '-rf src/..', '-rf ../w/src', '-f ro.txt', 'ro.txt', '-rf empty', '-d empty', 'empty', '-r nope', '*.txt', '-f *.nope', '-rf src/*', '-f src/*', '-v a.txt', '-i a.txt', '-f', '', 'x', 'x.exe', '"sp ace.txt"', '-rf src && ls', '-fr src out', '-rf a.txt/', 'a.txt/', '-f uni.txt', '-R src', '--force a.txt', '-- a.txt', 'a.txt && cat a.txt || echo gone', '-rf "$NOPE/src"', '-rf $PWD/src', 'a.txt a.txt', '-f a.txt a.txt')]
C += [f'{t} {x}' for t in ('cp', 'mv', 'cp -f', 'mv -f', 'cp -r', 'mv -v', 'cp -p', 'mv -n') for x in ('a.txt new.txt', 'a.txt b.txt', 'a.txt src', 'a.txt src/', 'a.txt b.txt src', 'a.txt b.txt nodir', 'a.txt nodir/', 'a.txt nodir/x', 'nope x2', 'a.txt', 'a.txt a.txt', 'a.txt A.TXT', 'a.txt ./a.txt', 'src d2', 'src out', 'src/m.py src/n.txt out', 'a.txt ro.txt', 'ro.txt new.txt', 'x.exe y.exe', 'x y', 'a.txt x', 'src/deep src2', 'src/ src2', 'src/deep out/', 'a.txt "n w.txt"', '*.txt out', 'src a.txt', 'a.txt src/m.py', 'empty e2', 'src/n.txt .', 'src/n.txt ./', 'src/deep .', 'a.txt b.txt a.txt out', 'uni.txt u2.txt', 'a.txt src/../new.txt')]
C += [f"sed -i {x}; cat a.txt b.txt" for x in ("'s/o/0/' a.txt", "'s/o/0/g' a.txt b.txt", "'/two/d' a.txt", "'2d' a.txt", "'s/a/b/' crlf.txt", "'s/y/z/' no-end.txt", "'s/a/b/' nope", "'s/k/K/' ro.txt", "-e 's/o/0/' a.txt", "-e 's/o/0/' -e 's/t/T/' a.txt", "'1i top' a.txt", "'$a end' a.txt", "-E 's/(o)(n)/\\2\\1/' a.txt", "-i.bak 's/o/0/' a.txt", "'s/o/0/' a.txt nope", "'s/o/0/' src", "-n '1p' a.txt", "'s|foo|a/b|g' b.txt", "'s/o/0/' *.txt", "'' a.txt", "'s/é/e/' uni.txt", "'s/o/0/' a.txt a.txt", "'s/(/x/' a.txt", "'s/\\(o\\)/[\\1]/' a.txt", "'s/o/0/w w.txt' a.txt", "'1,2s/o/0/' a.txt")]
P = ['python say.py 1 2', 'python code.py 3', 'python count.py', 'python nope.py', 'python --version', 'python say.py é', 'git --version', 'python']
C += [f'{p}{x}' for p in P[:-1] for x in (' | head -1', ' | tail -1', ' | wc -l', ' 2>&1 | tail -2', ' 2>&1 | head -2', ' 2>/dev/null | sort', ' | grep e', ' | grep -c e', ' | grep -q e && echo y', ' | tee t.txt', ' | tee t.txt | wc -l', ' && echo ok', ' || echo no', '; echo $?', ' | cat; echo $?', ' > n.txt; cat n.txt', ' > n.txt 2>&1; cat n.txt', ' | python in.py', ' | python in.py | cat', ' | cat -A', ' | tr a-z A-Z', " | sed 's/e/E/'", " | awk '{print $1}'", ' | perl -pe 1', ' 2>&1 | perl -pe 1; echo z', ' && perl -e "print 1" && echo b', ' | while read l; do echo "[$l]"; done', ' >> a.txt && cat a.txt', '; rm a.txt; ls', ' | sort | uniq -c', ' | xargs echo')]
C += ['FOO=1 python env.py | cat', 'FOO="a b" BAR=2 python env.py > n; cat n', 'export FOO=1; python env.py; echo x', 'FOO=1; python env.py; echo $FOO', 'cd src && python m.py && cd .. && ls', 'cd src && echo a > n2.txt; cat n2.txt; perl -e "print 3"; pwd | wc -l', 'cd nope && touch new; touch new2', 'x=$(cat a.txt); echo "$x" > n; perl -e "print 1"; echo "$x"', "x=\"it's\"; echo $x > n; perl -e 1; echo \"$x\"", 'x=$(python say.py 1); echo "$x" > n; cat n', 'echo a > n && python code.py 2 && echo no || echo yes', 'echo a > n; python code.py 2; echo $?; perl -e 1; echo $?', 'echo a > n; false; perl -e "exit 3"; echo $?', 'echo a > n; false || perl -e "print 7"; true && echo z', 'python count.py; nosuch; cat runs.txt', 'python count.py | tail -1 | nosuch; cat runs.txt', 'python count.py | tail -1 | tee t; cat runs.txt', 'python count.py > o.txt; tee t < o.txt | wc -l; cat runs.txt', 'if [ -f a.txt ]; then rm a.txt; fi; ls', 'for f in *.txt; do cp "$f" out; done; ls out', '[ -d build ] || mkdir build; ls', '[ -f a.txt ] && rm a.txt; ls | wc -l', 'mkdir -p b1 && cp a.txt b1/ && mv b1/a.txt b1/c.txt && ls b1 && rm -rf b1 && ls', 'touch t1 && rm t1; echo $?', 'rm nope; echo $?; echo x > y; cat y', 'echo x > y; rm nope; echo $?', 'echo x > y; ls nope; cat y', 'echo x > y; ls nope | wc -l; cat y', 'echo x > y; cat nope 2>/dev/null; cat y', 'echo $(cat a.txt) > y; cat y', 'echo "a > b"; echo c', 'echo a \\> b', 'python -c "print(1 > 0)" | cat', 'python -c "import sys; sys.stdout.write(\'x\')" | cat; echo y', 'python -c "import sys; sys.stdout.buffer.write(bytes(range(256)))" | wc -c', 'python -c "import sys; sys.stdout.buffer.write(bytes(range(256)))" > n; wc -c n', 'python -c "print(\'a\\r\')" | cat -A', 'yes | head -2', 'python -c "\nwhile True: print(1)" | head -2', 'python in.py < nope; echo x', 'python in.py < a.txt | cat', 'cat a.txt | python in.py', 'cat a.txt | python code.py 0', 'cat a.txt b.txt | sort | python in.py', 'echo hi | python in.py; echo $?', '! python code.py 0; echo $?', 'python code.py 1 | cat; echo $?', 'set -e; echo a > n; false; echo no', 'set -o pipefail; python code.py 2 | cat; echo $?', 'python say.py & wait; echo x', 'echo a > n # note', 'echo a > n\n# note\ncat n', 'echo a >n;cat n', 'echo a>n;cat n', 'echo 1>n;cat n', 'echo a 1>n;cat n', 'echo 2 > n;cat n', 'echo a2>n;cat n', 'echo a >| n', 'echo a > n b c;cat n', '> n echo a;cat n', 'cat a.txt > n; diff a.txt n && echo same', 'echo a > n; chmod +x n; ls -l n | wc -l', 'mkdir -p logs && python say.py 5 > logs/o.txt 2>&1; tail -3 logs/o.txt', 'python say.py 1; python say.py 2', 'python say.py 1 && python code.py 4', 'git init -q g && cd g && echo a > f && git add f && git status --short', 'git init -q g; cd g; touch f; git add -A; git -c user.name=t -c user.email=t@t commit -qm "a b"; git log --format=%s | cat', 'X=$(date +%Y); mkdir -p "d$X"; ls -d d2*', 'cp a.txt /tmp/bloodsh-w1.txt && cat /tmp/bloodsh-w1.txt && rm /tmp/bloodsh-w1.txt', 'echo done > "$PWD/n"; cat n', 'echo a > ~/nope/x', 'mv a.txt b2.txt; [ -f a.txt ]; echo $?', 'python code.py 1 || { echo failed; echo two; }', 'python code.py 0 && (cd src; ls)', 'python say.py 1 2>&1 | grep -v err | wc -l']
if len(sys.argv) > 1: C = [c for c in C if re.search(sys.argv[1], c)]
bad = []
os.environ['BLOODSH_QUICK'] = 'off'; off = Mcp([EXE])
STATS = os.path.join(top, 'stats.txt')
os.environ['BLOODSH_QUICK'] = ''; on = Mcp([EXE], env={'BLOODSH_STATS': STATS, 'BLOODSH_QUICK': ''})
def tidy(s, d):
    for p in (d.replace('\\', '\\\\'), d, d.replace('\\', '/')): s = s.replace(p, 'HERE')
    s = re.sub(r'(?m)^(/[^ ]*bash(\.exe)?|bash|.*\.txt\.sh): (line \d+: )?|/tmp/bloodsh-write-\w+/\w+/\d+|/c/[^ ]*bloodsh-write-\w+/\w+/\d+', '', s)
    return s
def one(x):
    i, c = x; got = []
    # The two take turns, for the commands that use the same file elsewhere.
    for side, m in (('p', off), ('q', on)):
        d = os.path.join(top, side, str(i), 'w'); make(d)
        out = m.call('run', cmd=c, cwd=d, timeout_ms=20000, t=60)
        got.append((tidy(out, os.path.dirname(d)), look(d) if '.git' not in c and 'git init' not in c else 0))
    if got[0] != got[1]: bad.append((c, *got))
    for side in 'pq': shutil.rmtree(os.path.join(top, side, str(i)), onerror=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))
with ThreadPoolExecutor(8) as ex: list(ex.map(one, enumerate(C)))
off.close(); on.close()
rows = stats_rows(STATS)
for c, a, b in bad:
    print('DIFFERENT', json.dumps(c, ensure_ascii=False))
    if a[0] != b[0]: print('   bash ', json.dumps(a[0], ensure_ascii=False)[:250], '\n   ours ', json.dumps(b[0], ensure_ascii=False)[:250])
    if a[1] != b[1]: print('   files', {k: (a[1].get(k), b[1].get(k)) for k in a[1].keys() | b[1].keys() if a[1].get(k) != b[1].get(k)})
print(f'{len(C) - len(bad)}/{len(C)} commands that write the same, {sum(int(r[4]) for r in rows)} without Bash')
sys.exit(bool(bad))
