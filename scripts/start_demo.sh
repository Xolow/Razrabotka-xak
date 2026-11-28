#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

project=studentclub-team-demo
env_file=.env.team-demo
port=${TEAM_DEMO_PORT:-18080}
case "$port" in
    ''|*[!0-9]*) echo 'TEAM_DEMO_PORT должен содержать номер порта.' >&2; exit 2 ;;
esac
if ! [ "$port" -ge 1 ] || ! [ "$port" -le 65535 ]; then
    echo 'TEAM_DEMO_PORT должен быть от 1 до 65535.' >&2
    exit 2
fi

# Keep shell settings from another deployment out of this project.
while IFS='=' read -r key _; do
    case "$key" in ''|[!A-Z]*|*[!A-Z0-9_]*) ;; *) unset "$key" ;; esac
done < .env.example
unset COMPOSE_PROFILES
export TEAM_DEMO_CHECKOUT="$(pwd -P)" COMPOSE_PROJECT_NAME="$project"
export GATEWAY_PORT="$port" GATEWAY_BIND_IP=127.0.0.1

compose() {
    docker compose -p "$project" --env-file "$env_file" -f compose.yaml -f compose.demo.yaml "$@"
}

# A pre-existing PostgreSQL volume must belong to this starter and checkout.
volume=${project}_postgres
existing=$(docker volume ls -q --filter "name=^${volume}$")
if [ -n "$existing" ]; then
    owner=$(docker volume inspect --format '{{ index .Labels "org.studentclub.team-demo.checkout" }}' "$volume")
    if [ "$owner" != "$TEAM_DEMO_CHECKOUT" ] || [ ! -f "$env_file" ]; then
        echo 'Найден существующий том демо с другой рабочей копией или без файла учётных данных.' >&2
        exit 1
    fi
else
    containers=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
    if [ -n "$containers" ]; then
        echo 'Найдены контейнеры с именем демо-проекта без его тома PostgreSQL.' >&2
        exit 1
    fi
fi

case "${1:-start}" in
    start)
        python3 scripts/init_env.py --output "$env_file"
        compose up -d --build --wait --wait-timeout 240
        compose run --rm --no-deps --pull never --name "${project}-seed" seed-demo
        printf 'StudentClub доступен по адресу http://127.0.0.1:%s. Логин и пароль указаны в %s.\n' "$port" "$env_file"
        ;;
    stop)
        if [ -f "$env_file" ]; then
            compose stop
        fi
        ;;
    *)
        echo 'Использование: sh scripts/start_demo.sh [start|stop]' >&2
        exit 2
        ;;
esac
