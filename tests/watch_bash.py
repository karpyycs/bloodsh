"""Sees every Bash that starts below the processes in `below`, for the tests of `--strict-nobash`."""
import ctypes,os,threading,time
from ctypes import wintypes as w
class E(ctypes.Structure): _fields_=[('size',w.DWORD),('u',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),('m',w.DWORD),('t',w.DWORD),('ppid',w.DWORD),('pri',w.LONG),('f',w.DWORD),('name',w.WCHAR*260)]
K=ctypes.WinDLL('kernel32'); K.CreateToolhelp32Snapshot.restype=w.HANDLE; K.Process32FirstW.argtypes=K.Process32NextW.argtypes=[w.HANDLE,ctypes.POINTER(E)]; K.CloseHandle.argtypes=[w.HANDLE]; K.OpenProcess.restype=w.HANDLE; K.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,w.LPVOID]
def snap():
    h=K.CreateToolhelp32Snapshot(2,0); e=E(size=ctypes.sizeof(E)); r={}; ok=K.Process32FirstW(h,ctypes.byref(e))
    while ok: r[e.pid]=(e.ppid,e.name.lower()); ok=K.Process32NextW(h,ctypes.byref(e))
    K.CloseHandle(h); return r
def path(pid):
    h=K.OpenProcess(0x1000,False,pid); b=ctypes.create_unicode_buffer(600); n=w.DWORD(600)
    if not h: return '?'
    ok=K.QueryFullProcessImageNameW(h,0,b,ctypes.byref(n)); K.CloseHandle(h); return b.value.lower() if ok else '?'
class Watch:
    def __init__(s,*below): s.below=set(below)
    def __enter__(s):
        s.seen={}; s.all=dict(snap()); s.go=True; s.last=set(s.all); s.n=0; s.t=threading.Thread(target=s.loop); s.t.start(); return s
    def loop(s):
        while s.go:
            now=snap(); s.n+=1; old=s.last
            for p,(pp,n) in now.items():
                if s.all.get(p)==(pp,n) and p in s.last: continue
                s.all[p]=(pp,n)
                if n in('bash.exe','sh.exe'):
                    f=path(p)
                    # Our own copy may be called bash.exe too.
                    if os.path.exists(os.path.join(os.path.dirname(os.path.dirname(f)),'bloodsh.exe')): continue
                    q=pp; up=[]
                    while q in s.all and len(up)<8: up.append(q); q=s.all[q][0]
                    if s.below&{*up,q}: s.seen[p]=(f,up)
            s.last=set(now); time.sleep(.002)
    def __exit__(s,*a): s.go=False; s.t.join()
