import atexit,hashlib,json,os,queue,shutil,stat,subprocess,sys,tempfile,threading,time
def stats_rows(path,least=1):
    """The whole lines of a stats file. A line is written just after its answer, so give it a moment."""
    end=time.time()+10
    while True:
        t=open(path,encoding='utf-8').read() if os.path.exists(path) else ''
        rows=[l.split('\t') for l in t.split('\n')[:-1]]
        if len(rows)>=least or time.time()>end: return rows
        time.sleep(.05)
def temp_dir(prefix):
    """A new folder that is gone when the test ends, however it ends."""
    d=tempfile.mkdtemp(prefix=prefix);atexit.register(remove,d);return d
def remove(d):
    def again(f,p,e):
        # Read-only files: git makes them, and so do the tests.
        try: os.chmod(p,stat.S_IWRITE);f(p)
        except OSError: pass
    for _ in range(20):
        shutil.rmtree(d,onerror=again)
        if not os.path.exists(d): return
        time.sleep(.1)  # a program that just ended may still hold it
ENV={'BLOOD_THREADS':'16','BLOODSH_STATS':'off','BLOODSH_REFUSED_LOG':'off','BLOODSH_PLAIN':'1'}  # the first is what the installer puts in the app's config
def fixture_of(files):
    """A hash of fixture files by name and content (never their times): what a suite's answers hang on."""
    h=hashlib.sha256()
    for k in sorted(files):
        v=files[k]; h.update(k.encode()+b'\0'+(v if isinstance(v,bytes) else v.encode())+b'\0')
    return h.hexdigest()
def fixture_of_dir(d):
    files={}
    for root,dirs,fs in os.walk(d):
        dirs.sort()
        for f in sorted(fs):
            p=os.path.join(root,f); files[os.path.relpath(p,d).replace('\\','/')]=open(p,'rb').read()
    return fixture_of(files)
class Mcp:
    def __init__(s,argv,client='bench',env={}):
        s.p=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env={**os.environ,**ENV,**env})
        s.n=0;s.w={};s.l=threading.Lock();s.bad=[]
        threading.Thread(target=s._r,daemon=True).start()
        s.info=s.req('initialize',{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':client,'version':'1'}})
        s.send({'jsonrpc':'2.0','method':'notifications/initialized'})
    def _r(s):
        for line in s.p.stdout:
            try: m=json.loads(line)
            except Exception: s.bad.append(line);continue
            if 'id' in m and m['id'] in s.w: s.w.pop(m['id']).put(m)
    def send(s,m):
        with s.l: s.p.stdin.write((json.dumps(m)+'\n').encode());s.p.stdin.flush()
    def start(s,method,params=None):
        with s.l: s.n+=1;i=s.n;q=s.w[i]=queue.Queue()
        s.send({'jsonrpc':'2.0','id':i,'method':method,'params':params or {}});return q
    def req(s,method,params=None,t=60): return s.start(method,params).get(timeout=t)
    def call(s,name,t=60,**a):
        r=s.req('tools/call',{'name':name,'arguments':a},t)
        return r['result']['content'][0]['text'] if 'result' in r else r
    def close(s): s.p.stdin.close();s.p.wait(5)
class Later:
    """A server that starts when it is first asked something: with every baseline cached, Bash's never does."""
    def __init__(s,argv,env={}): s.a=argv,env;s.m=None;s.l=threading.Lock()
    def call(s,*a,**k):
        with s.l: s.m=s.m or Mcp(s.a[0],env=s.a[1])
        return s.m.call(*a,**k)
    def close(s):
        if s.m: s.m.close()
# Taken out, so that no command that prints its environment shows it.
CACHE=os.environ.pop('BLOODSH_BASELINE_CACHE','')
class Baselines:
    """What the real Bash (or gawk) answers, kept between runs in $BLOODSH_BASELINE_CACHE/<suite>.json. Without that
    variable everything runs live. A kept answer can only ever say "the same": before anything counts as different, the
    real one is asked again. `reads`: the files beside the script its commands are from. `temp`: the folder it runs them
    in, whose name is another one each time. `skip(key, answer)`: what is not worth keeping, like today's date."""
    def __init__(s,suite,reads=(),temp='',skip=lambda k,a:False,fixture=None):
        s.suite=suite;s.skip=skip;s.temp=os.path.basename(temp);s.old={};s.new={};s.n=[0,0];s.stale=[];s.l=threading.Lock()
        s.file=CACHE and os.path.join(os.path.abspath(CACHE),suite+'.json')
        if not s.file: return
        # What the answers hang on: the tool versions, the locale, and the fixture files a suite made.
        # The test lists themselves are not hashed, so adding a case reuses the rest; a kept answer that
        # no longer matches is always asked of the real one again (see check).
        if fixture is None:
            here=os.path.dirname(os.path.abspath(__file__));h=hashlib.sha256()
            for f in (os.path.abspath(sys.argv[0]),__file__,*(os.path.join(here,x) for x in reads)): h.update(open(f,'rb').read()+b'\0')
            fixture=h.hexdigest()
        said=lambda *a: subprocess.run(a,capture_output=True,text=True).stdout.split('\n')[0]
        s.meta={'git':said('git','--version'),'gawk':said(r'C:\Program Files\Git\usr\bin\gawk.exe','--version'),'python':said('python','--version'),
                **{k:os.environ.get(k) for k in ('LANG','LC_ALL','LC_COLLATE','LC_CTYPE')},'fixture':fixture}
        try:
            t=open(s.file,encoding='utf-8').read();j=json.loads(t.replace('@TEMPDIR@',s.temp) if s.temp else t)
            if j['meta']==s.meta: s.old=dict(j['answers'])
        except (OSError,ValueError,KeyError,TypeError): pass  # none yet, or damaged: made again
    def __contains__(s,key): return key in s.old
    def check(s,key,live,ours,differ,keep=True):
        """What `differ(theirs, ours)` says: nothing when they are the same."""
        hit=keep and key in s.old
        a=s.old[key] if hit else live()
        b=ours();r=differ(a,b)
        if r and hit:
            a=live();r=differ(a,b)
            if not r: s.stale.append(key)
        with s.l:
            s.n[hit]+=1
            if s.file and keep and not s.skip(key,a): s.new[key]=a
        return r
    def done(s):
        """Keeps the answers. Returns what to print about them."""
        for k in s.stale[:10]: print('stale baseline, the real one agrees with us:',ascii(k)[:200])
        if s.file and any(s.old.get(k,s)!=a for k,a in s.new.items()):
            tmp=f'{s.file}.{os.getpid()}.tmp';t=json.dumps({'meta':s.meta,'answers':{**s.old,**s.new}})
            try:
                os.makedirs(os.path.dirname(s.file),exist_ok=True)
                with open(tmp,'w',encoding='utf-8') as f: f.write(t.replace(s.temp,'@TEMPDIR@') if s.temp else t)
                os.replace(tmp,s.file)
            except OSError as e: print('baselines not kept:',e)
        return f'(cached baselines: {s.n[1]}, live: {s.n[0]}, stale: {len(s.stale)})' if s.old else '(live Bash)'
