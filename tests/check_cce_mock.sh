#!/usr/bin/env bash
# Run with Bash and Python 3. All kubectl/curl calls are replaced by local stubs.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON_BIN:-$(command -v python3)}"
temp_root="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
sandbox="$(mktemp -d "$temp_root/medpal-cce.XXXXXXXX")"
sandbox="$(cd "$sandbox" && pwd -P)"
case "$sandbox" in
  "$temp_root"/medpal-cce.*) ;;
  *) printf '%s\n' 'Unexpected temporary directory' >&2; exit 1 ;;
esac
trap 'rm -rf -- "$sandbox"' EXIT
mock="$sandbox/bin"
mkdir -p "$mock"
for cmd in dirname date mkdir tee wc awk cat; do
  printf '#!/bin/bash\nexec "%s" "$@"\n' "$(command -v "$cmd")" > "$mock/$cmd"
  chmod +x "$mock/$cmd"
done
cat >"$mock/kubectl" <<'STUB'
#!/bin/bash
printf '%s\n' 'medpal-api 1/1 Running 0 2m'
STUB
cat >"$mock/curl" <<'STUB'
#!/bin/bash
while (( $# > 1 )); do
  if [[ "$1" == -o ]]; then
    printf '%s\n' "$MOCK_HEALTH" >"$2"
    exit
  fi
  shift
done
exit 2
STUB
chmod +x "$mock/kubectl" "$mock/curl"

run_case() {
  local name="$1" expected="$2" health="$3" sandbox_case="$sandbox/$1"
  local result=0
  mkdir -p "$sandbox_case/scripts"
  cp "$root/scripts/check_cce.sh" "$sandbox_case/scripts/"
  PATH="$mock" ELB=198.51.100.1 MOCK_HEALTH="$health" PYTHONOPTIMIZE=1 \
    "$BASH" "$sandbox_case/scripts/check_cce.sh" >"$sandbox_case/run.log" 2>&1 || result=$?
  if [[ "$result" != "$expected" ]]; then
    cat "$sandbox_case/run.log"
    printf 'FAIL %s: expected %s, got %s\n' "$name" "$expected" "$result" >&2
    return 1
  fi
  local -a summaries=()
  shopt -s nullglob
  summaries=("$sandbox_case"/docs/evidence/*/summary.md)
  if [[ "$expected" == 0 ]]; then
    grep -q 'CCE READY' "$sandbox_case/run.log"
    [[ "${#summaries[@]}" == 1 ]]
  else
    if grep -q 'CCE READY' "$sandbox_case/run.log" || [[ "${#summaries[@]}" != 0 ]]; then
      printf 'FAIL %s: failed request recorded as ready\n' "$name" >&2
      return 1
    fi
  fi
  printf 'PASS %s\n' "$name"
}

run_case missing-python 1 '{"ok":true,"storage":"gaussdb"}'
cat >"$mock/python3" <<'STUB'
#!/bin/bash
exec "$MOCK_PYTHON_BIN" "$@"
STUB
chmod +x "$mock/python3"
export MOCK_PYTHON_BIN="$python_bin"
run_case invalid-json 1 'invalid'
run_case false-health 1 '{"ok":false,"storage":"gaussdb"}'
run_case string-health 1 '{"ok":"true","storage":"gaussdb"}'
run_case sqlite 1 '{"ok":true,"storage":"sqlite"}'
run_case ready 0 '{"ok":true,"storage":"gaussdb"}'
