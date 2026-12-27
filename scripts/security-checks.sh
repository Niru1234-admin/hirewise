#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
report=test-results/security
mkdir -p "$report"

case "${1:-}" in
    python-dependencies)
        python -m pip_audit -r backend/requirements.txt --progress-spinner off \
            --desc off --format json --output "$report/python-dependencies.json"
        ;;
    python-source)
        python -m bandit -r backend -x backend/.venv -ll -ii \
            --format json --output "$report/python-source.json"
        ;;
    npm-dependencies)
        (cd frontend && npm audit --audit-level=low --json) > "$report/npm-dependencies.json"
        ;;
    secrets)
        gitleaks git --redact=100 --no-banner \
            --report-format json --report-path "$report/git-secrets.json" .
        ;;
    *)
        printf '%s\n' "Usage: bash scripts/security-checks.sh {python-dependencies|python-source|npm-dependencies|secrets}" >&2
        exit 2
        ;;
esac
