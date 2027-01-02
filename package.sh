#!/bin/sh
# Builds dist/bloodsh-setup.exe, dist/bloodsh-<version>-windows-x64.zip (the core: bloodsh.exe,
# bloodsh-sh.exe and tools/rg.exe, awk.exe, jq.exe) and dist/bloodsh-bloody-<version>-windows-x64.zip
# (the experimental tools/bloody/*.exe, flat at its root, for `bloodsh --bloody-install`).
# BLOOD_SRC is a checkout of Blood at BLOOD_COMMIT (see .github/workflows/release.yml), for the bundled tools.
set -e
. ./crt.sh
sh build.sh
rm -f bloodsh-setup.exe dist/bloodsh-setup.exe dist/*.zip
blood test
mkdir -p tools/bloody
# Our awk loops over arrays in GNU awk's order when asked to: tools/awk.patch.
patch=$PWD/tools/awk.patch
[ -f tools/awk.exe ] || (cd "${BLOOD_SRC:?set BLOOD_SRC to a Blood checkout}" && { git apply --reverse --check "$patch" 2>/dev/null || git apply "$patch"; })
# Every Blood app that builds on Windows, beside bloodsh.exe in tools/: `jq` is always there at the
# end of PATH, and the rest are what --bloody prefers. bsort ships as `bloody/sort.exe`: in --bloody
# mode the write path starts it as a Windows program of ours (of_bloody), with words as written.
# bterm (a terminal), bdev and blood-tools are not PATH tools.
# Each entry is the app folder, its entry, and the name it ships under: see tools/manifest.txt, so that
# editing this script never invalidates the cached tools, and one new entry builds only that one tool.
bloody_tools=$(cat tools/manifest.txt)
missing=
for t in $bloody_tools; do
  [ -f "$(cygpath -m "$PWD/tools/${t##*:}.exe")" ] || missing="$missing $t"
done
# Missing tools build four at a time: they are small, and the PC is not fought over.
pids=; n=0
for t in $missing; do
  entry=${t#*:}; entry=${entry%%:*}
  out=$(cygpath -m "$PWD/tools/${t##*:}.exe")
  (cd "${BLOOD_SRC:?set BLOOD_SRC to a Blood checkout}/apps/${t%%:*}" && blood build $entry -o "$out") &
  pids="$pids $!"; n=$((n + 1))
  if [ $n -ge 4 ]; then for p in $pids; do wait $p || exit 1; done; pids=; n=0; fi
done
for p in $pids; do wait $p || exit 1; done
rm -f bloodsh-setup.exe
# A new PC has none of the window library yet.
(cd setup && blood pkg fetch && blood build setup.main -o ../bloodsh-setup.exe)
v=$(./bloodsh.exe --version | cut -d' ' -f2)
# The manifest's outputs split in two: the core three (no slash: rg, awk, jq) ship in the installer
# and the core zip; the bloody/* ones ship only in the bloody zip, fetched on demand. Every tool is
# still built and checked below, so the check here covers every exe in both zips.
core_tools=; bloody_names=
for t in $bloody_tools; do
  case ${t##*:} in */*) bloody_names="$bloody_names ${t##*:}";; *) core_tools="$core_tools ${t##*:}";; esac
done
for f in bloodsh.exe bloodsh-setup.exe bloodsh-sh.exe $(for t in $bloody_tools; do echo "tools/${t##*:}.exe"; done); do
  if grep -qai vcruntime140 $f; then echo "$f needs a DLL that a new Windows does not have"; exit 1; fi
done
files="bloodsh.exe bloodsh-sh.exe $(for t in $core_tools; do echo "tools/$t.exe"; done) tools/BLOOD-LICENSE.txt tools/BLOOD-THIRD-PARTY-NOTICES.md tools/UNICODE-LICENSE.txt agent/rule.md agent/skill/SKILL.md"
python setup/pack.py bloodsh-setup.exe "$v" LICENSE.txt=LICENSE $(for f in $files; do echo $f=$f; done) dsh/index.js=agent/dsh/index.js dsh/package.json=agent/dsh/package.json opencode/plugin.js=agent/opencode/plugin.js
if command -v node >/dev/null; then node --test tests/dsh.mjs && node --test tests/opencode.mjs; else echo "no node: the JS plugins are not tested"; fi
# Waits for all that was started, then fails if one of them did.
all_done() { bad=0; for p in $pids; do wait $p || bad=1; done; pids=; [ $bad = 0 ]; }
pids=
# These measure time, and mostly wait themselves: together, but not beside those that fill the PC.
python tests/setup.py & pids="$pids $!"
python tests/e2e.py & pids="$pids $!"
python tests/sandbox.py & pids="$pids $!"
python tests/shell_shim.py life stdin command_lines with_mcp & pids="$pids $!"
all_done
# The rest of the shell tests in four shards of about the same length (timed locally): natively alone,
# variables with git_in, the middleweight parts, and the quick ones with sudden_end.
python tests/shell_shim.py natively & pids="$pids $!"
python tests/shell_shim.py variables git_in & pids="$pids $!"
python tests/shell_shim.py strict answers inner quotes order & pids="$pids $!"
python tests/shell_shim.py sudden_end own_rg allowed refused bloody win_argv diffs archives jq_in scripts claude & pids="$pids $!"
all_done
# Each part starts thousands of programs: together they fill the PC, one after another they take minutes.
python tests/direct.py & pids="$pids $!"
python tests/args.py & pids="$pids $!"
python tests/grep_same.py & pids="$pids $!"
python tests/grep_big.py & pids="$pids $!"
python tests/changed.py & pids="$pids $!"
python tests/write_same.py & pids="$pids $!"
python tests/awk_same.py & pids="$pids $!"
for part in 0 1 2; do PART=$part python tests/quick_same.py & pids="$pids $!"; done
all_done
d=dist/bloodsh-$v
rm -rf "$d"
mkdir -p "$d/tools" "$d/sh"
cp bloodsh-setup.exe dist/
cp -r bloodsh.exe bloodsh-sh.exe LICENSE agent "$d/"
# The same program under the only name some apps take.
cp bloodsh-sh.exe "$d/sh/bash.exe"
# DSH's plugin looks for that one beside its own folder.
mv "$d/agent/dsh" "$d/dsh"
for t in $core_tools; do cp "tools/$t.exe" "$d/tools/$t.exe"; done
cp tools/BLOOD-LICENSE.txt tools/BLOOD-THIRD-PARTY-NOTICES.md tools/UNICODE-LICENSE.txt "$d/tools/"
# Progress off: with no console, Write-Progress can fail the archive quietly while PowerShell still exits 0.
powershell -NoProfile -Command "\$ProgressPreference='SilentlyContinue'; Compress-Archive -Force '$d\\*' 'dist\\bloodsh-$v-windows-x64.zip'"
[ -f "dist/bloodsh-$v-windows-x64.zip" ] || { echo "the core zip was not created"; exit 1; }
# The bloody pack: flat <name>.exe at the zip root (plus its licenses), unpacked straight into
# tools\bloody by `bloodsh --bloody-install`. An update through the core installer leaves an
# installed tools\bloody alone: put_files only writes what the pack carries (see setup/install.blood).
bd=dist/bloodsh-bloody-$v
rm -rf "$bd"
mkdir -p "$bd"
for t in $bloody_names; do cp "tools/$t.exe" "$bd/"; done
cp tools/BLOOD-LICENSE.txt tools/BLOOD-THIRD-PARTY-NOTICES.md "$bd/"
powershell -NoProfile -Command "\$ProgressPreference='SilentlyContinue'; Compress-Archive -Force '$bd\\*' 'dist\\bloodsh-bloody-$v-windows-x64.zip'"
[ -f "dist/bloodsh-bloody-$v-windows-x64.zip" ] || { echo "the bloody zip was not created"; exit 1; }
rm -rf "$bd"
ls -la dist
