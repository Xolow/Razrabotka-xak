#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
if [ "${1:-}" != restore ] || [ "$#" -ne 3 ]; then
    echo 'Usage: scripts/manage_backups.sh restore restore-PROJECT SNAPSHOT_NAME' >&2
    exit 2
fi
project=$2
snapshot=$3
case "$project" in restore-[a-z0-9]*) ;; *) echo 'Target project must start with restore-' >&2; exit 2;; esac
case "$project" in *[!a-z0-9_-]*) echo 'Invalid project name' >&2; exit 2;; esac
case "$snapshot" in ''|.*|*[!A-Za-z0-9_-]*) echo 'Invalid snapshot name' >&2; exit 2;; esac
compose() { docker compose -p "$project" -f compose.yaml -f compose.backup.yaml "$@"; }
# No application, migration, worker, or other container may be running in this project.
running=$(compose ps --services --status running)
[ "$running" = postgres ] || { echo 'Only target postgres must be running' >&2; exit 1; }
compose run --rm --no-deps backup restore "$snapshot"
