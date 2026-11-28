#!/bin/sh
set -eu

for service in auth student event import analytics; do
    prefix="$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')"
    password="$(printenv "${prefix}_DB_PASSWORD")"
    test -n "$password"
    psql -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB"         --set=ON_ERROR_STOP=1 --set=database="club_$service" --set=password="$password" <<'SQL'
SELECT format('CREATE ROLE %I WITH LOGIN PASSWORD %L', :'database', :'password') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'database', :'database') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'database') \gexec
SQL
done
