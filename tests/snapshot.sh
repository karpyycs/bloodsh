# Snapshot file
# Unset all aliases to avoid conflicts with functions
unalias -a 2>/dev/null || true
shopt -s expand_aliases
# Check for rg availability
if ! 'hash' rg 2>/dev/null && ! 'typeset' -f rg >/dev/null 2>&1; then
  function rg {
  if [[ -x 'C:\nope\claude.exe' ]]; then
  ARGV0=rg 'C:\nope\claude.exe' ${1+"$@"}
  elif [[ -x /c/nope/claude.exe ]]; then
  ARGV0=rg /c/nope/claude.exe ${1+"$@"}
  else command rg ${1+"$@"}; fi
}
fi
# Shadow pkill to refuse patterns matching the CLI process
unalias pkill 2>/dev/null || true
function pkill {
  if [ -n "${CLAUDE_PID:-}" ] && [ -r "/proc/${CLAUDE_PID}/comm" ]; then
    local _cc_skip="" _cc_a
    local -a _cc_probe=()
    for _cc_a in ${1+"$@"}; do
      if [ -n "$_cc_skip" ]; then _cc_skip=""; continue; fi
      case "$_cc_a" in
        -g|-G) _cc_skip=1 ;;
        *) _cc_probe+=("$_cc_a") ;;
      esac
    done
    if command pgrep ${_cc_probe[@]+"${_cc_probe[@]}"} 2>/dev/null | command grep -qx "${CLAUDE_PID}"; then
      printf 'refused %s\n' "${CLAUDE_PID}" >&2
      return 1
    fi
  fi
  command pkill ${1+"$@"}
}
