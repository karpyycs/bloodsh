"""Puts what bloodsh-setup.exe installs at its end: pack.py SETUP_EXE VERSION NAME=FILE...
The logos beside this go in as plain pixels."""
import glob, gzip, os, struct, sys, zlib
def pixels(p):
    """A 64x64 RGBA PNG whose rows are stored as they are."""
    d, i, z = open(p, 'rb').read(), 8, b''
    while i < len(d):
        n, kind = struct.unpack('>I4s', d[i:i + 8])
        if kind == b'IHDR': assert d[i + 8:i + 21] == struct.pack('>IIBBBBB', 64, 64, 8, 6, 0, 0, 0), p
        if kind == b'IDAT': z += d[i + 8:i + 8 + n]
        i += 12 + n
    raw = zlib.decompress(z)
    assert not any(raw[::257]), p
    return b''.join(raw[k + 1:k + 257] for k in range(0, len(raw), 257))
exe, version, *files = sys.argv[1:]
parts = [('version', version.encode())] + [(n, open(f, 'rb').read()) for n, f in (x.split('=', 1) for x in files)]
parts += [('logo/' + os.path.basename(p)[:-4], pixels(p)) for p in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logos', '*.png')))]
names = ''.join(f'{len(b)} {n}\n' for n, b in parts).encode()
# The payload is one gzip member (the installer's BLOODSH2 trailer says how long it is): setup.exe
# carries 40+ MB of executables, and gzip takes that to roughly half.
blob = gzip.compress(b''.join(b for _, b in parts), compresslevel=6, mtime=0)
with open(exe, 'ab') as f:
    f.write(blob)
    f.write(names + b'%016d' % len(names) + b'%016d' % len(blob) + b'BLOODSH2')
