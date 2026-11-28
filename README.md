# StudentClub

StudentClub помогает организатору студенческого клуба вести справочник студентов, планировать мероприятия, регистрировать участников, отмечать посещение и формировать отчёты. Приложение импортирует три исходные таблицы Excel и сохраняет протокол отклонённых строк.

## Запуск

Нужны Docker с Compose и Python 3.12. Запустите из корня репозитория.

```bash
python3 scripts/init_env.py
docker compose up --build -d --wait
```

Откройте [http://localhost:8080](http://localhost:8080) и войдите с `DEMO_USERNAME` и `DEMO_PASSWORD` из локального `.env`. Скрипт создаёт случайные пароли и секреты. Auth Service при первом запуске создаёт указанного организатора с паролем, хешированным Argon2id. Изменение `DEMO_PASSWORD` после создания учётной записи её пароль не обновляет.

Nginx принимает запросы на loopback по `GATEWAY_PORT`. PostgreSQL, Redis и RabbitMQ доступны по внутренней сети Docker. Подробности конфигурации, API и процессов описаны в [архитектуре](docs/architecture.md) и [документации API](docs/api.md).

| Задача | Команда |
| --- | --- |
| Запустить только backend и Nginx | `docker compose up --build -d --wait gateway import-worker export-worker` |
| Применить миграции к новой сборке | `docker compose up -d --build migrate-auth migrate-student migrate-event migrate-import migrate-analytics` |
| Посмотреть состояние | `docker compose ps -a` |
| Посмотреть журналы | `docker compose logs -f` |
| Запустить Prometheus и Grafana | `docker compose --profile monitoring up -d prometheus grafana` |
| Остановить сервисы | `docker compose stop` |

Grafana доступна на [http://localhost:3001](http://localhost:3001). Если порт занят, задайте свободный `GRAFANA_PORT` в `.env`. Имя пользователя `admin`, пароль в `GRAFANA_ADMIN_PASSWORD`. Сервисы мониторинга по умолчанию выключены.

## Совместный запуск с демоданными

Команда из свежего клона создаёт изолированный проект Compose, генерирует локальные пароли и загружает обезличенный набор.

```sh
sh scripts/start_demo.sh
```

Откройте [http://localhost:18080](http://localhost:18080). Учётные данные создаются в локальном `.env.team-demo`. Правила повторного запуска и границы демонабора описаны в [руководстве](docs/demo-seed.md).

## Импорт

Разместите три книги согласно [инструкции по исходным материалам](data/source/README.md). Можно передать путь к папке с оригиналами. В интерфейсе откройте **Импорт** и по порядку загрузите студентов, мероприятия и заявки. Предпросмотр показывает ошибки до записи, экран задачи отображает ход обработки, протокол доступен в Excel.

Для загрузки из терминала выполните следующие команды.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
set -a
source .env
set +a
.venv/bin/python scripts/import_sources.py data/source
```

Команда ожидает завершения каждой задачи и выводит счётчики. При нестандартном порте укажите `--base-url http://localhost:ПОРТ`. Поддерживаются исходные названия книг и суффикс `(1)`.

## Swagger и frontend

Swagger доступен через общий адрес для [Auth](http://localhost:8080/docs/auth), [Students](http://localhost:8080/docs/student), [Events](http://localhost:8080/docs/event), [Import](http://localhost:8080/docs/import) и [Analytics](http://localhost:8080/docs/analytics). Получите токен в Auth и нажмите **Authorize** в Swagger нужного сервиса. Версии OpenAPI находятся в [contracts/openapi](contracts/openapi).

Для отдельной разработки интерфейса понадобятся Gateway и Node.js 22.

```bash
cd frontend
npm ci
API_PROXY_TARGET=http://localhost:8080 npm run dev
```

Адрес разработки [http://localhost:3000](http://localhost:3000). Переменные, типы и примеры запросов приведены в [руководстве по подключению frontend](docs/frontend-integration.md).

## Тестирование

```bash
.venv/bin/ruff check common services tests scripts infrastructure/python
.venv/bin/python scripts/openapi.py --check
.venv/bin/pytest -m 'not live'
export GATEWAY_PORT=18080
docker compose -p studentclub-qa up --build -d --wait
docker compose -p studentclub-qa --profile test run --rm test
```

Для Playwright используйте запущенный проект `studentclub-qa`. Загрузите переменные учётной записи из `.env` и выполните команды.

```bash
cd frontend
npm ci
npx playwright install chromium
BASE_URL=http://localhost:18080 npm run e2e
```

Синтетические проверки добавляют тестовые записи. Запускайте их в выделенном окружении. Для оригинальных материалов используйте отдельную пустую конфигурацию по [инструкции тестирования жюри](docs/jury-testing.md).

## Структура

| Каталог | Содержимое |
| --- | --- |
| `services/` | Пять FastAPI-сервисов, модели SQLAlchemy, миграции Alembic и unit-тесты |
| `common/club/` | Общие HTTP-контракты, БД, проверка сессий, метрики и публикация Outbox |
| `frontend/` | Next.js, React, TypeScript и тесты Playwright |
| `infrastructure/` | Nginx, PostgreSQL, Prometheus и Grafana |
| `tests/integration/`, `tests/jury/` | Живые API-проверки и проверка оригинальных материалов |
| `contracts/` | Спецификации REST и бизнес-событий |
| `scripts/`, `docs/` | Команды запуска и документация |

Приложение использует Python 3.12, FastAPI, Pydantic, Uvicorn, PostgreSQL, SQLAlchemy 2, Alembic, RabbitMQ, Celery, Redis и openpyxl. Отчёты агрегируются запросами PostgreSQL. Формирование книг выполняется через openpyxl.

[Бизнес-правила](docs/business-rules.md) · [Модель данных](docs/database.md) · [Руководство организатора](docs/user-guide.md) · [Сценарий демонстрации](docs/demo-scenario.md) · [Отчёт о реализации](docs/implementation-report.md)

[Доработки бэкенда](docs/backend-completion.md) · [HTTPS и развёртывание](docs/deployment.md) · [Резервное копирование](docs/backups.md)

### Графика и шрифт интерфейса

Иконки Flex Solid созданы [Streamline](https://www.streamlinehq.com/) и
распространяются по лицензии [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Manrope и Unbounded распространяются по лицензии SIL Open Font License 1.1.
Тексты лицензий находятся в [OFL-Manrope.txt](frontend/public/fonts/OFL-Manrope.txt)
и [OFL-Unbounded.txt](frontend/public/fonts/OFL-Unbounded.txt).
