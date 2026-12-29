"""Sees every Bash that starts below the processes in `below`, for the tests of `--strict-nobash`."""
import ctypes,os,threading,time
from ctypes import wintypes as w
class E(ctypes.Structure): _fields_=[('size',w.DWORD),('u',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),('m',w.DWORD),('t',w.DWORD),('ppid',w.DWORD),('pri',w.LONG),('f',w.DWORD),('name',w.WCHAR*260)]
K=ctypes.WinDLL('kernel32'); K.CreateToolhelp32Snapshot.restype=w.HANDLE; K.Process32FirstW.argtypes=K.Process32NextW.argtypes=[w.HANDLE,ctypes.POINTER(E)]; K.CloseHandle.argtypes=[w.HANDLE]; K.OpenProcess.restype=w.HANDLE; K.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,w.LPVOID]; K.GetProcessTimes.argtypes=[w.HANDLE,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p]
def snap():
    h=K.CreateToolhelp32Snapshot(2,0); e=E(size=ctypes.sizeof(E)); r={}; ok=K.Process32FirstW(h,ctypes.byref(e))
    while ok: r[e.pid]=(e.ppid,e.name.lower()); ok=K.Process32NextW(h,ctypes.byref(e))
    K.CloseHandle(h); return r
def path(pid):
    h=K.OpenProcess(0x1000,False,pid); b=ctypes.create_unicode_buffer(600); n=w.DWORD(600)
    if not h: return '?'
    ok=K.QueryFullProcessImageNameW(h,0,b,ctypes.byref(n)); K.CloseHandle(h); return b.value.lower() if ok else '?'
def born(pid):
    """Creation time of `pid`, or 0 when it cannot be asked. Windows reuses PIDs, so a parent number alone proves nothing: a reused PID was born after the child that supposedly has it for a parent."""
    h=K.OpenProcess(0x1000,False,pid)
    if not h: return 0
    ct=ctypes.c_uint64(); ok=K.GetProcessTimes(h,ctypes.byref(ct),ctypes.byref(ctypes.c_uint64()),ctypes.byref(ctypes.c_uint64()),ctypes.byref(ctypes.c_uint64())); K.CloseHandle(h)
    return ct.value if ok else 0
class Watch:
    def __init__(s,*below): s.below=set(below)
    def birth(s,pid):
        """Creation time of `pid`, remembered. 0 is not remembered, so a later ask may still learn it."""
        if pid in s.born: return s.born[pid]
        t=born(pid)
        if t: s.born[pid]=t
        return t
    def __enter__(s):
        s.seen={}; s.born={p:born(p) for p in s.below}; s.all={p:(pp,n,s.birth(p)) for p,(pp,n) in snap().items()}; s.go=True; s.last=set(s.all); s.n=0; s.t=threading.Thread(target=s.loop); s.t.start(); return s
    def loop(s):
        while s.go:
            now=snap(); s.n+=1
            for p,(pp,n) in now.items():
                if (s.all.get(p) or ())[:2]==(pp,n) and p in s.last: continue
                t=born(p); s.all[p]=(pp,n,t)
                if t: s.born[p]=t
                elif p in s.born: del s.born[p]
                if n in('bash.exe','sh.exe'):
                    f=path(p)
                    # Our own copy may be called bash.exe too.
                    if os.path.exists(os.path.join(os.path.dirname(os.path.dirname(f)),'bloodsh.exe')): continue
                    # Up the parents, but one born after its child is a reused PID, not a parent: stop there.
                    q=pp; up=[]; cur=t
                    while len(up)<8:
                        if q in s.all:
                            qt=s.all[q][2]
                            if cur and qt and qt>cur: break
                            up.append(q)
                            if qt: cur=qt
                            q=s.all[q][0]; continue
                        if q in s.below and not (cur and s.birth(q) and s.birth(q)>cur): up.append(q)
                        break
                    hit=[b for b in up if b in s.below]
                    if hit and all(not (t and s.birth(b) and s.birth(b)>t) for b in hit): s.seen[p]=(f,up)
            s.last=set(now); time.sleep(.002)
    def __exit__(s,*a): s.go=False; s.t.join()
