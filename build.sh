#!/bin/sh
# Builds bloodsh.exe and bloodsh-sh.exe. Needs Blood 0.0.26, LLVM and the Visual Studio C++ Build Tools.
set -e
. ./crt.sh
blood pkg fetch
blood check
rm -f bloodsh.exe bloodsh-sh.exe
blood build bloodsh.main -o bloodsh.exe
clang -O2 -Wall -Wextra -D_CRT_SECURE_NO_WARNINGS -DBLOODSH_SH sh.c wire.c -o bloodsh-sh.exe -ladvapi32
