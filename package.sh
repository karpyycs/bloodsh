#!/bin/sh
# Builds dist/bloodsh-<version>-windows-x64.zip. BLOOD_SRC is a checkout of Blood v0.0.21, for rg.
set -e
sh build.sh
if [ ! -f tools/rg.exe ]; then
  mkdir -p tools
  out=$(cygpath -m "$PWD/tools/rg.exe")
  (cd "${BLOOD_SRC:?set BLOOD_SRC to a Blood checkout}" && blood build bgrep.main -o "$out")
fi
python tests/e2e.py &
e2e=$!
python tests/grep_same.py
wait $e2e
v=$(./bloodsh.exe --version | cut -d' ' -f2)
d=dist/bloodsh-$v
rm -rf "$d"
mkdir -p "$d/tools"
cp -r bloodsh.exe install.ps1 LICENSE agent "$d/"
cp tools/rg.exe tools/RG-LICENSE.txt "$d/tools/"
powershell -NoProfile -Command "Compress-Archive -Force '$d\\*' 'dist\\bloodsh-$v-windows-x64.zip'"
ls -la dist
