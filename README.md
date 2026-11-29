# Контроль расхождений цен

Сервис загружает историю ценников, кассовых цен и обращений, формирует задания на проверку и сохраняет результаты в PostgreSQL. Правила и ограничения описаны в [материалах по кейсу](docs/case.md).

## Запуск

Для запуска понадобятся Docker и Docker Compose.

```sh
docker compose up --build -d --wait
curl --fail http://localhost:8080/health/ready
```

Откройте [Контроль цен](http://localhost:8080/). Веб-интерфейс и API работают на одном порту. Схема API доступна в [Swagger](http://localhost:8080/docs).

Порт задаёт `PRICING_PORT`, часовой пояс для входных дат без смещения — `PRICING_TIMEZONE` (по умолчанию `Europe/Moscow`). Пароль PostgreSQL задаёт `PRICING_DB_PASSWORD`. Данные сохраняются в томе Docker. Для остановки сервиса используйте `docker compose down`.

## Работа в приложении

1. Нажмите **Демо-данные** или откройте **Загрузки** и прикрепите три файла CSV или XLSX с ценниками, кассовыми ценами и обращениями. Колонки каждой таблицы перечислены в [схеме данных](docs/case.md).
2. На **Обзоре** выберите набор данных и откройте проверки нужного магазина. В очереди доступны фильтры по товару, магазину, риску, статусу и актуальности.
3. В карточке сравните цены, изучите исходные строки и обращения. Подтвердите или отклоните расхождение, при необходимости добавьте примечание. После исправления отметьте устранение. Все переходы сохраняются в истории.
4. В **Загрузках** можно переключаться между ранее загруженными наборами и смотреть ошибки строк. Кнопка **Выгрузить Excel** скачивает отчёт для выбранного набора.

## Пример загрузки

Генератор создаёт вымышленные данные по 3 магазинам, 60 товарам и 7 дням. Для генерации нужен Python 3.12.

```sh
python -m pip install -r requirements.lock
python scripts/generate_data.py --output /tmp/price-data --seed 42
curl -X POST http://localhost:8080/api/v1/batches \
  -F 'labels=@/tmp/price-data/labels.xlsx' \
  -F 'cash_prices=@/tmp/price-data/cash_prices.xlsx' \
  -F 'complaints=@/tmp/price-data/complaints.xlsx' \
  -F 'print_delay_minutes=120'
```

В ответе возьмите `id` загрузки. Необязательный `as_of` задаётся датой и временем со смещением, например `2026-01-12T12:00:00+03:00`; без него используется последнее наблюдение во входных данных. Повторная идентичная загрузка с теми же параметрами возвращает существующий результат.

```sh
BATCH_ID='<id из ответа>'
curl "http://localhost:8080/api/v1/batches/$BATCH_ID/summary"
curl "http://localhost:8080/api/v1/batches/$BATCH_ID/checks?risk=high&status=open&current=true&limit=20"
curl "http://localhost:8080/api/v1/batches/$BATCH_ID/issues"
curl -o price-control.xlsx "http://localhost:8080/api/v1/batches/$BATCH_ID/export.xlsx"
```

Детали проверки доступны через `GET /api/v1/checks/{check_id}`. Для смены статуса отправьте `PATCH /api/v1/checks/{check_id}/status` с JSON `{"status":"confirmed","note":"Проверено"}`. Разрешены переходы `open → confirmed → resolved` и `open → dismissed`.

## Проверки

```sh
python -m pytest -m 'not integration'
```

Интеграционные и браузерные тесты создают загрузки и проверки. Запустите их на отдельной базе. Node.js нужен только для браузерных тестов.

```sh
PRICING_PORT=0 docker compose -p price-control-test up --build -d --wait
API_URL="http://$(PRICING_PORT=0 docker compose -p price-control-test port api 8080)"
PRICING_TEST_BASE_URL="$API_URL" python -m pytest -q
npm ci
npx playwright install chromium
PRICING_TEST_BASE_URL="$API_URL" npm run test:web
PRICING_PORT=0 docker compose -p price-control-test down -v
```
