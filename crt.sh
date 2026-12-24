# Sourced by the builds. VCRUNTIME140.dll is missing on a freshly installed Windows, and Blood always
# links it. This puts the static runtime in front of it, under the same names. The rest of the C
# library is part of Windows.
vs=$("$(cygpath -u 'C:\Program Files (x86)')/Microsoft Visual Studio/Installer/vswhere.exe" -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | tr -d '\r')
vc=$(ls -d "$(cygpath -u "$vs")"/VC/Tools/MSVC/*/lib/x64 | sort -V | tail -1)
kit=$(ls -d "$(cygpath -u 'C:\Program Files (x86)')/Windows Kits/10/Lib"/10.* | sort -V | tail -1)
[ -f "$vc/libcmt.lib" ] && [ -f "$kit/ucrt/x64/ucrt.lib" ] || { echo "Can't find the Visual Studio C++ libraries"; exit 1; }
crt=$PWD/.blood/crt
mkdir -p "$crt"
cp "$vc/libcmt.lib" "$crt/msvcrt.lib"
cp "$vc/libvcruntime.lib" "$crt/vcruntime.lib"
cp "$kit/ucrt/x64/ucrt.lib" "$crt/libucrt.lib"
export LIB="$(cygpath -w "$crt");$(cygpath -w "$vc");$(cygpath -w "$kit/ucrt/x64");$(cygpath -w "$kit/um/x64")"
