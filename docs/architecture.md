# Архитектура StudentClub

Nginx предоставляет один адрес для браузера и REST API. Каждый API запускается отдельно, владеет собственной логической базой PostgreSQL и применяет отдельную историю Alembic. Event Service хранит мероприятия, вместимость, регистрации и историю статусов в одной базе. Базы принадлежат разным пользователям PostgreSQL, доступ между базами закрыт.

```mermaid
flowchart LR
    U[Организатор] --> N[Nginx]
    N --> F[Next.js]
    N --> A[Auth API]
    N --> S[Student API]
    N --> E[Event API]
    N --> I[Import API]
    N --> R[Analytics API]
    S & E & I & R --> A
    E --> S
    IW[Import Worker] --> S & E
    R --> S
    S & E & I --> Q[RabbitMQ]
    Q --> R
    I --> Q --> IW
    R --> Q --> RW[Export Worker]
    IW & RW --> C[Redis]
    A --> DB1[(Auth DB)]
    S --> DB2[(Student DB)]
    E --> DB3[(Event DB)]
    I & IW --> DB4[(Import DB)]
    R & RW --> DB5[(Analytics DB)]
```

## Регистрация

```mermaid
sequenceDiagram
    participant O as Организатор
    participant E as Event
    participant S as Student
    participant P as Event DB
    O->>E: POST /registrations
    E->>S: Уточнить существование и архивный статус
    E->>P: BEGIN и SELECT события FOR UPDATE
    E->>P: Проверить дубликат и занятые места
    alt Есть действующая регистрация или нет места
        E-->>O: 409
    else Регистрация допустима
        E->>P: Сохранить регистрацию, запись истории и Outbox
        E->>P: COMMIT
        E-->>O: 201
    end
```

## Отмена

```mermaid
sequenceDiagram
    participant O as Организатор
    participant E as Event
    participant P as Event DB
    O->>E: POST /registrations/{id}/cancel
    E->>P: Заблокировать мероприятие, затем регистрацию
    alt Регистрация уже отменена
        E-->>O: Вернуть текущее состояние
    else Переход допустим
        E->>P: Сохранить CANCELLED, время, историю и Outbox
        E->>P: COMMIT
        E-->>O: Вернуть изменённую регистрацию
    end
```

## Импорт

```mermaid
sequenceDiagram
    participant O as Организатор
    participant F as Import API
    participant P as Import DB
    participant Q as RabbitMQ
    participant W as Import Worker
    participant B as Student или Event
    O->>F: Multipart XLSX
    F->>F: Проверка контейнера, листа и заголовков
    F->>P: Создать задачу
    F-->>O: 202 и ID
    F->>Q: Поставить задачу Celery
    Q->>W: Задача
    loop Строки в порядке Excel
        W->>B: Проверить и записать строку с ключом идемпотентности
        W->>P: Зафиксировать результат и прогресс
    end
    O->>F: Получить прогресс и протокол
    F-->>O: Статус, ошибки или XLSX
```

## События и восстановление

```mermaid
sequenceDiagram
    participant B as Бизнес-сервис
    participant P as Его PostgreSQL
    participant Q as RabbitMQ
    participant A as Analytics
    participant R as Analytics DB
    B->>P: Состояние и Outbox одной транзакцией
    B->>Q: Persistent message с ID события
    Q-->>B: Подтверждение публикации
    B->>P: Пометить отправленным
    Q->>A: Доставка из долговечной очереди
    A->>R: Сохранить ID и обновить проекцию одной транзакцией
    A-->>Q: Ack после коммита
```

Обработчик аналитики применяет сообщения по `updated_at`. При повторной доставке запись `processed_events` сохраняет показатели неизменными. Сообщения с исчерпанными попытками остаются в dead-letter очереди. При потере проекций Analytics может восстановить данные из внутренних снимков Student Service и Event Service. Для восстановления проекций выполните команду внутри контейнера Analytics.

```bash
docker compose exec -T analytics python -c 'import os, httpx; r=httpx.post("http://127.0.0.1:8000/internal/analytics/rebuild", headers={"X-Internal-Token":os.environ["INTERNAL_TOKEN"]}, timeout=30); print(r.raise_for_status().json())'
```

При недоступном RabbitMQ бизнес-сервисы продолжают принимать запросы и хранят события в Outbox. При исчерпании попыток публикации конкретное событие остаётся в PostgreSQL. При недоступном Analytics регистрационный контур продолжает работать. Import хранит состояние задачи и использует отдельную очередь Celery. Экспорт Excel поддерживает немедленную выдачу и фоновые задания.

Авторизация использует случайные Bearer-токены с хранением HMAC-отпечатка и срока жизни в Auth DB. Сервисы проверяют сессию через закрытый REST-маршрут Auth. Logout отзывает токен. Nginx удаляет внутренний заголовок из запросов на публичных маршрутах.

После импорта аналитика обновляется асинхронно. Используйте данные Event Service, если нужно узнать состояние мест в момент принятия решения. Схема таблиц приведена в [database.md](database.md).
