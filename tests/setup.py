"""Installs into a made-up home folder that has every app, and takes it out again."""
import json, os, re, subprocess, sys, time, tomllib, winreg
from mcp_client import temp_dir
EXE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'bloodsh-setup.exe')
try: import yaml
except ImportError: yaml = None
bad = 0
def check(name, ok, seen=''):
    global bad
    bad += not ok
    if not ok: print('FAIL', name, repr(seen)[:900])
KEY = r'Software\bloodsh-test'  # stands in for the key with your PATH
PIPE = f'setup-life-{os.getpid()}'  # never your own daemon
def path(*new):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        if new: winreg.SetValueEx(k, 'Path', 0, new[1], new[0])
        try: return winreg.QueryValueEx(k, 'Path')
        except FileNotFoundError: return None
def home():
    h = temp_dir('bloodsh-setup-')
    env = {k: v for k, v in os.environ.items() if not re.search(r'CLAUDE|CODEX|HERMES|OPENCLAW|COPILOT|KIMI|MINIMAX|QODER|CODEBUDDY|STRATA|ATOMCODE|CRUSH|PI_CODING|DSH|BLOODSH', k)}
    return h, {**env, 'USERPROFILE': h, 'APPDATA': h + r'\AppData\Roaming', 'LOCALAPPDATA': h + r'\AppData\Local', 'BLOODSH_SETUP_KEY': KEY, 'BLOODSH_PIPE': PIPE}
def put(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(s.encode())
def get(p): return open(p, encoding='utf-8').read() if os.path.exists(p) else None
def run(env, *a):
    r = subprocess.run([EXE, *a], env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr
STD = {'mcpServers': {'other': {'command': 'x', 'args': ['a b', 'é\\"']}}, 'big': 12345678901234567890, 'f': 1.50, 'last': [1, {'z': None, 'a': True}]}
NEST = {'theme': 'x', 'mcp': {'servers': {'other': {'command': 'x'}}, 'k': 1}, 'permissions': [{'action': 'edit', 'resource': '*', 'effect': 'ask'}]}
J = {  # app: (settings file, what is in it, the rule file)
    'Antigravity': (r'.gemini\config\mcp_config.json', STD, r'.gemini\config\rules\bloodsh.md'),
    'Claude Code': ('.claude.json', STD, r'.claude\rules\bloodsh.md'), 'Claude Desktop': (r'AppData\Roaming\Claude\claude_desktop_config.json', STD, None),
    'Cursor': (r'.cursor\mcp.json', STD, None), 'opencode': (r'.config\opencode\opencode.json', NEST, r'.config\opencode\AGENTS.md'),
    'Copilot CLI': (r'.copilot\mcp-config.json', STD, r'.copilot\copilot-instructions.md'), 'Windsurf': (r'.codeium\windsurf\mcp_config.json', STD, None),
    'Devin': (r'AppData\Roaming\devin\mcp_config.json', STD, None), 'Kimi Code': (r'.kimi-code\mcp.json', STD, r'.kimi-code\AGENTS.md'),
    'Qoder CLI': (r'.qoder\settings.json', STD, r'.qoder\AGENTS.md'), 'ZCode': (r'.zcode\cli\config.json', NEST, r'.zcode\AGENTS.md'),
    'MiniMax Code': (r'.minimax\mcp.json', STD, r'.minimax\AGENTS.md'), 'CodeBuddy': (r'.codebuddy\.mcp.json', STD, r'.codebuddy\CODEBUDDY.md'),
    'Crush': (r'.config\crush\crush.json', {'mcp': {'other': {'type': 'http'}}, 'x': 1}, r'.config\crush\CRUSH.md'), 'Muse': (r'.config\muse\settings.json', {'schema_version': 1, **STD}, None),
    'Pi': (r'.pi\agent\mcp.json', STD, r'.pi\agent\AGENTS.md'), 'Oh-My-Pi': (r'.omp\agent\mcp.json', STD, r'.omp\agent\AGENTS.md'),
    'OpenClaw': (r'.openclaw\openclaw.json', NEST, r'.openclaw\workspace\AGENTS.md'), 'AtomCode': (r'.atomcode\mcp.json', STD, r'.atomcode\ATOMCODE.md')}
TOML = "# mine\nmodel = 'x'\n\n[mcp_servers.other]\ncommand = 'y'\n\n[mcp_servers.other.env]\nA = '1'\n\n[tui]\nk = true\n"
YAML = "model: x # mine\nmcp_servers:\n    other:\n        command: 'y'\nlast:\n  - 1\n"
CORDIS = "# mine\n- insert:\n    - id: other\n      name: 'x'\n"
T = {'Codex': (r'.codex\config.toml', TOML, r'.codex\AGENTS.md'), 'Grok': (r'.grok\config.toml', TOML, r'.grok\AGENTS.md'),
     'Hermes': (r'AppData\Local\hermes\config.yaml', YAML, r'AppData\Local\hermes\SOUL.md'),
     'DSH': (r'.dsh\profiles\web\cordis.patch.yml', CORDIS, r'.dsh\AGENTS.md'), 'Strata': (r'.strata\data\agent\home\profiles\web\cordis.patch.yml', CORDIS, r'.strata\data\agent\home\AGENTS.md')}
OWN = ('Antigravity', 'Claude Code')  # their rule is a file of its own
RULES = '# My rules\n\nBe nice.\n'
def servers(app, c):
    m = c['mcp'] if 'mcp' in c else c
    return m if app == 'Crush' else m['mcpServers'] if 'mcpServers' in m else m['servers']

# Every app with settings of its own.
h, env = home()
MINE = r'C:\a b;%USERPROFILE%\bin;;C:\b\;' + 'C:\\' + 'x' * 5000 + r'\é;'
path(MINE, winreg.REG_EXPAND_SZ)
at = lambda p: os.path.join(h, p)
for app, (f, c, rule) in J.items():
    put(at(f), json.dumps(c, ensure_ascii=False, indent=2) + '\n')
    if rule and app not in OWN: put(at(rule), RULES)
for f, c, rule in T.values(): put(at(f), c); put(at(rule), RULES)
code, out = run(env, '--list')
check('finds all 24', code == 0 and out.count(': ready') == 24 and out.count('\n') == 24, out)
for turn in ('install', 'again'):
    code, out = run(env, '--install')
    check(turn + ' says installed', code == 0 and out.count(': installed') == 24, out)
    for app, (f, c, rule) in J.items():
        new = json.loads(get(at(f))); mine = servers(app, new).pop('bloodsh', None)
        cmd = mine and (mine['command'][0] if app == 'opencode' else mine['command'])
        check(f'{turn} {app}: its entry', mine and os.path.samefile(cmd, at(r'.bloodsh\bloodsh.exe')) and (mine.get('env') or mine.get('environment')) == {'BLOOD_THREADS': '16'}, mine)
        check(f'{turn} {app}: the rest is as it was', json.dumps(new) == json.dumps(c), new)
        if app == 'Antigravity': check('Antigravity: eager tools and timeout', mine.get('timeoutSeconds') == 600 and mine.get('tools') == {'run': {'eager': True}, 'run_batch': {'eager': True}}, mine)
        if app == 'Claude Code': check('Claude Code: always shown', mine.get('alwaysLoad') is True, mine)
        if app == 'Kimi Code': check('Kimi Code: always shown', mine.get('deferred') is False, mine)
        if app == 'Crush': check('Crush: no backslashes', '\\' not in cmd, cmd)
    for app in ('Codex', 'Grok'):
        new = tomllib.loads(get(at(T[app][0]))); mine = new['mcp_servers'].pop('bloodsh')
        check(f'{turn} {app}', os.path.samefile(mine['command'], at(r'.bloodsh\bloodsh.exe')) and new == tomllib.loads(TOML) and get(at(T[app][0])).startswith(TOML.rstrip()), get(at(T[app][0])))
    y = get(at(T['Hermes'][0]))
    check(f'{turn} Hermes', y.count('\n    bloodsh:\n') == 1 and '    other:\n' in y and y.endswith('last:\n  - 1\n') and '# mine' in y, y)
    for app in ('DSH', 'Strata'): check(f'{turn} {app}', get(at(T[app][0])).startswith(CORDIS) and get(at(T[app][0])).count('serverName: bloodsh') == 1, get(at(T[app][0])))
    if yaml:
        n = yaml.safe_load(y); mine = n['mcp_servers'].pop('bloodsh'); check('Hermes as YAML', os.path.samefile(mine['command'], at(r'.bloodsh\bloodsh.exe')) and mine['env'] == {'BLOOD_THREADS': '16'} and n == yaml.safe_load(YAML), n)
        n = yaml.safe_load(get(at(T['DSH'][0]))); check('DSH as YAML', len(n) == 2 and n[1]['insert'][0]['config']['serverName'] == 'bloodsh', n)
    for app, (f, c, rule) in {**J, **T}.items():
        if rule: check(f'{turn} {app}: rule', get(at(rule)).count('Run every shell command') == 1 and (app in OWN or get(at(rule)).startswith(RULES)), get(at(rule)))
    ocp = get(at(r'.config\opencode\plugins\bloodsh.js')) or ''
    check(f'{turn} opencode: plugin', 'bloodsh_run_batch' in ocp and 'bloodsh_run' in ocp and 'bloodharness' not in ocp.lower(), ocp[:120])
g = at(r'.gemini\config')
check('Antigravity: skill', 'name: bloodsh' in (get(g + r'\skills\bloodsh\SKILL.md') or ''))
check('Antigravity: rule', (get(g + r'\rules\bloodsh.md') or '').startswith('---\ntrigger: always_on\n'))
check('opencode: skill', 'name: bloodsh' in (get(at(r'.config\opencode\skills\bloodsh\SKILL.md')) or ''))
v = subprocess.run([at(r'.bloodsh\bloodsh.exe'), '--version'], capture_output=True, text=True).stdout.split()
check('the installed program runs', v[:1] == ['bloodsh'], v)
me = f'setup-{os.getpid()}'
r = subprocess.run([at(r'.bloodsh\bloodsh-sh.exe'), '-c', 'echo ok; echo e >&2; exit 3'], env={**env, 'BLOODSH_PIPE': me, 'BLOODSH_IDLE_MS': '300'}, capture_output=True)
# Its daemon ends soon, and then the files can be moved.
end = time.time() + 10
while me in os.listdir('\\\\.\\pipe\\') and time.time() < end: time.sleep(.05)
time.sleep(.3)
check('the installed shell runs', (r.returncode, r.stdout, r.stderr) == (3, b'ok\n', b'e\n'), r)
check('and is not set as a shell by itself', 'bloodsh-sh' not in ''.join(get(at(x[0])) or '' for x in (*J.values(), *T.values())))
check('all files', all(os.path.exists(at('.bloodsh\\' + f)) for f in ('bloodsh-sh.exe', r'tools\rg.exe', r'tools\awk.exe', 'LICENSE.txt', r'tools\BLOOD-THIRD-PARTY-NOTICES.md')) and not os.path.exists(at(r'.bloodsh\agent')))
check('on PATH once', path() == (MINE + ';' + at('.bloodsh'), winreg.REG_EXPAND_SZ), path())
# An update while the old one runs.
p = subprocess.Popen([at(r'.bloodsh\bloodsh.exe')], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
os.rename(at(r'.bloodsh\bloodsh.exe'), at(r'.bloodsh\run.exe')); put(at(r'.bloodsh\bloodsh.exe'), 'old'); 
code, out = run(env, '--list'); check('sees an old one', out.count(': old') == 24, out)
code, out = run(env, '--install', 'cursor'); check('one app updates it for all', out == 'Cursor: installed\n' and run(env, '--list')[1].count(': installed') == 24, out)
p.stdin.close(); p.wait(10)
code, out = run(env, '--uninstall', 'cursor'); check('taking one out keeps the program', os.path.exists(at(r'.bloodsh\bloodsh.exe')) and run(env, '--list')[1].count(': installed') == 23, out)
os.remove(at(r'.bloodsh\run.exe'))
code, out = run(env, '--uninstall')
check('uninstall', code == 0 and run(env, '--list')[1].count(': ready') == 24, out)
check('opencode: plugin removed', not os.path.exists(at(r'.config\opencode\plugins\bloodsh.js')))
for app, (f, c, rule) in J.items(): check(f'after: {app}', json.dumps(json.loads(get(at(f)))) == json.dumps(c), get(at(f)))
for app, (f, c, rule) in T.items(): check(f'after: {app}', get(at(f)) == c, get(at(f)))
for app, (f, c, rule) in {**J, **T}.items():
    if rule and app not in OWN: check(f'after: {app} rules', get(at(rule)) == RULES, get(at(rule)))
left = [os.path.join(d, f) for d, _, fs in os.walk(h) for f in fs if 'bloodsh' in os.path.join(d, f)[len(h):].lower() and not f.endswith('.before-bloodsh')]
check('PATH is as it was', path() == (MINE, winreg.REG_EXPAND_SZ), path())
check('nothing of ours is left', not left and not os.path.exists(at('.bloodsh')), left)

with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as k: winreg.DeleteValue(k, 'Path')
# Apps without settings yet, and settings we must not touch.
h, env = home()
for d in ('.cursor', '.codex', r'.config\opencode', r'AppData\Local\hermes', r'.config\muse', r'.dsh\profiles\tui', '.grok', '.copilot', '.qoder', '.pi\\agent'): os.makedirs(at(d))
COMMENT = '{\n  // mine\n  "mcpServers": {}\n}\n'
put(at(r'.copilot\mcp-config.json'), COMMENT); put(at(r'.qoder\settings.json'), '{"a": 1,'); put(at(r'.grok\config.toml'), 'mcp_servers = { a = { command = "x" } }\n')
put(at(r'.pi\agent\mcp.json'), '\ufeff{"mcpServers":{}}'); put(at(r'.dsh\profiles\tui\cordis.patch.yml'), '[]\n')
code, out = run(env, '--install')
check('says what it could not do', code == 1 and out.count(': installed') == 7, out)
check('leaves those alone', get(at(r'.copilot\mcp-config.json')) == COMMENT and get(at(r'.qoder\settings.json')) == '{"a": 1,' and get(at(r'.grok\config.toml')).startswith('mcp_servers = {') and not os.path.exists(at(r'.copilot\copilot-instructions.md')))
check('new settings', json.loads(get(at(r'.config\muse\settings.json')))['schema_version'] == 1 and '$schema' in json.loads(get(at(r'.config\opencode\opencode.json'))) and 'bloodsh' in tomllib.loads(get(at(r'.codex\config.toml')))['mcp_servers'] and get(at(r'AppData\Local\hermes\config.yaml')).count('mcp_servers:') == 1)
check('a PATH where there was none', path() == (at('.bloodsh'), winreg.REG_EXPAND_SZ), path())
code, out = run(env, '--uninstall')
check('and out again', code == 0 and path() is None and not os.path.exists(at(r'.codex\config.toml')) and not os.path.exists(at(r'.codex\AGENTS.md')) and get(at(r'.dsh\profiles\tui\cordis.patch.yml')) == '[]\n', out)

# bloodsh as the shell of an app: the Shell tab.
h, env = home()
OC, PI, KEPT = at(r'.config\opencode\opencode.json'), at(r'.pi\agent\settings.json'), at(r'.bloodsh\shell-backup.json')
SH, SH6 = at(r'.bloodsh\sh\bash.exe'), at(r'.bloodsh\bloodsh-sh.exe')  # the second one was it up to 0.6.0
oc = {'shell': 'C:\\Program Files\\Git\\bin\\bash.exe', 'theme': 'é', 'mcp': {'servers': {'other': {'command': 'x'}}}, 'n': 1.50}
pi = {'theme': 'dark', 'packages': []}
code, out = run(env, '--shell-list'); check('shell: no app, no line', (code, out) == (0, ''), out)
put(OC, json.dumps(oc, ensure_ascii=False, indent=2) + '\n'); put(PI, json.dumps(pi, indent=2) + '\n')
load = lambda p: json.loads(get(p))
code, out = run(env, '--shell-list'); check('shell: both are ready', (code, out) == (0, 'opencode: ready\nPi: ready\n'), out)
put(at(r'.local\bin\claude.exe'), '')
code, out = run(env, '--list'); check('claude: the CLI alone is found', 'Claude Code: ready' in out, out)
os.remove(at(r'.local\bin\claude.exe'))
code, out = run(env, '--shell-compact', 'on'); check('shell: nothing to make compact yet', code == 1 and not os.path.exists(at('.bloodsh')), out)
code, out = run(env, '--shell-nobash', 'on'); check('shell: nor to keep Bash out of', code == 1 and not os.path.exists(at('.bloodsh')), out)
code, out = run(env, '--shell-quick', 'on'); check('shell: nor to make quick', code == 1 and not os.path.exists(at('.bloodsh')), out)
code, out = run(env, '--shell-exact', 'on'); check('shell: nor to make exact', code == 1 and not os.path.exists(at('.bloodsh')), out)
code, out = run(env, '--shell-bloody', 'on'); check('shell: nor to make bloody', code == 1 and not os.path.exists(at('.bloodsh')), out)
code, out = run(env, '--shell-install')
check('shell: installs', (code, out) == (0, 'opencode: installed\nPi: installed\n'), out)
check('shell: opencode has it, and the rest is as it was', json.dumps(load(OC)) == json.dumps({**oc, 'shell': SH}), get(OC))
check('shell: Pi has it, and the rest is as it was', load(PI) == {**pi, 'shellPath': SH}, get(PI))
check('shell: the programs are there without MCP', all(os.path.exists(at('.bloodsh\\' + f)) for f in ('bloodsh-sh.exe', 'bloodsh.exe', r'tools\rg.exe', r'tools\awk.exe', r'tools\jq.exe')) and not os.path.exists(at(r'.bloodsh\tools\bloody\sed.exe')) and open(SH, 'rb').read() == open(SH6, 'rb').read())
check('shell: no app got an MCP server', run(env, '--list')[1] == 'opencode: ready\nPi: ready\n' and not os.path.exists(at(r'.config\opencode\AGENTS.md')))
U = lambda p: p.replace('\\', '/')
kept = {U(OC): {'key': 'shell', 'was': oc['shell']}, U(PI): {'key': 'shellPath', 'absent': True}}
check('shell: the old ones are kept', load(KEPT) == kept, get(KEPT))
code, out = run(env, '--shell-install'); check('shell: once more keeps the first', code == 0 and load(KEPT) == kept, get(KEPT))
code, out = run(env, '--shell-compact', 'on'); check('shell: compact on', code == 0 and os.path.exists(at(r'.bloodsh\compact')), out)
code, out = run(env, '--shell-compact', 'off'); check('shell: compact off', code == 0 and not os.path.exists(at(r'.bloodsh\compact')), out)
# The daemon: `--start`, `--status` and `--stop`.
from watch_bash import snap, path as exe_of
B = at(r'.bloodsh\bloodsh.exe')
def life(*a, **k):
    r = subprocess.run([B, *a], env={**env, **k}, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL); return r.returncode, r.stdout
def ours():  # what runs from the made-up home, and each Bash below it
    s = snap(); mine = {p for p, (pp, n) in s.items() if n in ('bloodsh.exe', 'bloodsh-sh.exe', 'bash.exe') and exe_of(p).startswith(at('.bloodsh').lower())}
    return [(p, n) for p, (pp, n) in s.items() if p in mine or (n in ('bash.exe', 'sh.exe') and pp in mine)]
check('life: stopped', life('--status') == (0, 'daemon: stopped\nsettings: none\n') and life('--stop') == (0, 'already stopped\n'), life('--status'))
code, out = life('--start'); pid = int(re.search(r'PID (\d+)', out)[1]) if 'PID' in out else 0
check('life: started', code == 0 and out.startswith('started (PID ') and [p for p, n in ours()] == [pid], (out, ours()))
check('life: not twice', life('--start') == (0, f'already running (PID {pid})\n') and len(ours()) == 1, ours())
for s in ('compact', 'bloody', 'nobash', 'exact'): code, out = run(env, f'--shell-{s}', 'on'); check(f'shell: {s} on', code == 0 and os.path.exists(at('.bloodsh\\' + s)), out)
check('life: says what is on', life('--status') == (0, f'daemon: running (PID {pid})\nsettings: compact, bloody, nobash, exact\nbloody: pack not installed (run bloodsh --bloody-install)\n'), life('--status'))
for s in ('compact', 'bloody', 'nobash', 'exact'): code, out = run(env, f'--shell-{s}', 'off'); check(f'shell: {s} off', code == 0 and not os.path.exists(at('.bloodsh\\' + s)), out)
# `--shell-quick` stays as the inverse of `--shell-exact`: quick is on by default, so off makes it exact.
code, out = run(env, '--shell-exact', 'on'); check('shell: exact on, again', code == 0 and os.path.exists(at(r'.bloodsh\exact')), out)
code, out = run(env, '--shell-quick', 'on'); check('shell: quick on takes exact off', code == 0 and os.path.exists(at(r'.bloodsh\quick')) and not os.path.exists(at(r'.bloodsh\exact')), out)
code, out = run(env, '--shell-quick', 'off'); check('shell: quick off makes exact', code == 0 and os.path.exists(at(r'.bloodsh\exact')) and not os.path.exists(at(r'.bloodsh\quick')), out)
code, out = run(env, '--shell-exact', 'off'); check('shell: exact off again', code == 0 and not os.path.exists(at(r'.bloodsh\exact')), out)
for _ in range(4): subprocess.run([SH, '-c', 'trap "echo bye" INT; echo hi'], env=env, capture_output=True, stdin=subprocess.DEVNULL)  # now a Bash waits
end = time.time() + 5
while time.time() < end and not any(n == 'bash.exe' for p, n in ours()): time.sleep(.05)
busy = [subprocess.Popen([SH, '-c', 'for i in 1 2 3; do echo $i; done; echo end'], env=env, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) for _ in range(8)]
said = [p.communicate(timeout=30)[0] for p in busy]
code, out = life('--stop'); check('life: stopped, and nothing is left', (code, out) == (0, 'stopped\n') and ours() == [], (out, ours()))
check('life: those before it had their answer', all(s == b'1\n2\n3\nend\n' for s in said), said)
check('life: no pipe', PIPE not in os.listdir('\\\\.\\pipe\\') and life('--status')[1].startswith('daemon: stopped'))
# Updating while it runs: the daemon stops first, so no old binary or daemon is left behind.
with open(B, 'ab') as f: f.write(b'x')
pidof = lambda: int(re.search(r'PID (\d+)', life('--status')[1]).group(1)) if re.search(r'PID (\d+)', life('--status')[1]) else 0
life('--start'); pid1 = pidof()
code, out = run(env, '--install')
pid2 = pidof()
check('update: the new binary is in place and a daemon answers', code == 0 and subprocess.run([B, '--version'], capture_output=True, text=True).stdout.startswith('bloodsh ') and ('daemon: running' in life('--status')[1] or 'something else listens' in life('--status')[1]), (pid1, pid2, out))
put(at(r'.bloodsh\bloodsh.exe.moved-1'), 'junk'); put(at(r'.bloodsh\tools\junk.moved'), 'junk'); put(at(r'.bloodsh\tools\bloody\keep.exe'), 'keep')
code, out = run(env, '--install')
moved = [f for f in os.listdir(at('.bloodsh')) if '.moved' in f] + [f for f in os.listdir(at(r'.bloodsh\tools')) if '.moved' in f]
old = [f for f in os.listdir(at('.bloodsh')) if '.old' in f]
check('update: moved files cleaned, a daemon answers, a bloody pack stays', code == 0 and not moved and get(at(r'.bloodsh\tools\bloody\keep.exe')) == 'keep' and ('daemon: running' in life('--status')[1] or 'something else listens' in life('--status')[1]) and (pid2 == pid1 or not old), (moved, old, pid1, pid2, out))
try:
    with open(B, 'ab') as f: f.write(b'x')
except OSError: pass  # a running image can refuse it; the differs-check below is only for exercising the stop path
mcp = subprocess.Popen([B], env={**env, 'BLOODSH_PIPE': PIPE + '-m'}, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
end = time.time() + 10
while PIPE + '-m' not in os.listdir('\\\\.\\pipe\\') and time.time() < end: time.sleep(.05)
code, out = run(env, '--install')
check('update: a bare MCP server is not killed, the daemon answers', code == 0 and mcp.poll() is None and ('daemon: running' in life('--status')[1] or 'something else listens' in life('--status')[1]), (out, mcp.poll(), life('--status')))
mcp.kill(); mcp.wait(timeout=30)
for pid, _n in ours(): subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True)
time.sleep(.5)# Calls that come while it ends go to the next one.
life('--start'); mix = [subprocess.Popen([SH, '-c', f'echo {i}'], env=env, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) if i != 6 else subprocess.Popen([B, '--stop'], env=env, stdout=subprocess.PIPE) for i in range(16)]
said = [p.communicate(timeout=30)[0] for p in mix]
check('life: stopped in a burst', all(s == b'%d\n' % i for i, s in enumerate(said) if i != 6), said)
check('life: and gone', life('--stop')[0] == 0 and ours() == [], ours())
# An MCP server that answers shells only stops doing that.
m = subprocess.Popen([B], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE); end = time.time() + 10
while PIPE not in os.listdir('\\\\.\\pipe\\') and time.time() < end: time.sleep(.05)
code, out = life('--stop'); check('life: an MCP server stays', code == 0 and out.startswith('stopped answering shells') and m.poll() is None and PIPE not in os.listdir('\\\\.\\pipe\\'), out)
m.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'); m.stdin.flush(); check('life: and works', b'"id":1' in m.stdout.readline()); m.stdin.close(); m.wait(10)
# Quick is on by default; the file `exact` turns it off, and BLOODSH_QUICK beats it either way.
# The stats say whether the `/c/` words were turned without Bash (field 5 is 1) or Bash did it all.
open(at(r'.bloodsh\exact'), 'w').close(); put(at('n.py'), 'import sys\nprint(sys.argv[1:])\n')
def seen(**k):
    one = at('qstats.txt')
    if os.path.exists(one): os.remove(one)
    subprocess.run([SH, '-c', 'python n.py --flag=/c/x'], cwd=h, env={**env, 'BLOODSH_STATS': one, **k}, capture_output=True, stdin=subprocess.DEVNULL)
    rows = open(one).read().strip().split('\t') if os.path.exists(one) else []
    return rows[4] if len(rows) > 4 else 'none'
check('exact: the file turns quick off, the variable beats it', seen() == '0' and seen(BLOODSH_QUICK='1') == '1' and seen(BLOODSH_QUICK='0') == '0', (seen(),))
os.remove(at(r'.bloodsh\exact')); life('--stop')
SAY = lambda **k: subprocess.run([SH, '-c', 'trap "echo bye" INT; echo 2'], env={**env, 'BLOODSH_PIPE': 'off', **k}, capture_output=True, stdin=subprocess.DEVNULL)
code, out = run(env, '--shell-nobash', 'on'); check('shell: no Bash on', code == 0 and os.path.exists(at(r'.bloodsh\nobash')), out)
r = SAY(); check('shell: and then there is none', r.returncode == 199 and r.stderr.startswith(b'bloodsh (--strict-nobash): '), r)
r = SAY(BLOODSH_NOBASH='0'); check('shell: BLOODSH_NOBASH=0 beats the file', (r.returncode, r.stdout) == (0, b'2\n'), r)
code, out = run(env, '--shell-nobash', 'off'); check('shell: no Bash off', code == 0 and not os.path.exists(at(r'.bloodsh\nobash')), out)
r = SAY(); check('shell: Bash is back', (r.returncode, r.stdout) == (0, b'2\n'), r)
check('shell: wrong words', run(env, '--shell-nobash')[0] == 2 and run(env, '--shell-nobash', 'maybe')[0] == 2 and run(env, '--shell-quick')[0] == 2 and run(env, '--shell-exact')[0] == 2 and run(env, '--shell-exact', 'maybe')[0] == 2 and run(env, '--shell-compact')[0] == 2 and run(env, '--shell-bloody')[0] == 2 and run(env, '--shell-what')[0] == 2)
# MCP comes and goes without touching the shell, and the other way round.
code, out = run(env, '--install'); both = load(OC)
check('shell: MCP beside it', code == 0 and both['shell'] == SH and 'bloodsh' in both['mcp']['servers'], both)
code, out = run(env, '--shell-remove', 'OPENCODE'); now = load(OC)
check('shell: gone, MCP stays', out == 'opencode: removed\n' and now['shell'] == oc['shell'] and 'bloodsh' in now['mcp']['servers'], now)
check('shell: the other one is still kept', load(KEPT) == {U(PI): kept[U(PI)]}, get(KEPT))
run(env, '--shell-install', 'opencode'); code, out = run(env, '--uninstall')
check('shell: MCP gone, the shell stays', code == 0 and json.dumps(load(OC)) == json.dumps({**oc, 'shell': SH}) and load(PI)['shellPath'] == SH and os.path.exists(SH) and os.path.exists(KEPT), get(OC))
check('shell: still on PATH', path() == (at('.bloodsh'), winreg.REG_EXPAND_SZ), path())
put(SH, 'old'); check('shell: sees an old one', run(env, '--shell-list')[1] == 'opencode: old\nPi: old\n')
code, out = run(env, '--shell-install', 'pi'); check('shell: one app updates it for both', run(env, '--shell-list')[1] == 'opencode: installed\nPi: installed\n', out)
code, out = run(env, '--shell-remove')
check('shell: all as it was', code == 0 and json.dumps(load(OC)) == json.dumps(oc) and json.dumps(load(PI)) == json.dumps(pi), (get(OC), get(PI)))
check('shell: nothing of ours is left', not os.path.exists(at('.bloodsh')) and path() is None, path())
check('shell: twice does nothing', run(env, '--shell-remove')[1] == 'opencode: not installed\nPi: not installed\n')
# 0.6.0 set bloodsh-sh.exe: that is an old one, and what it kept is still what comes back.
put(OC, json.dumps({**oc, 'shell': SH6})); put(PI, json.dumps({**pi, 'shellPath': SH6})); put(SH6, 'old'); put(KEPT, json.dumps(kept))
check('0.6.0: an update is there', run(env, '--shell-list')[1] == 'opencode: old\nPi: old\n')
run(env, '--shell-install', 'pi'); check('0.6.0: for each app', run(env, '--shell-list')[1] == 'opencode: old\nPi: installed\n' and load(OC)['shell'] == SH6)
run(env, '--shell-install'); check('0.6.0: updated, the first one stays kept', load(OC)['shell'] == load(PI)['shellPath'] == SH and load(KEPT) == kept, get(KEPT))
run(env, '--shell-remove'); check('0.6.0: all as it was', load(OC) == oc and load(PI) == pi and not os.path.exists(at('.bloodsh')), (get(OC), get(PI)))
put(OC, json.dumps({**oc, 'shell': SH6})); put(SH6, 'old'); put(KEPT, json.dumps({U(OC): kept[U(OC)]}))
run(env, '--shell-remove'); check('0.6.0: away without an update', load(OC) == oc and not os.path.exists(at('.bloodsh')), get(OC))
# Claude Code has it inside `env`, beside others of yours, and its servers in another file.
CC, KEY1 = at(r'.claude\settings.json'), 'CLAUDE_CODE_GIT_BASH_PATH'
os.makedirs(at('.claude'))
for was in (None, {'model': 'x', 'n': 1.50}, {'env': {}}, {'env': {'A': 'é', 'B': '2'}, 'hooks': {'x': [1]}}, {'env': {'A': '1', KEY1: 'C:\\Git\\bin\\bash.exe', 'B': '2'}, 'z': None}):
    if was is not None: put(CC, json.dumps(was, ensure_ascii=False))
    run(env, '--shell-install', 'claude code'); now = load(CC)
    check(f'Claude Code: set in {was}', now == {**(was or {}), 'env': {**(was or {}).get('env', {}), KEY1: SH}} and run(env, '--shell-list', 'claude code')[1] == 'Claude Code: installed\n', now)
    check('Claude Code: no server', not os.path.exists(at('.claude.json')) and os.listdir(at('.claude')) == [f for f in os.listdir(at('.claude')) if f.startswith('settings.json')], os.listdir(at('.claude')))
    run(env, '--shell-install', 'claude code'); run(env, '--shell-remove', 'claude code')
    check(f'Claude Code: back to {was}', (json.dumps(load(CC)) == json.dumps(was)) if was else not os.path.exists(CC), get(CC))
put(CC, '{"model": "x"}'); run(env, '--shell-install', 'claude code'); put(CC, json.dumps({'env': {KEY1: SH, 'MINE': '1'}})); run(env, '--shell-remove', 'claude code')
check('Claude Code: what you added stays', load(CC) == {'env': {'MINE': '1'}}, get(CC))
put(CC, '{"env": "text"}'); code, out = run(env, '--shell-install', 'claude code'); check('Claude Code: no object there', code == 1 and get(CC) == '{"env": "text"}' and not os.path.exists(at('.bloodsh')), out)
there = {**env, 'CLAUDE_CONFIG_DIR': at('cc')}; os.makedirs(at('cc')); run(there, '--shell-install', 'claude code'); check('Claude Code: elsewhere', load(at(r'cc\settings.json')) == {'env': {KEY1: SH}})
run(there, '--shell-remove', 'claude code'); check('Claude Code: and gone there', os.listdir(at('cc')) == [f for f in os.listdir(at('cc')) if 'before' in f], os.listdir(at('cc')))
for f in os.listdir(at('.claude')): os.remove(at('.claude\\' + f))
os.rmdir(at('.claude'))
# An app without settings, a shell that is not text, and one you changed yourself in between.
for was in (None, ['bash', '-l'], None):
    put(OC, json.dumps({**({'shell': was} if was else {}), 'a': 1})) if was or os.path.exists(OC) else None
    before = load(OC); run(env, '--shell-install', 'opencode'); check('shell: set', load(OC)['shell'] == SH, get(OC))
    run(env, '--shell-remove', 'opencode'); check(f'shell: back to {was}', load(OC) == before, get(OC))
os.remove(PI); run(env, '--shell-install', 'pi'); check('shell: new settings', load(PI) == {'shellPath': SH}, get(PI))
run(env, '--shell-remove', 'pi'); check('shell: and gone again', not os.path.exists(PI), get(PI))
run(env, '--shell-install', 'opencode'); put(OC, '{"shell": "mine"}'); code, out = run(env, '--shell-remove')
check('shell: your own choice stays', load(OC) == {'shell': 'mine'} and 'opencode: not installed' in out, get(OC))
run(env, '--shell-install', 'opencode'); check('shell: and is what comes back', load(KEPT)[U(OC)]['was'] == 'mine', get(KEPT)); 
run(env, '--shell-remove'); check('shell: it is back', load(OC) == {'shell': 'mine'}, get(OC))
# Written by hand: with other slashes and case, and nothing kept.
put(OC, json.dumps({'shell': U(SH).upper()})); run(env, '--install', 'pi'); check('shell: knows one set by hand', run(env, '--shell-list', 'opencode')[1] == 'opencode: installed\n')
run(env, '--uninstall'); check('shell: which keeps the programs', os.path.exists(SH))
# What it must not change.
put(KEPT, '{"a'); code, out = run(env, '--shell-remove', 'opencode'); check('shell: a broken backup changes nothing', code == 1 and 'shell-backup.json' in out and U(SH).upper() in get(OC), out)
os.remove(KEPT); put(OC, '{\n  // mine\n  "shell": ' + json.dumps(SH) + '\n}\n'); text = get(OC)
code, out = run(env, '--shell-install', 'opencode'); check('shell: comments', code == 1 and 'mistake or a comment' in out and get(OC) == text, out)
run(env, '--install', 'pi'); run(env, '--uninstall', 'pi'); check('shell: named in settings it cannot read, so it stays', os.path.exists(SH))
os.replace(OC, OC + 'c'); put(OC, '{}'); code, out = run(env, '--shell-install', 'opencode')
check('shell: jsonc', code == 1 and 'opencode.jsonc. Rename it to .json (without comments) first.' in out and get(OC) == '{}', out)
os.remove(OC + 'c')
# Pi's folder can be somewhere else, and may move back while bloodsh is its shell.
moved = {**env, 'PI_CODING_AGENT_DIR': at(r'elsewhere\pi')}; put(at(r'elsewhere\pi\settings.json'), '{"shellPath":"x"}')
run(moved, '--shell-install', 'pi'); check('shell: Pi elsewhere', load(at(r'elsewhere\pi\settings.json')) == {'shellPath': SH} and not os.path.exists(PI))
run(env, '--install', 'pi'); run(env, '--uninstall', 'pi'); check('shell: the moved one keeps the programs', os.path.exists(SH))
run(moved, '--shell-remove', 'pi'); check('shell: back there too', load(at(r'elsewhere\pi\settings.json')) == {'shellPath': 'x'} and not os.path.exists(at('.bloodsh')))

# Copy path is for an app that is not in the list: then nothing here can know when the programs may go.
code, out = run(env, '--shell-path'); check('shell: a path for any app', (code, out.strip()) == (0, SH) and os.path.exists(SH) and os.path.exists(at(r'.bloodsh\manual')), out)
run(env, '--shell-install', 'opencode'); run(env, '--shell-remove', 'opencode'); check('shell: it stays when the last app is out', os.path.exists(SH) and os.path.exists(at(r'.bloodsh\bloodsh.exe')))
run(env, '--install', 'pi'); code, out = run(env, '--uninstall'); check('shell: and when all are', code == 0 and os.path.exists(SH), out)
run(env, '--shell-install', 'opencode'); code, out = run(env, '--shell-clear-manual'); check('shell: no other app uses it, but one of ours does', code == 0 and os.path.exists(SH) and not os.path.exists(at(r'.bloodsh\manual')), out)
run(env, '--shell-remove', 'opencode'); check('shell: then it goes', not os.path.exists(at('.bloodsh')))
run(env, '--shell-path'); code, out = run(env, '--shell-clear-manual'); check('shell: and at once when nobody has it', code == 0 and not os.path.exists(at('.bloodsh')), out)
check('shell: nothing to clear', run(env, '--shell-clear-manual')[0] == 0)

# DSH: its shell is a plugin of ours, in the settings for all of its profiles. The MCP server is in those of each.
h, env = home()
D, WEB, KEPT, PLUG = at(r'.dsh\cordis.patch.yml'), at(r'.dsh\profiles\web\cordis.patch.yml'), at(r'.bloodsh\shell-backup.json'), at(r'.bloodsh\dsh')
NEW = '# Your patch layer:\n# a list.\n[]\n'  # as DSH writes it
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'agent', 'dsh')
raw = lambda p: open(p, 'rb').read() if os.path.exists(p) else None
synced = lambda: all(raw(os.path.join(PLUG, n)) == raw(os.path.join(SRC, n)) for n in ('index.js', 'package.json'))
ROWS = [{'insert': [{'id': 'bloodsh-shell', 'name': PLUG.replace('\\', '/') + '/index.js'}]}, {'id': 'pwsh-sandbox', 'disabled': True}]
def has_shell(p, before=[]):
    t = get(p) or ''
    return t.count('# bloodsh shell:start') == t.count('# bloodsh shell:end') == t.count('id: bloodsh-shell') == 1 and (not yaml or yaml.safe_load(t) == before + ROWS)
check('DSH: not here, no line', run(env, '--shell-list') == (0, ''))
put(WEB, NEW)
check('DSH: ready', run(env, '--shell-list') == (0, 'DSH: ready\n'), run(env, '--shell-list'))
for turn in ('install', 'again'):
    code, out = run(env, '--shell-install', 'dsh'); check(f'DSH: {turn}', (code, out) == (0, 'DSH: installed\n') and has_shell(D), (out, get(D)))
check('DSH: the plugin is there, and what it starts', synced() and os.path.exists(at(r'.bloodsh\sh\bash.exe')))
check('DSH: no MCP server came with it', get(WEB) == NEW and run(env, '--list')[1] == 'DSH: ready\n' and run(env, '--shell-list')[1] == 'DSH: installed\n')
code, out = run(env, '--shell-remove', 'dsh'); check('DSH: all as it was', (code, out) == (0, 'DSH: removed\n') and not os.path.exists(D) and get(WEB) == NEW and not os.path.exists(at('.bloodsh')), (out, get(D)))
check('DSH: twice does nothing', run(env, '--shell-remove', 'dsh') == (0, 'DSH: not installed\n'))
# Both, in and out in each order, beside rows of yours.
MINE = [{'insert': [{'id': 'other', 'name': 'x'}]}]
for first, second in (('--install', '--shell-install'), ('--shell-install', '--install')):
    for out1, out2 in (('--uninstall', '--shell-remove'), ('--shell-remove', '--uninstall')):
        for text, rows in ((CORDIS, MINE), (NEW, [])):
            what = f'DSH: {first} {second} {out1} {out2} {len(rows)}'
            put(D, text); put(WEB, text); run(env, first, 'dsh'); run(env, second, 'dsh')
            check(what + ': both in', has_shell(D, rows) and get(WEB).count('serverName: bloodsh') == 1 and 'bloodsh shell' not in get(WEB) and 'serverName' not in get(D) and synced(), (get(D), get(WEB)))
            run(env, out1, 'dsh'); shell = out1 == '--uninstall'
            check(what + ': one out', has_shell(D, rows) == shell and ('serverName: bloodsh' in get(WEB)) != shell and get(WEB if shell else D) == text and os.path.exists(PLUG) == shell and os.path.exists(at(r'.bloodsh\bloodsh.exe')), (get(D), get(WEB)))
            run(env, out2, 'dsh'); check(what + ': none left', get(D) == get(WEB) == text and not os.path.exists(at('.bloodsh')), (get(D), get(WEB)))
# Even with both in one file each knows its own.
put(D, CORDIS); run(env, '--shell-install', 'dsh'); block = '# bloodsh:start\n- insert:\n    - id: mcp-bloodsh\n      name: y\n# bloodsh:end\n'
put(D, get(D) + block); run(env, '--shell-remove', 'dsh'); check('DSH: the block of the server stays', get(D) == CORDIS + block, get(D))
# Rows you add later stay, also in a file that was not there.
os.remove(D); run(env, '--shell-install', 'dsh'); put(D, get(D) + CORDIS); run(env, '--shell-remove', 'dsh'); check('DSH: later rows stay', get(D) == CORDIS, get(D))
# What it must not change.
put(D, 'a: map\n'); code, out = run(env, '--shell-install', 'dsh'); check('DSH: no list', code == 1 and "can't change safely" in out and get(D) == 'a: map\n' and not os.path.exists(at('.bloodsh')), out)
# An update brings a new plugin, also when it is one of another app.
put(D, NEW); run(env, '--shell-install', 'dsh'); put(os.path.join(PLUG, 'index.js'), 'old')
check('DSH: sees an old one', run(env, '--shell-list')[1] == 'DSH: old\n'); run(env, '--install', 'dsh'); check('DSH: updated', synced() and run(env, '--shell-list')[1] == 'DSH: installed\n')
run(env, '--uninstall'); run(env, '--shell-remove'); check('DSH: and all gone', not os.path.exists(at('.bloodsh')) and get(D) == get(WEB) == NEW)
# Another app's shell does not need the plugin.
put(at(r'.pi\agent\settings.json'), '{"a": 1}'); run(env, '--shell-install'); run(env, '--shell-remove', 'dsh'); check('DSH: only the plugin goes', not os.path.exists(PLUG) and os.path.exists(at(r'.bloodsh\sh\bash.exe')))
run(env, '--shell-remove', 'pi'); check('DSH: then the rest', not os.path.exists(at('.bloodsh')))
# DSH_HOME, for both. A blank one is none.
far = at(r'far off~1\dsh'); moved = {**env, 'DSH_HOME': far}; put(far + r'\profiles\web\cordis.patch.yml', NEW)
run(moved, '--shell-install', 'dsh'); run(moved, '--install', 'dsh')
check('DSH: elsewhere', has_shell(far + r'\cordis.patch.yml') and 'serverName: bloodsh' in get(far + r'\profiles\web\cordis.patch.yml') and 'bloodsh' in (get(far + r'\AGENTS.md') or '') and get(D) == get(WEB) == NEW)
run(moved, '--uninstall', 'dsh'); run(env, '--install', 'dsh'); run(env, '--uninstall', 'dsh'); check('DSH: the moved one keeps its plugin', synced())
run(moved, '--shell-remove', 'dsh'); check('DSH: back there too', not os.path.exists(far + r'\cordis.patch.yml') and get(far + r'\profiles\web\cordis.patch.yml') == NEW and not os.path.exists(at('.bloodsh')))
blank = {**env, 'DSH_HOME': ' '}; run(blank, '--shell-install', 'dsh'); check('DSH: a blank DSH_HOME', has_shell(D)); run(blank, '--shell-remove', 'dsh'); check('DSH: and out', get(D) == NEW)

# The window, drawn without showing it. A PC without a graphics card may not be able to.
os.makedirs(at('.cursor'), exist_ok=True)
for tab in ('mcp', 'shell', 'settings'):
    shot = os.path.join(h, tab + '.png')
    r = subprocess.run([EXE], env={**env, 'BLOODSH_SETUP_SHOT': shot, 'BLOODSH_SETUP_TAB': tab}, timeout=60).returncode
    if os.environ.get('CI') and r: print('no window here:', r)
    else: check(f'the {tab} tab draws', r == 0 and os.path.getsize(shot) > 5000, r)
if os.environ.get('SHOTS'):
    import shutil
    for tab in ('mcp', 'shell', 'settings'): shutil.copy(os.path.join(h, tab + '.png'), os.environ['SHOTS'])
winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
print('FAILED' if bad else 'setup: all passed')
sys.exit(bool(bad))
