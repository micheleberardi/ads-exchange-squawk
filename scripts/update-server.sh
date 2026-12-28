#!/bin/sh
# Update Squawk Radar on the server. In the project folder there:
#
#   sh scripts/update-server.sh           # download and test the new version, change nothing
#   sh scripts/update-server.sh --apply   # the same, then switch to it
#
# The first time, when the server does not have this file yet:
#
#   git fetch origin main && git show FETCH_HEAD:scripts/update-server.sh | sh -s -- --apply
#
# The new version is tested in a temporary folder first; if anything fails, the running
# version stays as it is. It never publishes and never edits cron or .env.
set -eu
fail() { echo "STOP: $1" >&2; exit 1; }

# All in one function, so the whole script is read before anything runs: it replaces itself.
main() {
case "$0" in *update-server.sh) cd "$(dirname "$0")/.." ;; esac
ROOT=$(pwd)
BRANCH=${BRANCH:-main}
# The Python that runs the program: the project's own .venv, or the system one.
if [ -z "${PYTHON:-}" ]; then
    if [ -x "$ROOT/.venv/bin/python" ]; then PYTHON=$ROOT/.venv/bin/python; else PYTHON=$(command -v python3 || true); fi
fi

[ -d .git ] && [ -f squawk.py ] || fail "$ROOT is not a git clone of the project; copy the new files by hand and keep .env and data/"
[ -x "$PYTHON" ] || fail "Python not found; set it with PYTHON=/path/to/python"
echo "Python: $PYTHON ($("$PYTHON" -c 'import platform; print(platform.python_version())'))"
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
# Tested with the libraries the program really uses here; none are installed or changed.
"$PYTHON" -c 'import requests, dotenv, PIL' || fail "$PYTHON lacks libraries from requirements.txt; is it the Python that cron uses? See: crontab -l"
(cd "$TEST" && "$PYTHON" -m unittest discover tests) || fail "the new version fails its tests here"
git diff --quiet "$OLD" "$NEW" -- requirements.txt || echo "NOTE: requirements.txt changed; update the libraries of $PYTHON"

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
git merge --ff-only "$NEW"
"$PYTHON" squawk.py --check-meta || echo "WARNING: check the credentials in .env" >&2
echo "Updated. To go back: git reset --hard $OLD"
}

main "$@"
