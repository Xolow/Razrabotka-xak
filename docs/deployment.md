# Развёртывание StudentClub с HTTPS

Основной Compose публикует приложение на loopback. Для TLS используйте оба Compose-файла. Подготовьте Docker Compose 2.24.4 или новее, имя сайта и сертификат, которому доверяют пользователи. За пределами машины с Docker требуется соответствующая DNS-запись.

В защищённом каталоге сертификатов должны быть `fullchain.pem` и `privkey.pem`. Храните закрытый ключ вне Git. Настройте секреты в локальном `.env` через `scripts/init_env.py`. Для нового окружения задайте отдельное имя Compose-проекта.

Пример переменных для хоста с публичным сертификатом. Замените имя на своё и укажите абсолютный путь к сертификатам.

```sh
export TLS_SERVER_NAME=club.example.org
export TLS_PUBLIC_AUTHORITY=club.example.org
export STUDENTCLUB_TLS_DIR=/secure/path/to/certificates
export GATEWAY_BIND_IP=0.0.0.0 GATEWAY_PORT=80 GATEWAY_TLS_PORT=443
docker compose -f compose.yaml -f compose.tls.yaml up --build -d --wait
```

Nginx перенаправляет HTTP на заданный HTTPS-адрес. Для нестандартного внешнего порта добавьте его к `TLS_PUBLIC_AUTHORITY`. PostgreSQL, RabbitMQ, Redis и внутренние API остаются в сетях Compose. Шлюз принимает TLS 1.2 и 1.3. HSTS можно настроить через `TLS_HSTS_MAX_AGE`. Для локальной проверки с временным сертификатом используйте loopback и `TLS_HSTS_MAX_AGE=0`.

После обновления действующих сертификатов проверьте конфигурацию и перечитайте её в шлюзе.

```sh
docker compose -f compose.yaml -f compose.tls.yaml exec -T gateway nginx -t
docker compose -f compose.yaml -f compose.tls.yaml exec -T gateway nginx -s reload
```

[Резервное копирование PostgreSQL](backups.md) включается отдельным профилем. Для обновления сохраните резервную копию, затем запускайте Compose с `--build --wait`, чтобы сервисы дождались своих миграций.
