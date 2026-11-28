# REST API StudentClub

Базовый адрес `http://localhost:8080/api/v1`. Swagger каждого API размещён на `/docs/<service>`, OpenAPI JSON — на `/openapi/<service>.json`. Полные спецификации сохранены в [contracts/openapi](../contracts/openapi).

| Сервис | Маршруты |
| --- | --- |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `GET/POST /auth/organizers`, `PATCH /auth/password`, `POST /auth/organizers/{id}/reset-password` |
| Student | `GET/POST /students`, `GET/PATCH /students/{id}` |
| Event | `GET/POST /events`, `GET/PATCH /events/{id}`, `GET /events/{id}/availability`, `GET /events/{id}/participants`, `POST /events/{id}/attendance/close`, `POST /events/{id}/attendance/reopen`, `GET /events/{id}/attendance/history` |
| Registration | `GET/POST /registrations`, `GET /registrations/{id}`, `POST /registrations/{id}/cancel`, `POST /registrations/{id}/attend`, `POST /registrations/{id}/undo-attendance`, `GET /registrations/{id}/history` |
| Import | `GET/POST /imports`, `POST /imports/preview`, `GET /imports/{id}`, `GET /imports/{id}/errors`, `GET /imports/{id}/export-errors`, `POST /imports/{id}/retry` |
| Analytics | `GET /analytics/dashboard`, `GET /analytics/events`, `GET /analytics/events/{id}`, `GET /analytics/attendance`, `GET /analytics/export`, `GET /analytics/exports/{id}`, `GET /analytics/exports/{id}/download` |

Логин принимает `username` и `password`. Его ответ содержит `access_token`, `token_type` и `expires_in`. В защищённых запросах передавайте `Authorization: Bearer <access_token>`. Идентификаторы в URL — UUID. `external_id` обозначает идентификатор из источника.

Запросы списков поддерживают `limit` и `offset`, ответ содержит `items`, `total`, `limit`, `offset`. Поиск студентов использует `q`, фильтр группы — `group_name`. Для мероприятий используйте `q`, для регистраций — `event_id`, `student_id` и `status`. В отчётах можно передать `as_of` как дату ISO 8601 или время с часовым поясом. Исторический режим `history_at` восстанавливает состояние на заданный момент и используется отдельно от `as_of`.

Пример тела ответа при заполненном мероприятии.

```json
{
  "error": {
    "code": "EVENT_FULL",
    "message": "Свободных мест нет",
    "details": null,
    "request_id": "request-id"
  }
}
```

Создание сущностей возвращает `201`. Постановка импорта возвращает `202`. Ошибки корректности данных возвращают `422`, конфликт — `409`, отсутствие авторизации — `401`, временная недоступность — `503`. При импорте используйте multipart-поля `file` и `file_type`. Тип файла принимает значения `students`, `events` и `registrations`.

Экспорт через `GET /analytics/export` возвращает XLSX. Запрос с заголовком `Prefer: respond-async` возвращает `202` и заголовок `Location` с адресом состояния задачи. Когда задача завершится, добавьте `/download` к этому адресу.

Для обновления контрактов после изменения схем запустите `.venv/bin/python scripts/openapi.py`.
