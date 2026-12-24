import subprocess,json,threading,time,queue,os
ENV={'BLOOD_THREADS':'16','BLOODSH_STATS':'off'}  # the first is what the installer puts in the app's config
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
