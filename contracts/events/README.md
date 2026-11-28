# Контракты событий StudentClub

RabbitMQ exchange `studentclub.events` использует topic routing по полю `type`. Все события имеют [конверт версии 1](business-event-v1.json). Повторная доставка сохраняет тот же `id`.

| Тип | Данные payload |
| --- | --- |
| `student.created`, `student.updated` | `id`, `archived`, `updated_at` |
| `event.created`, `event.updated` | `id`, `external_id`, `title`, `event_datetime`, `location`, `capacity`, `organizer`, `updated_at` |
| `registration.created`, `registration.cancelled`, `registration.attended` | `id`, `external_id`, `student_id`, `event_id`, `status`, `updated_at`, доступные даты и техническое время создания |
| `import.completed`, `import.failed` | Идентификатор, вид импорта, состояние задачи и счётчики результата |

Аналитика подписана на студенческие, событийные и регистрационные сообщения через очередь `studentclub.analytics`. После исчерпания попыток обработки она отклоняет сообщение и RabbitMQ сохраняет его в `studentclub.analytics.dead`. Задания Celery идут через отдельные очереди `studentclub.import` и `studentclub.exports`.

Событие `registration.created` может содержать флаг `source_imported`. Он отличает загрузку источника от ручной заявки с автоматически выданным номером. Старые сообщения без флага продолжают читаться.
