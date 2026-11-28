#!/bin/sh
set -eu
umask 077
export PGHOST=postgres PGUSER=postgres PGCONNECT_TIMEOUT=5
DBS='import event student auth analytics'

positive() {
    case "$1" in ''|*[!0-9]*) echo 'Expected a positive integer' >&2; exit 2;; esac
    test "$1" -gt 0 2>/dev/null || { echo 'Expected a positive integer' >&2; exit 2; }
}

snapshot() (
    positive "$BACKUP_KEEP"
    mkdir -p /backups
    stage=$(mktemp -d /backups/.staging.XXXXXXXX)
    trap 'rm -rf "$stage"' EXIT HUP INT TERM
    for db in $DBS; do
        set --
        if [ "$db" = auth ]; then set -- --exclude-table-data=public.auth_sessions; fi
        pg_dump --format=custom --no-owner --no-privileges --lock-wait-timeout=15s "$@" \
            --file="$stage/club_$db.dump" "club_$db"
    done
    (cd "$stage" && sha256sum club_import.dump club_event.dump club_student.dump club_auth.dump club_analytics.dump > SHA256SUMS)
    name="$(date -u +%Y%m%dT%H%M%SZ)-${stage##*.}"
    mv "$stage" "/backups/$name"
    trap - EXIT HUP INT TERM
    # Serialize pruning separately from publication. A stale lock skips pruning safely.
    if mkdir /backups/.prune-lock 2>/dev/null; then
        trap 'rmdir /backups/.prune-lock' EXIT HUP INT TERM
        count=0
        for path in $(find /backups -mindepth 1 -maxdepth 1 -type d \
            -name '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z-????????' | LC_ALL=C sort -r); do
            test -f "$path/SHA256SUMS" || continue
            count=$((count + 1))
            if [ "$count" -gt "$BACKUP_KEEP" ]; then rm -rf "$path"; fi
        done
    fi
    echo "Snapshot created: $name"
)

restore() {
    snapshot_name=${1:?snapshot name required}
    case "$snapshot_name" in ''|.*|*[!A-Za-z0-9_-]*) echo 'Invalid snapshot name' >&2; exit 2;; esac
    dir="/backups/$snapshot_name"
    test -d "$dir"
    # Verify precisely the required files, never trust arbitrary paths in a manifest.
    expected='club_import.dump club_event.dump club_student.dump club_auth.dump club_analytics.dump'
    for file in $expected; do
        sum=$(awk -v name="$file" '$2 == name && NF == 2 {print $1}' "$dir/SHA256SUMS")
        case "$sum" in *[!0-9a-f]*|'') echo 'Invalid checksum' >&2; exit 1;; esac
        test "${#sum}" = 64
        (cd "$dir" && printf '%s  %s\n' "$sum" "$file" | sha256sum -c -)
        pg_restore --list "$dir/$file" >/dev/null
    done
    # Check all targets before the first write.
    for db in $DBS; do
        count=$(psql -X -At -v ON_ERROR_STOP=1 -d "club_$db" -c "SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','v','m','S','f')) + (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%') + (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema','public') AND nspname NOT LIKE 'pg_toast%' AND nspname NOT LIKE 'pg_temp%');")
        test "$count" = 0 || { echo "Target club_$db is not empty" >&2; exit 1; }
    done
    for db in $DBS; do
        case "$db" in
            import) password=$IMPORT_DB_PASSWORD;; event) password=$EVENT_DB_PASSWORD;;
            student) password=$STUDENT_DB_PASSWORD;; auth) password=$AUTH_DB_PASSWORD;;
            analytics) password=$ANALYTICS_DB_PASSWORD;;
        esac
        PGPASSWORD="$password" pg_restore --exit-on-error --single-transaction --no-owner --no-privileges -U "club_$db" -d "club_$db" "$dir/club_$db.dump"
    done
    echo 'Restore completed'
}

case "${1:-}" in
    snapshot) snapshot;;
    restore) shift; restore "$@";;
    schedule)
        positive "$BACKUP_INTERVAL_SECONDS"; positive "$BACKUP_RETRY_SECONDS"
        while :; do
            if sh /opt/backup/backup.sh snapshot; then sleep "$BACKUP_INTERVAL_SECONDS"; else echo 'Snapshot failed; retrying' >&2; sleep "$BACKUP_RETRY_SECONDS"; fi
        done;;
    *) echo 'Usage: backup.sh snapshot|schedule|restore SNAPSHOT' >&2; exit 2;;
esac
