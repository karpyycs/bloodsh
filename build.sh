#!/bin/sh
# Builds bloodsh.exe. Needs Blood 0.0.21, LLVM and the Visual Studio C++ Build Tools.
set -e
blood check
blood build bloodsh.main -o bloodsh.exe
