# Модель данных

```mermaid
erDiagram
    ORGANIZERS ||--o{ AUTH_SESSIONS : owns
    STUDENTS ||..o{ REGISTRATIONS : verified_via_REST
    EVENTS ||--o{ REGISTRATIONS : contains
    REGISTRATIONS ||--o{ REGISTRATION_HISTORY : records
    IMPORT_JOBS ||--o{ IMPORT_ERRORS : contains
    EVENT_PROJECTION ||..o{ REGISTRATION_PROJECTION : aggregates
    STUDENT_PROJECTION ||..o{ REGISTRATION_PROJECTION : identifies
    EVENTS {
        uuid id PK
        string external_id UK
        datetime event_datetime
        integer capacity
    }
    REGISTRATIONS {
        uuid id PK
        uuid event_id FK
        uuid student_id
        string external_id UK
        string status
        datetime registered_at
        datetime cancelled_at
        datetime attended_at
    }
    REGISTRATION_HISTORY {
        uuid id PK
        uuid registration_id FK
        string previous_status
        string new_status
        datetime changed_at
        string actor
    }
```

| База | Таблицы и назначение |
| --- | --- |
| `club_auth` | `organizers` и `auth_sessions` хранят аккаунт, Argon2id-хеш пароля, HMAC-отпечатки токенов и сроки сессий |
| `club_student` | `students` хранит ФИО, группу, контакт, исходный идентификатор и архивный признак. `outbox_events` хранит изменения студента |
| `club_event` | `events`, `registrations`, `registration_history`, `outbox_events`. В Event Service переключения статуса и изменения вместимости используют блокировку одной строки мероприятия |
| `club_import` | `import_jobs`, `import_errors`, `outbox_events`. Прогресс хранится в PostgreSQL. Временный XLSX доступен API и worker через внутренний volume |
| `club_analytics` | `student_projection`, `event_projection`, `registration_projection`, `processed_events`, `export_jobs` |

На регистрации действует PostgreSQL Enum и частичный уникальный индекс по `(student_id, event_id)` для `REGISTERED` и `ATTENDED`. Студент проверяется через REST Student Service. Мероприятие связано с регистрацией внешним ключом в Event DB. Физическое удаление исходных записей из интерфейса отсутствует.

Время `created_at` регистрации означает время появления строки в приложении. Историческое время операции хранится отдельно в `registered_at`, `cancelled_at` или `attended_at`. В исходной книге этих столбцов нет. Исходный статус сохраняется и импорт не создаёт историю неизвестных событий.

Таблица Outbox хранит ID сообщения, тип, версию, payload, дату создания, время публикации, количество и расписание попыток. Перезапуск процессов и повторы выдачи RabbitMQ не меняют итоговые показатели.
