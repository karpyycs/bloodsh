"""bloodsh against the shell opencode uses by default, on commands agents run all the time.

    python tests/speed.py [folder]

opencode starts its shell again for every command: Git Bash here, or PowerShell with --powershell."""
import os, shutil, statistics, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp_client import Mcp
args = [a for a in sys.argv[1:] if not a.startswith('--')]
where = os.path.abspath(args[0] if args else '.')
here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bloodsh.exe')
installed = os.path.expanduser(r'~\.bloodsh\bloodsh.exe')
exe = installed if os.path.exists(installed) else here
git = shutil.which('git') or r'C:\Program Files\Git\cmd\git.exe'
# git.exe is one or two folders below the one that has bin\bash.exe.
bash = next((b for b in (os.path.join(os.path.dirname(git), *up, 'bin', 'bash.exe') for up in (['..'], ['..', '..'])) if os.path.exists(b) and 'mingw' not in os.path.abspath(b)), 'bash')
ps = '--powershell' in sys.argv
shell = ['powershell', '-NoLogo', '-NoProfile', '-NonInteractive', '-Command'] if ps else [bash, '-c']
name = 'PowerShell' if ps else 'Git Bash'
SAME = [('ls -la', 'Get-ChildItem -Force'), ('cat README.md | head -20', 'Get-Content README.md -TotalCount 20'),
        ('find . -type f | wc -l', '(Get-ChildItem -Recurse -File -Force).Count'), ('grep -rn "TODO" .', 'Get-ChildItem -Recurse -File -Force | Select-String -CaseSensitive TODO'),
        ("awk '{print $1}' README.md | sort | uniq -c", "Get-Content README.md | ForEach-Object { ($_ -split ' ')[0] } | Group-Object"),
        ('git status --short', 'git status --short')]
if not ps: SAME += [('sed -n "1,40p" README.md', ''), ('pwd; ls; git log --oneline | head -5', '')]
if not os.path.exists(os.path.join(where, 'README.md')): SAME = [c for c in SAME if 'README' not in c[0]]
m = Mcp([exe])

def ms(run, most=7):
    t = []
    while len(t) < most and sum(t) < 4000: a = time.perf_counter(); run(); t.append((time.perf_counter() - a) * 1000)
    return statistics.median(t)
print(f'In {where}, in milliseconds\n\n{"":46}{name:>12}{"bloodsh":>12}'); all_a = all_b = 0
for c, p in SAME:
    a = ms(lambda: subprocess.run(shell + [p if ps else c], cwd=where, stdin=subprocess.DEVNULL, capture_output=True))
    b = ms(lambda: m.call('run', cmd=c, cwd=where)); all_a += a; all_b += b
    print(f'{c:46}{a:12.1f}{b:12.1f}{a / b:9.0f}x')
print(f'{"all of them once":46}{all_a:12.1f}{all_b:12.1f}{all_a / all_b:9.0f}x')
m.close()
