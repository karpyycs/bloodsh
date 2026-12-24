"""Puts what bloodsh-setup.exe installs at its end: pack.py SETUP_EXE VERSION NAME=FILE..."""
import sys
exe, version, *files = sys.argv[1:]
parts = [('version', version.encode())] + [(n, open(f, 'rb').read()) for n, f in (x.split('=', 1) for x in files)]
names = ''.join(f'{len(b)} {n}\n' for n, b in parts).encode()
with open(exe, 'ab') as f:
    for _, b in parts: f.write(b)
    f.write(names + b'%016d' % len(names) + b'BLOODSH1')
