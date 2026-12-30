#!/usr/bin/env python3
"""Writes the three Winget v1.6 manifests for karpyycs.bloodsh.

Usage: python packaging/winget.py <version> <setup_exe_sha256> [outdir]

The manifests point at bloodsh-setup.exe from the matching GitHub release,
installed as an exe (user scope) running silently with --install. Write them
into a folder, then check with `winget validate` and send a PR to
microsoft/winget-pkgs (or feed them to wingetcreate).
"""
import os
import sys

DOWNLOAD = "https://github.com/karpyycs/bloodsh/releases/download/v{version}/bloodsh-setup.exe"


def manifests(version, sha256):
    url = DOWNLOAD.format(version=version)
    version_yaml = f"""# yaml-language-server: $schema=https://aka.ms/winget-manifest.version.1.6.0.schema.json
PackageIdentifier: karpyycs.bloodsh
PackageVersion: {version}
DefaultLocale: en-US
ManifestType: version
ManifestVersion: 1.6.0
"""
    installer_yaml = f"""# yaml-language-server: $schema=https://aka.ms/winget-manifest.installer.1.6.0.schema.json
PackageIdentifier: karpyycs.bloodsh
PackageVersion: {version}
MinimumOSVersion: 10.0.0.0
InstallerType: exe
Scope: user
Installers:
  - Architecture: x64
    InstallerUrl: {url}
    InstallerSha256: {sha256}
    InstallerSwitches:
      Silent: --install
      SilentWithProgress: --install
ManifestType: installer
ManifestVersion: 1.6.0
"""
    locale_yaml = f"""# yaml-language-server: $schema=https://aka.ms/winget-manifest.locale.1.6.0.schema.json
PackageIdentifier: karpyycs.bloodsh
PackageVersion: {version}
PackageLocale: en-US
PackageName: bloodsh
Publisher: karpyycs
PublisherUrl: https://github.com/karpyycs
Moniker: bloodsh
License: MIT
LicenseUrl: https://github.com/karpyycs/bloodsh/blob/main/LICENSE
ShortDescription: A small, fast shell for AI coding agents on Windows
Description: |
  bloodsh is a fast Windows shell and MCP server for AI coding agents. It
  handles common shell commands, pipes, loops, arrays, regex, and searches
  natively without spawning slow Git Bash processes on Windows, and its
  bloodsh-sh.exe stands in for bash.exe in apps that take a shell.
Tags:
  - shell
  - bash
  - mcp
  - ai
  - windows
ManifestType: defaultLocale
ManifestVersion: 1.6.0
"""
    return {
        "karpyycs.bloodsh.yaml": version_yaml,
        "karpyycs.bloodsh.installer.yaml": installer_yaml,
        "karpyycs.bloodsh.locale.en-US.yaml": locale_yaml,
    }


def main(argv):
    if len(argv) not in (3, 4):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        print("usage: python packaging/winget.py <version> <setup_exe_sha256> [outdir]", file=sys.stderr)
        return 2
    version = argv[1][1:] if argv[1].startswith(("v", "V")) else argv[1]
    sha256 = argv[2].strip()
    if sha256[:2].lower() == "0x":
        sha256 = sha256[2:]
    sha256 = sha256.upper()
    if len(sha256) != 64 or any(c not in "0123456789ABCDEF" for c in sha256):
        print(f"not a SHA-256 hex digest: {argv[2]}", file=sys.stderr)
        return 2
    if not version or any(c.isspace() for c in version):
        print(f"not a version: {argv[1]}", file=sys.stderr)
        return 2
    outdir = argv[3] if len(argv) == 4 else "."
    os.makedirs(outdir, exist_ok=True)
    for name, text in manifests(version, sha256).items():
        path = os.path.join(outdir, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
