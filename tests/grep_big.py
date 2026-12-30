"""`grep -r` with real patterns in a folder too big for our own search, against the real grep."""
import os, re, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from mcp_client import Baselines, Later, Mcp, fixture_of_dir, temp_dir

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bloodsh.exe'))
sys.stdout.reconfigure(encoding='utf-8')
d = temp_dir('bloodsh-grep-')
def put(p, b):
    p = os.path.join(d, p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)
for i in range(170): put(f'big/{i % 7}/f{i}.txt', b'def foo_%d(a, b):\n  x[%d] = "a.b" # note\nCafe %d\n\tif (x) { return 3.14; }\n' % (i, i, i))
put('big/crlf.txt', b'def foo(a):\r\n  bar = 1 \r\nend\r\n\r\nclass Foo:\r\n'); put('big/cr.txt', b'50%\rdone 3\ndef x\r\r\n')
put('big/uni.txt', 'déf foo\ndef café(x)\néfoo baré\nx\u3000y = 1\nclass 日本:\nÉTAT 12\n—foo—\n'.encode()); put('big/lat.txt', b'def caf\xe9(x)\nfoo\xe9 bar\n')
P = r'''def [a-z]+\(|def [a-z_0-9]+\(|^\s*def \w+|\bfoo\b|\bfoo|foo\b|\b(def~class) |^(def~class) [A-Za-z]+|[0-9]+\.[0-9]+|\w+\(|x\[[0-9]{2}\]|x\[[0-9]{2,3}\]|[^a-z ]foo|foo[^_]|[^"]+|f.o|f.\+|a.b|.foo|foo$|:$|^$|^.$|^...$|bar.$|end.?$|1 $|\)$|[)]:$|[[:digit:]]+|[[:alpha:]]+ foo|[[:upper:]]+ 1|[[:space:]]bar|\s$|\sbar|caf.\(|caf\w\(|caf[^x]\(|[]x]\[|[a\]|[\.]b|[.]b|x+?|x**|(foo|foo)|a{|a{1|{ r|\{ r|}|\}$|()|(~a)|a~~b|^*foo|*foo|+|x{0}|x{2,1}|\d+|\<foo|foo\>|\/|\.|\-|"a\.b"|[a-Z]|[z-a]|[+--]|[a-c-e]|[-a]b|[a-]b|(def~class) (foo~Foo)|(d~c)(e~l)+|(ab)*foo|^(  )?bar|^\(|\(a\~b\)|foo_1\?2|foo_1\{1\}2|\(foo\)_12|(foo)\1|[xyz]|# note$|^[^d]|[^[:space:]]foo|[^)]$|50%.done|50%.*done|%[^d]done|=.*[0-9]$|\S+foo|foo\W|a^b|a$b|x\b\s|.\b.|\bcaf|-> x|K|[k]|~foo|foo~|(foo~)|fo{2}|o{2}_|(o){2}_|[0-9]+$|^.*foo$|1.+$|foo.*$|bar *$|[ =]+1|(1~2)(3~4)[^5]|\bx\b.|def +[^(]+\(|".*"|".+"|\[1?6\]|a, b\)|=$|.*|a*|^|$|\^|\$|x\[1|[[]1|[^]]+\]'''.split('|')
P = [p.replace('~', '|') for p in P]
C = [f"grep {f} -e '{p}' big" for f in ('-rn', '-rnE', '-rlE', '-rniE', '-rcE', '-rhE', '-rnwE', '-rE -m 1', '-rnE -A1') for p in P if not (p in ('50%.done', '[a-c-e]') and f in ('-rlE', '-rcE'))]
C += ["grep -rnE -e 'def [a-z]+' -e '\\bbar' big", "grep -rn -e 'fo*_1' -e bar big", "grep -rnE --include=*.txt 'foo_[0-9]+' big", "cd big && grep -rnE 'foo_[0-9]+' . | head -20", "grep -rnE '[a-z]+\\(' big/1 big/2 --exclude=f1*", "grep -rnE '[a-z]+\\(' big | wc -l", "grep -rnoE '[a-z]+\\(' big", "grep -rnvE '[a-z]+' big"]
off = Later([EXE], env={'BLOODSH_QUICK': 'off'}); os.environ['BLOODSH_QUICK'] = '0'; on = Mcp([EXE])
bad = []; base = Baselines('grep_big', temp=d, fixture=fixture_of_dir(d))
# Over MCP there is no word about a binary file beside others that match. Whether `lat.txt` is one depends on the language.
def told(s): return re.sub(r'(?m)^grep: big/lat\.txt: binary file matches\n?', '', s)
def tidy(s): return re.sub(r'\d+-\d+\.txt', 'N', s).replace('command grep: ', 'grep: ').replace('/usr/bin/grep: ', 'grep: ')
def one(c):
    run = lambda m, c: lambda: tidy(m.call('run', cmd=c, cwd=d, timeout_ms=30000, t=60))
    def differ(a, b):
        if a != b and told(a) != a and told(b) == b:
            # That line also moves where a long answer is cut, so compare without it.
            quiet = '{ ' + c + '; } 2>/dev/null'
            return base.check(quiet, run(off, quiet), run(on, quiet), lambda a, b: a != b and (c, a, b))
        return a != b and (c, a, b)
    r = base.check(c, run(off, c), run(on, c), differ)
    if r: bad.append(r)
with ThreadPoolExecutor(6) as ex: list(ex.map(one, C))
off.close(); on.close()
for c, a, b in bad[:60]:
    x, y = a.split('\n'), b.split('\n')
    print('DIFFERENT', c, '\n   bash ', len(x), ascii([l for l in x if l not in y][:3])[:250], '\n   ours ', len(y), ascii([l for l in y if l not in x][:3])[:250])
print(f'{len(C) - len(bad)}/{len(C)} patterns the same {base.done()}')
sys.exit(bool(bad))
