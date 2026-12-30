#!/bin/sh
# Builds dist/bloodsh-setup.exe and dist/bloodsh-<version>-windows-x64.zip. BLOOD_SRC is a checkout of Blood at BLOOD_COMMIT (see .github/workflows/release.yml), for the bundled tools.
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
# Each entry is the app folder, its entry, and the name it ships under.
bloody_tools="bgrep:bgrep.main:rg bawk2:bawk2.main:awk bjq:bjq.main:jq bsed:bsed.main:bloody/sed bdiff:bdiff.main:bloody/diff bwc:bwc.main:bloody/wc bdu:bdu.main:bloody/du bfd:bfd.main:bloody/fd bbat:bbat.main:bloody/bat bcsv:bcsv.main:bloody/bcsv btoml:btoml.main:bloody/btoml bsqlite:bsqlitecli.main:bloody/sqlite3 blood-sd:blood_sd.main:bloody/sd blood-loc:blood_loc.main:bloody/loc bfzf:bfzf.main:bloody/fzf bmd:bmd.main:bloody/bmd bbench:bbench.main:bloody/bbench bproto:bproto.main:bloody/bproto bpm:bpm.main:bloody/bpm bhash:bhash.main:bloody/bhash bsort:bsort.main:bloody/sort"
for t in $bloody_tools; do
  entry=${t#*:}; entry=${entry%%:*}
  out=$(cygpath -m "$PWD/tools/${t##*:}.exe")
  [ -f "$out" ] || (cd "${BLOOD_SRC:?set BLOOD_SRC to a Blood checkout}/apps/${t%%:*}" && blood build $entry -o "$out")
done
rm -f bloodsh-setup.exe
# A new PC has none of the window library yet.
(cd setup && blood pkg fetch && blood build setup.main -o ../bloodsh-setup.exe)
v=$(./bloodsh.exe --version | cut -d' ' -f2)
for f in bloodsh.exe bloodsh-setup.exe bloodsh-sh.exe $(for t in $bloody_tools; do echo "tools/${t##*:}.exe"; done); do
  if grep -qai vcruntime140 $f; then echo "$f needs a DLL that a new Windows does not have"; exit 1; fi
done
files="bloodsh.exe bloodsh-sh.exe $(for t in $bloody_tools; do echo "tools/${t##*:}.exe"; done) tools/BLOOD-LICENSE.txt tools/BLOOD-THIRD-PARTY-NOTICES.md tools/UNICODE-LICENSE.txt agent/rule.md agent/skill/SKILL.md"
python setup/pack.py bloodsh-setup.exe "$v" LICENSE.txt=LICENSE $(for f in $files; do echo $f=$f; done) dsh/index.js=agent/dsh/index.js dsh/package.json=agent/dsh/package.json
if command -v node >/dev/null; then node --test tests/dsh.mjs; else echo "no node: DSH's plugin is not tested"; fi
# Waits for all that was started, then fails if one of them did.
all_done() { bad=0; for p in $pids; do wait $p || bad=1; done; pids=; [ $bad = 0 ]; }
pids=
# These measure time, and mostly wait themselves: together, but not beside those that fill the PC.
python tests/setup.py & pids="$pids $!"
python tests/e2e.py & pids="$pids $!"
python tests/sandbox.py & pids="$pids $!"
python tests/shell_shim.py life stdin command_lines with_mcp & pids="$pids $!"
all_done
python tests/shell_shim.py natively & pids="$pids $!"
python tests/shell_shim.py variables & pids="$pids $!"
python tests/shell_shim.py sudden_end & pids="$pids $!"
python tests/shell_shim.py not life stdin command_lines with_mcp natively variables sudden_end & pids="$pids $!"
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
mkdir -p "$d/tools/bloody" "$d/sh"
cp bloodsh-setup.exe dist/
cp -r bloodsh.exe bloodsh-sh.exe LICENSE agent "$d/"
# The same program under the only name some apps take.
cp bloodsh-sh.exe "$d/sh/bash.exe"
# DSH's plugin looks for that one beside its own folder.
mv "$d/agent/dsh" "$d/dsh"
for t in $bloody_tools; do cp "tools/${t##*:}.exe" "$d/tools/${t##*:}.exe"; done
cp tools/BLOOD-LICENSE.txt tools/BLOOD-THIRD-PARTY-NOTICES.md tools/UNICODE-LICENSE.txt "$d/tools/"
powershell -NoProfile -Command "Compress-Archive -Force '$d\\*' 'dist\\bloodsh-$v-windows-x64.zip'"
ls -la dist
