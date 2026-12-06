#!/usr/bin/env bash
# Pre-commit guard. Scans staged files for denylisted terms, secrets, big files.
# The denylist lives in .denylist.local (git-ignored) so the terms never enter the repo.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
cd "$root"
fail=0

mapfile -t files < <(git diff --cached --name-only --diff-filter=ACMR)
[ ${#files[@]} -eq 0 ] && exit 0

# 1. Denylist terms in staged content and file names
if [ -f .denylist.local ]; then
  terms=$(grep -vE '^\s*(#|$)' .denylist.local || true)
  if [ -n "$terms" ]; then
    pattern=$(printf '%s\n' "$terms" | paste -sd'|')
    for f in "${files[@]}"; do
      if printf '%s' "$f" | grep -qiE "$pattern"; then
        echo "guard: denylisted term in file name: $f"; fail=1
      fi
      if git show ":$f" | grep -qiE "$pattern"; then
        echo "guard: denylisted term in content of $f (line numbers below, terms not echoed)"
        git show ":$f" | grep -niE "$pattern" | cut -d: -f1 | head -5 | sed 's/^/  line /'
        fail=1
      fi
    done
  fi
else
  echo "guard: .denylist.local missing; create it before committing"; fail=1
fi

# 2. Secret scan on staged changes
if command -v gitleaks >/dev/null; then
  gitleaks protect --staged --redact --no-banner -c .gitleaks.toml >/dev/null 2>&1 || {
    echo "guard: gitleaks found a possible secret. Run: gitleaks protect --staged --redact -v"; fail=1; }
else
  echo "guard: gitleaks not installed"; fail=1
fi

# 3. Large files
for f in "${files[@]}"; do
  size=$(git cat-file -s ":$f")
  if [ "$size" -gt 1500000 ]; then echo "guard: $f is over 1.5 MB"; fail=1; fi
done

# 4. Files that should never be tracked
for f in "${files[@]}"; do
  case "$f" in
    PRIVATE-NOTES.md|PRIVATE-*|.env|.env.*|*.pem|*.key|*.p12|*.pfx|*.duckdb|*.sqlite|*.parquet|audit.log|logs/*)
      [ "$f" = ".env.example" ] || { echo "guard: $f must not be committed"; fail=1; } ;;
  esac
done
exit $fail
