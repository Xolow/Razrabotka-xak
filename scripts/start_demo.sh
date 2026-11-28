#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

project=studentclub-team-demo
env_file=.env.team-demo
# Keep shell settings from another deployment out of this project.
while IFS='=' read -r key _; do
    case "$key" in ''|[!A-Z]*|*[!A-Z0-9_]*) ;; *) unset "$key" ;; esac
done < .env.example
unset COMPOSE_PROFILES
export TEAM_DEMO_CHECKOUT="$(pwd -P)" COMPOSE_PROJECT_NAME="$project"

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
        python3 scripts/init_env.py --output "$env_file" >/dev/null
        compose up -d --build --wait --wait-timeout 240
        compose exec -T auth python -m auth_service.team_demo
        compose run --rm --no-deps --pull never --name "${project}-seed" seed-demo
        printf '%s\n' 'StudentClub доступен на http://localhost:8080. Логин и пароль — admin.'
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
