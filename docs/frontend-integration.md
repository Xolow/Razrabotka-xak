# Интеграция frontend

Frontend — приложение Next.js, React и TypeScript. Страницы находятся в `frontend/src/app`, общие компоненты — в `frontend/src/components`, типы — в `frontend/src/types`, обращения к API — в `frontend/src/api`. Состояние загрузки и ошибок управляется в компонентах и `useLoad`. Внешний вид можно заменить, сохранив контракты API. Браузер обращается только к gateway; к базам данных, Redis и RabbitMQ frontend не подключается.

## Запуск

Для полного окружения из корня репозитория:

```bash
python3 scripts/init_env.py
docker compose up --build -d --wait
```

Откройте `http://localhost:8080`. Порт gateway можно изменить через `GATEWAY_PORT` в окружении Compose. Отдельно frontend для разработки:

```bash
cd frontend
npm ci
npm run dev
```

Frontend доступен на `http://localhost:3000`. Запросы `/api/*` в режиме разработки проксируются к `API_PROXY_TARGET`, по умолчанию `http://localhost:8080`; gateway должен быть запущен. Для другого адреса установите переменную перед запуском Next.js. При работе через gateway браузер использует относительные пути `/api/v1/*`. Конфигурация rewrite считывается Next.js при сборке/запуске, поэтому после изменения переменной перезапустите сервер разработки и пересоберите production-образ.

```bash
API_PROXY_TARGET=http://localhost:8080 npm run dev
npm run typecheck
npm run build
```

Контейнер использует standalone-сборку Next.js. Сервисы backend имеют независимые API и не требуют запущенного frontend. Swagger gateway доступен по `/docs/auth`, `/docs/student`, `/docs/event`, `/docs/import`, `/docs/analytics`; спецификации — `/openapi/{service}.json`, где service — одно из этих имён. Доступ к защищённым операциям требует авторизации.

## Авторизация и ошибки

`POST /api/v1/auth/login` принимает JSON `{"username":"…","password":"…"}` и возвращает `access_token`, `token_type`, `expires_in`. Frontend хранит токен в `sessionStorage` текущей вкладки и отправляет `Authorization: Bearer <token>`. При выходе вызывается `POST /auth/logout`, токен удаляется; `GET /auth/me` возвращает текущего организатора. При ответе 401 клиент удаляет токен и перенаправляет на вход. Секреты не следует сохранять в исходниках или помещать в URL.

Единая ошибка имеет вид:

```json
{"error":{"code":"EVENT_FULL","message":"Свободных мест нет","details":null,"request_id":"…"}}
```

Сообщение, код и идентификатор запроса при наличии показываются пользователю. Для проверки конкретных полей и кодов используйте актуальные OpenAPI-спецификации.

## Маршруты и данные

Все пути ниже начинаются с `/api/v1`.

| Модуль | Методы |
| --- | --- |
| Авторизация | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` |
| Студенты | `GET`, `POST /students`; `GET`, `PATCH /students/{id}` |
| Мероприятия | `GET`, `POST /events`; `GET`, `PATCH /events/{id}`; `GET /events/{id}/availability`, `/participants` |
| Регистрации | `GET`, `POST /registrations`; `GET /registrations/{id}`, `/history`; `POST /registrations/{id}/cancel`, `/attend` |
| Импорт | `POST /imports/preview`, `POST /imports`; `GET /imports`, `/imports/{id}`, `/imports/{id}/errors`, `/imports/{id}/export-errors` |
| Аналитика | `GET /analytics/dashboard`, `/analytics/events`, `/analytics/events/{id}`, `/analytics/attendance`, `/analytics/export` |

Стандартная страница списка: `{"items":[],"total":0,"limit":50,"offset":0}`. Frontend использует `limit=50`, `offset`, поиск `q`, группу `group_name` и фильтр `status` там, где они поддерживаются. Статусы регистрации: `REGISTERED`, `CANCELLED`, `ATTENDED`. Для создания регистрации передаются `student_id` и `event_id`. Вместимость и переходы статусов проверяются сервером; интерфейс не рассчитывает их самостоятельно. Список участников по умолчанию содержит действующие регистрации.

Основные TypeScript-типы определены в `frontend/src/types/index.ts`: `Student`, `Event`, `Registration`, `History`, `Dashboard`, `Report`, `ImportJob`, `Page<T>`. Идентификаторы сущностей — UUID. Даты API передаются строками ISO 8601 с часовым поясом. В форме дата и время вводятся в часовом поясе браузера и отправляются в UTC; при редактировании значение переводится обратно в локальное время браузера. Например, создание регистрации:

```http
POST /api/v1/registrations
Authorization: Bearer <token>
Content-Type: application/json

{"student_id":"<uuid>","event_id":"<uuid>"}
```

Ответ — запись регистрации с `id`, идентификаторами студента и мероприятия, `status` и временными полями. Точные типы и необязательные поля определены в OpenAPI.

Предпросмотр и запуск импорта принимают `multipart/form-data`: `file` — XLSX, `file_type` — `students`, `events` или `registrations`. Предпросмотр не запускает импорт; после запуска UI опрашивает состояние задачи и показывает результат и ошибки. Аналитика обновляется асинхронно и может отставать от основных данных. После операции обновите страницу отчёта, если проекция ещё не обновилась; запросы отчёта допускают `as_of` для расчёта по текущим записям и отдельный параметр `history_at` для исторического среза. В неполном историческом срезе доступность мест и проценты могут быть `null`. [Поля новых API и режимы отчёта](backend-completion.md). Без заголовка `Prefer` экспорт возвращается как XLSX; `Prefer: respond-async` создаёт задачу, состояние которой доступно через `/analytics/exports/{id}`, а файл после завершения — через `/analytics/exports/{id}/download`.

## Сквозной тест

На запущенном gateway с изолированными данными:

```bash
set -a; source .env; set +a
cd frontend
npm ci
npx playwright install chromium
BASE_URL=http://localhost:8080 npm run e2e
```

Тест создаёт синтетические записи и импортирует синтетический XLSX. Он изменяет базу, поэтому запускайте его в тестовом окружении. `DEMO_USERNAME` и `DEMO_PASSWORD` берутся из окружения; не выводите их в публичные логи.
