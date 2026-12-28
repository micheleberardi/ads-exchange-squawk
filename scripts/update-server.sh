#!/bin/sh
# Update Squawk Radar on the server. Run it there, from anywhere:
#
#   sh scripts/update-server.sh           # download and test the new version, change nothing
#   sh scripts/update-server.sh --apply   # the same, then switch to it
#
# The new version is tested in a temporary folder first; if anything fails, the running
# version stays as it is. It never publishes and never edits cron or .env.
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
BRANCH=${BRANCH:-main}
PYTHON=${PYTHON:-$ROOT/.venv/bin/python}

fail() { echo "STOP: $1" >&2; exit 1; }
[ -d .git ] || fail "$ROOT is not a git clone; copy the new files by hand and keep .env and data/"
[ -x "$PYTHON" ] || fail "Python not found at $PYTHON; set it with PYTHON=/path/to/python"
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python 3.10 or later is needed"
[ -z "$(git status --porcelain --untracked-files=no)" ] || fail "files were changed on this server; see: git status"

git fetch origin "$BRANCH"
OLD=$(git rev-parse HEAD)
NEW=$(git rev-parse FETCH_HEAD)
git merge-base --is-ancestor "$OLD" "$NEW" || fail "this server has commits that are not on GitHub"
echo "Now:  $(git log -1 --format='%h %cd' "$OLD")"
echo "New:  $(git log -1 --format='%h %cd' "$NEW")"

TEST=$(mktemp -d)
trap 'rm -rf "$TEST"' EXIT
git archive "$NEW" | tar -x -C "$TEST"
"$PYTHON" -m venv "$TEST/.venv"
"$TEST/.venv/bin/python" -m pip install -q --disable-pip-version-check -r "$TEST/requirements.txt"
(cd "$TEST" && .venv/bin/python -m unittest discover tests) || fail "the new version fails its tests here"

if [ "${1:-}" != "--apply" ]; then
    echo "The new version works on this server. Nothing was changed; add --apply to switch to it."
    exit 0
fi

if [ -f data/sent.sqlite3 ]; then
    BACKUP="data/sent-$(date +%Y%m%d-%H%M%S).sqlite3"
    "$PYTHON" - "$BACKUP" <<'PY'
import sqlite3, sys
source, target = sqlite3.connect("data/sent.sqlite3"), sqlite3.connect(sys.argv[1])
source.backup(target)
source.close()
target.close()
PY
    echo "Delivery log saved to $BACKUP"
fi
"$PYTHON" -m pip install -q --disable-pip-version-check -r "$TEST/requirements.txt"
git merge --ff-only "$NEW"
"$PYTHON" squawk.py --check-meta || echo "WARNING: check the credentials in .env" >&2
echo "Updated. To go back: git reset --hard $OLD"
