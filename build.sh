#!/bin/sh
# Builds bloodsh.exe. Needs Blood 0.0.21, LLVM and the Visual Studio C++ Build Tools.
set -e
. ./crt.sh
blood check
rm -f bloodsh.exe
blood build bloodsh.main -o bloodsh.exe
