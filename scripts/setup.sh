#!/usr/bin/env bash
# One-step AquaSense setup for macOS or Linux.
#   bash scripts/setup.sh          # install everything and run the tests
#   bash scripts/setup.sh --run    # same, then start the app at http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")/.."

# scikit-learn 1.6.1 (needed to load the oxygen model) has wheels for Python 3.10-3.13
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)'; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Need Python 3.10 to 3.13. Install it from https://www.python.org/downloads/ (or: brew install python@3.12) and run this again." >&2
  exit 1
fi
echo "==> Using $("$PY" --version)"

if [ -d .venv ] && ! .venv/bin/python -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)' 2>/dev/null; then
  echo "==> Existing .venv uses an unsupported Python; recreating it"
  rm -rf .venv
fi
[ -d .venv ] || "$PY" -m venv .venv

echo "==> Installing packages (FastAPI, uvicorn, scikit-learn 1.6.1, pandas, joblib)"
.venv/bin/python -m pip install --upgrade --quiet pip
.venv/bin/python -m pip install --quiet -r requirements.txt

echo "==> Running the tests"
.venv/bin/python -m unittest discover -s tests

echo "==> Checking the oxygen model"
.venv/bin/python -c "from aquasense import oxygen; i = oxygen.info(); print('Oxygen model:', 'loaded' if i['available'] else 'NOT loaded: ' + str(i['reason']))"

echo
echo "Setup done. Start the app with:  make run   (or: .venv/bin/uvicorn aquasense.api.app:app --reload)"
echo "Then open http://127.0.0.1:8000"

if [ "${1:-}" = "--run" ]; then
  exec .venv/bin/uvicorn aquasense.api.app:app --host 127.0.0.1 --port 8000
fi
