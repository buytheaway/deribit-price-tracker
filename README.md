# deribit-price-tracker

Сервис раз в 60 секунд получает index price `btc_usd` и `eth_usd` с Deribit,
сохраняет наблюдения в PostgreSQL и предоставляет историю через FastAPI.
Для публичного метода Deribit API-ключи не нужны.

Стек: Python 3.12, FastAPI, aiohttp, SQLAlchemy 2.0, psycopg 3,
PostgreSQL 16, Alembic, Celery 5.7, Redis 7.4, Pydantic Settings, pytest и Ruff.
Прямые зависимости закреплены в `pyproject.toml`, все разрешённые версии —
в `uv.lock`. Docker устанавливает зависимости из `requirements.lock` с проверкой SHA-256.

## Быстрый запуск через Docker Compose

Нужны Docker Engine / Docker Desktop и Docker Compose v2 с поддержкой
`depends_on.condition` и `up --wait`.

Из корня репозитория:

```bash
cp .env.example .env
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 180
docker compose ps
```

В PowerShell вместо `cp` можно использовать `Copy-Item .env.example .env`.
Пароль в примере предназначен только для локальной разработки.
Порты по умолчанию: API `8000`, PostgreSQL `5432`, Redis `6379`.
Они опубликованы только на `127.0.0.1`. При конфликте задайте `API_PORT`,
`POSTGRES_PORT`, `REDIS_PORT` в `.env`.

API запускает `alembic upgrade head` после готовности PostgreSQL. Затем проходит
проверка `/health`, запускается Worker и после его готовности — единственный Beat.
Worker и Beat используют тот же образ, который собирается сервисом API;
`pull_policy: never` исключает попытки скачать этот локальный образ из Docker Hub.
Первая плановая задача появляется
примерно через минуту после старта Beat; до этого списки могут быть пустыми,
а `/latest` возвращает `404`.

- Swagger UI: <http://127.0.0.1:8000/docs>
- ReDoc: <http://127.0.0.1:8000/redoc>
- OpenAPI: <http://127.0.0.1:8000/openapi.json>
- Готовность API и соединения с БД: <http://127.0.0.1:8000/health>

```bash
docker compose logs -f api worker beat
docker compose exec api alembic current
docker compose exec api alembic check
docker compose stop
docker compose start
```

`docker compose down` удаляет контейнеры и сеть, сохраняя именованные volumes.
PostgreSQL хранит данные в `postgres-data`, Redis — AOF в `redis-data`,
Beat — состояние расписания в `beat-state`. Не используйте `down -v`, если данные нужны.
Изменение пароля в `.env` само по себе не меняет пароль в уже созданной БД.

## Запуск через Deribit Testnet

Если production API недоступен из вашей сети, можно явно выбрать официальный
Testnet через существующую переменную `DERIBIT_BASE_URL`. По умолчанию остаётся
`https://www.deribit.com/api/v2`; автоматического fallback нет. Testnet возвращает
тестовые котировки, а не production-данные. Проверка SSL остаётся включённой.

Для Compose создайте отдельный файл настроек:

```bash
cp .env.example .env.testnet
```

В `.env.testnet` замените следующие значения:

```dotenv
DERIBIT_BASE_URL=https://test.deribit.com/api/v2
POSTGRES_DB=prices_testnet
POSTGRES_PORT=5433
REDIS_PORT=6380
API_PORT=8001
DATABASE_URL=postgresql+psycopg://tracker:local-development@127.0.0.1:5433/prices_testnet
REDIS_URL=redis://127.0.0.1:6380/0
```

Запускайте с отдельным именем проекта, чтобы получить отдельные PostgreSQL,
Redis, сеть и volumes. Таблица `prices` не хранит метку окружения, поэтому
Testnet и production должны использовать разные БД.

```bash
docker compose --env-file .env.testnet -p deribit-price-tracker-testnet config --quiet
docker compose --env-file .env.testnet -p deribit-price-tracker-testnet up --build -d --wait --wait-timeout 180
docker compose --env-file .env.testnet -p deribit-price-tracker-testnet logs -f beat worker
```

Swagger Testnet: <http://127.0.0.1:8001/docs>. Дождитесь минимум трёх минутных
циклов после старта Beat. Сохранённые данные можно проверить так:

```bash
docker compose --env-file .env.testnet -p deribit-price-tracker-testnet exec postgres psql -U tracker -d prices_testnet -c "SELECT id, ticker, price, timestamp FROM prices ORDER BY timestamp, id;"
curl "http://127.0.0.1:8001/api/v1/prices?ticker=btc_usd"
curl "http://127.0.0.1:8001/api/v1/prices/latest?ticker=eth_usd"
curl "http://127.0.0.1:8001/api/v1/prices/by-date?ticker=btc_usd&date=2026-12-01"
```

В последнем запросе укажите UTC-день получения данных. Для остановки Testnet
используйте те же `--env-file` и `-p` с командой `stop` или `down`; volumes при
`down` сохраняются. Файл `.env.testnet` исключён из Git. Он выбирается только
указанными командами Compose; локальные Python-процессы по-прежнему читают `.env`.

## Локальный запуск Python

Установите Python 3.12 и [uv](https://docs.astral.sh/uv/getting-started/installation/).
Используйте корень репозитория как рабочую директорию: из него читается `.env`.

```bash
cp .env.example .env
uv sync --frozen
docker compose up -d --wait postgres redis
uv run --frozen alembic upgrade head
```

Либо используйте самостоятельно установленные PostgreSQL и Redis, изменив URL в `.env`.
Для процессов на хосте URL содержат `127.0.0.1`; внутри Compose — имена сервисов
`postgres` и `redis`. Compose подставляет внутренние URL самостоятельно.
Если изменён опубликованный порт БД или Redis, измените и соответствующий URL
для локальных Python-процессов. Для локальных подключений используется IPv4,
чтобы не зависеть от разрешения `localhost` в IPv6.

Запустите три процесса в отдельных терминалах:

```bash
uv run --frozen uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
uv run --frozen celery -A app.worker.celery_app:celery_app worker --loglevel=INFO --concurrency=2
uv run --frozen celery -A app.worker.celery_app:celery_app beat --loglevel=INFO
```

`--reload` предназначен для разработки. На Windows он также заставляет Uvicorn
использовать SelectorEventLoop, необходимый асинхронному psycopg. Без перезагрузки
локальный API на Windows можно запустить так:

```powershell
uv run --frozen python -c "import uvicorn; uvicorn.run('app.main:app', loop='asyncio:SelectorEventLoop')"
```

Celery не поддерживает Windows как production-платформу. На Windows рекомендуются
контейнеры Worker и Beat. Для отладки допустим `worker --pool=solo`, но в этом режиме
не обеспечиваются prefork time limits и параллельное исполнение двух задач.
Каждый вызов задачи создаёт собственный event loop; на Windows выбран selector loop.

Не запускайте локальный Beat одновременно с контейнерным Beat для одного брокера.
При переходе с Compose на локальные процессы остановите контейнеры приложения:

```bash
docker compose stop beat worker api
```

## Переменные окружения

Pydantic Settings читает `.env` в UTF-8. Переменные процесса имеют приоритет.
`.env` исключён из Git и Docker build context.

| Переменная | Значение по умолчанию / назначение |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://tracker:local-development@127.0.0.1:5432/prices` для локальных процессов |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` для локальных процессов |
| `DERIBIT_BASE_URL` | `https://www.deribit.com/api/v2` |
| `DERIBIT_TIMEOUT_SECONDS` | `10`, полный HTTP timeout; допустимо `(0, 20]` |
| `DB_CONNECT_TIMEOUT_SECONDS` | `5`, подключение к БД; допустимо `[1, 10]` |
| `DB_STATEMENT_TIMEOUT_MS` | `5000`, PostgreSQL statement timeout; допустимо `[100, 10000]` |
| `LOG_LEVEL` | `INFO`; также `DEBUG`, `WARNING`, `ERROR`, `CRITICAL` |
| `POSTGRES_USER` | `tracker`, инициализация БД и внутренний URL Compose |
| `POSTGRES_PASSWORD` | Обязателен для Compose; в примере — локальный пароль |
| `POSTGRES_DB` | `prices` |
| `POSTGRES_PORT`, `REDIS_PORT`, `API_PORT` | Опубликованные порты: `5432`, `6379`, `8000` |
| `TEST_DATABASE_URL` | Только integration-тесты; задаётся переменной процесса |

В Compose `DATABASE_URL` и `REDIS_URL` из `.env` заменяются внутренними адресами.
Для подключения контейнеров к внешней инфраструктуре измените `environment` в Compose.
Имена и пароли, используемые при сборке URL из `POSTGRES_*`, должны быть URL-safe;
для произвольного пароля задайте готовый URL с percent-encoding в конфигурации Compose.
Пользователь интеграционных тестов должен иметь право `CREATEDB`.

## REST API

| Метод | Query-параметры | Результат |
| --- | --- | --- |
| `GET /api/v1/prices` | Обязательный `ticker` | Все наблюдения, `timestamp ASC, id ASC` |
| `GET /api/v1/prices/latest` | Обязательный `ticker` | Последнее наблюдение, `timestamp DESC, id DESC LIMIT 1` |
| `GET /api/v1/prices/by-date` | Обязательные `ticker` и `date=YYYY-MM-DD` | Наблюдения за UTC-день, `timestamp ASC, id ASC` |

Допустимы только регистрозависимые `btc_usd` и `eth_usd`. Пропущенный или неверный
тикер, пропущенная дата и неверная календарная дата дают `422`.
Дата принимается строго в формате `YYYY-MM-DD`; timestamp вместо даты не принимается.
Отсутствие последней цены даёт `404`. Пустые выборки списков возвращают `200` и `[]`.
При недоступности БД `/health` возвращает `503`.

```bash
curl "http://127.0.0.1:8000/api/v1/prices?ticker=btc_usd"
curl "http://127.0.0.1:8000/api/v1/prices/latest?ticker=eth_usd"
curl "http://127.0.0.1:8000/api/v1/prices/by-date?ticker=btc_usd&date=2026-12-01"
```

В Windows PowerShell используйте `curl.exe`, если `curl` является алиасом
`Invoke-WebRequest`.

Пример формата одного наблюдения (значения иллюстративные):

```json
{"ticker": "btc_usd", "price": "95000.12345678", "timestamp": 1796083200}
```

`price` — **JSON-строка с восемью знаками после точки**, а не JSON number.
Так клиент не теряет точность при разборе числа через IEEE 754.
`timestamp` — целое число UNIX seconds UTC, момент получения тела ответа Deribit.
Это время наблюдения, а не время исполнения SQL или плановое время задачи.
Поле `id` служит для хранения и стабильной сортировки и не включается в ответ API.

## Архитектура

```mermaid
flowchart LR
    Beat[Celery Beat: два задания / 60 с] --> Redis[(Redis)]
    Redis --> Worker[Celery Worker]
    Worker --> Collector[PriceCollectionService]
    Collector --> Client[DeribitClient / aiohttp]
    Client --> Deribit[Deribit public HTTP API]
    Collector --> Repository[PriceRepository]
    Repository --> DB[(PostgreSQL)]
    HTTP[HTTP-клиент] --> API[FastAPI / Pydantic]
    API --> Service[PriceService]
    Service --> Repository
    Alembic[Alembic: запуск перед API] --> DB
```

API только читает БД, Worker получает и записывает цены. Роуты получают сервис
через FastAPI Depends; сервисы получают репозиторий и внешний клиент в конструкторе.
Репозиторий выполняет SQL и `flush`, но не завершает транзакцию.
Граница записи — `session.begin()` в задаче: успешное завершение делает commit,
исключение — rollback. Контекст сессии дополнительно выполняет rollback при ошибке
и всегда закрывает сессию. У API пул соединений живёт в lifespan приложения.

```text
deribit-price-tracker/
├── app/
│   ├── api/
│   │   ├── routes/prices.py
│   │   └── dependencies.py
│   ├── clients/deribit.py
│   ├── core/{config,logging,types}.py
│   ├── db/session.py
│   ├── models/price.py
│   ├── repositories/price.py
│   ├── schemas/price.py
│   ├── services/price.py
│   ├── worker/{celery_app,tasks}.py
│   └── main.py
├── migrations/
│   ├── env.py
│   └── versions/0001_create_prices.py
├── tests/
│   ├── unit/
│   └── integration/
├── .env.example
├── .gitlab-ci.yml
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
├── pyproject.toml
├── requirements.lock
└── uv.lock
```

## Модель данных и миграции

| Столбец `prices` | Тип | Ограничения |
| --- | --- | --- |
| `id` | `BIGINT GENERATED BY DEFAULT AS IDENTITY` | Primary key |
| `ticker` | `VARCHAR(16)` | NOT NULL, только `btc_usd` / `eth_usd` |
| `price` | `NUMERIC(20,8)` | NOT NULL, `0 < price < 10^12` |
| `timestamp` | `BIGINT` | NOT NULL, `timestamp >= 0` |

Составной B-tree индекс `ix_prices_ticker_timestamp (ticker, timestamp)` помогает
поиску по тикеру, диапазону дат и последнему наблюдению. `id` используется
дополнительным ключом сортировки при совпадении секунд. Проверка верхней границы
цены также отклоняет PostgreSQL numeric `NaN`; числовой тип ограничивает размер.

Дата преобразуется в UTC-полночь `start` и `end = start + 86400`.
Репозиторий фильтрует в SQL: `ticker = :ticker AND timestamp >= :start AND timestamp < :end`.
Полночь следующего дня исключается. Локальная временная зона и DST не участвуют.

```bash
uv run --frozen alembic upgrade head
uv run --frozen alembic current
uv run --frozen alembic check
uv run --frozen alembic history
uv run --frozen alembic revision --autogenerate -m "describe schema change"
```

Для отката на один шаг: `uv run --frozen alembic downgrade -1`.
Откат начальной миграции удаляет таблицу вместе с данными.
В приложении и тестах схема создаётся миграциями; `create_all` не используется.

## Design decisions

1. **HTTP polling.** Для двух наблюдений раз в минуту GET проще постоянного WebSocket:
   не нужны подписки, восстановление канала и промежуточное хранение событий.
   Используется именно `result.index_price` из
   [public/get_index_price](https://docs.deribit.com/api-reference/market-data/public-get_index_price),
   с query-параметром `index_name`; `estimated_delivery_price` игнорируется.
2. **aiohttp.** Асинхронный HTTP-клиент с полным timeout и явным закрытием сессии.
   Задача вызывает `asyncio.run`, а внутри него создаются HTTP-сессия, SQLAlchemy
   engine и сессия БД. Всё закрывается до завершения loop. Engine задачи использует
   NullPool. Ни HTTP-сессии, ни соединения не передаются между loop или prefork-процессами.
3. **Beat + Worker и Redis.** Beat только публикует два независимых задания раз в 60 с,
   Worker исполняет их с concurrency=2. Сбой BTC не отменяет ETH.
   Redis — брокер; result backend не нужен, задача пишет результат в PostgreSQL
   и JSON-лог. Prefetch=1 ограничивает резервирование задач одним процессом.
4. **Пять сервисов.** API, PostgreSQL, Redis, Worker и Beat имеют разные роли,
   жизненные циклы и healthchecks. Их объединение в два контейнера потребовало бы
   supervisor, затруднило обработку сигналов, перезапуск и диагностику.
   Отдельный шестой сервис миграций здесь не нужен: миграции выполняет единственный
   API до открытия порта; Worker зависит от его готовности.
5. **SQLAlchemy и разделение слоёв.** ORM описывает таблицу, репозиторий отвечает за SQL,
   сервис — за сбор и UTC-интервалы, API — за HTTP-контракт. DI позволяет подменять
   зависимости в тестах без дополнительных контейнеров или универсальных абстракций.
   Psycopg обслуживает async-запросы приложения и sync-миграции Alembic одним драйвером.
6. **Decimal.** JSON разбирается `json.loads(..., parse_float=Decimal)` без
   промежуточного float. При записи значение явно округляется до 8 знаков через
   `ROUND_HALF_UP`. Переполнение после округления и округление в ноль отклоняются.
   API сериализует число строкой с фиксированной точностью.
7. **UNIX seconds UTC.** Целое число однозначно задаёт момент наблюдения и упрощает
   SQL-диапазон дня. Субсекундная точность не требуется, совпадение секунд допустимо.
   Порядок строк с одинаковым timestamp определяется `id`.
8. **Состояние приложения.** При импорте модулей не создаются подключения к БД
   или HTTP-сессии. Ресурсы API принадлежат lifespan конкретного экземпляра FastAPI,
   ресурсы задачи — одному вызову. Модульные `app`, `router` и `celery_app` —
   изменяемые объекты фреймворков, необходимые ASGI, регистрации маршрутов и задач.
   В частности, CLI Celery должен найти приложение по имени модуля.
   Создание `celery_app` читает настройки, но не открывает соединения.
   Глобальных бизнес-кешей, сессий БД или HTTP-сессий нет.

### Ошибки, retries и доставка

- Полный timeout HTTP — 10 с по умолчанию; подключение к БД — 5 с,
  SQL statement — 5 с. У prefork-задачи soft limit 45 с и hard limit 50 с.
- Временными считаются сетевые ошибки/таймаут, HTTP `408`, `425`, `429`, `5xx`
  и перечисленные в клиенте временные JSON-RPC коды Deribit, включая rate limit,
  maintenance, retry и temporarily unavailable. Остальные HTTP/RPC ошибки,
  ошибки TLS и некорректный JSON/цена завершают задачу без retry.
  Классификация RPC основана на [справочнике Deribit](https://docs.deribit.com/articles/errors).
- Для БД повторяются явно определённые временные SQLSTATE: connection failures,
  serialization failure, deadlock, too many connections и перезапуск сервера,
  а также инвалидированные соединения. Ошибки данных, авторизации и ошибки без
  надёжной классификации не повторяются автоматически. Следующая минута даёт
  новую попытку, в том числе после ошибки подключения без SQLSTATE.
- Максимум 3 retry после первоначального запуска; задержки с jitter в диапазонах
  1–5, 1–10 и 1–20 секунд. Повторы после потери дочернего prefork-процесса при живом
  основном процессе Worker ограничены тем же retry-бюджетом через
  `task_retry_on_worker_lost` в Celery 5.7. При гибели всего Worker этот механизм
  не действует: возможная повторная доставка брокером не ограничена `max_retries`.
  [Документация Celery](https://docs.celeryq.dev/en/latest/userguide/configuration.html#task-retry-on-worker-lost)
  описывает ограничения этого механизма.
- Beat задаёт срок жизни сообщения 55 с, чтобы после простоя не исполнять большой
  хвост старых опросов. Уже выполняющаяся задача может закончиться позже.
  Retry наследует исходный срок жизни: при долгом сбое попыток может быть меньше четырёх.
  Beat не восстанавливает пропущенные минутные наблюдения.
- `acks_late=True`: подтверждение отправляется после выполнения. Доставка может
  повториться, например при разрыве связи после commit до ACK. Повторный запуск
  запрашивает актуальную цену заново и может добавить ещё одно наблюдение,
  в том числе с теми же тикером и секундой. Уникального ключа задачи в таблице нет;
  **exactly-once и идемпотентность не реализованы**. Неоднозначный результат commit
  также допускает дубликаты. Постоянная ошибка не записывает фиктивную цену.
- Единственный Beat — условие эксплуатации. Не используйте `--scale beat=2`
  и не подключайте второй Beat к тому же брокеру. Распределённой блокировки Beat нет.

Логи задач — JSON со временем UTC, событием, `ticker`, `task_id`, номером retry,
а после commit — ценой и временем наблюдения. Ошибки включают тип и traceback.
У HTTP-клиента нет скрытых повторов: retry управляется задачей.

### Ограничения

История возвращается целиком без пагинации — это контракт задания. С ростом истории
нужны пагинация и политика хранения. Нет восполнения пропусков, дедупликации,
аутентификации, метрик и высокой доступности. `latest` означает последнюю сохранённую
цену и может быть устаревшей; свежесть оценивается по timestamp. При недоступности
Deribit API продолжает отдавать уже сохранённые данные.

Compose рассчитан на один API, запускающий миграцию, и один Beat. Для масштабирования
API миграции нужно вынести в отдельный однократный deployment job. Redis AOF уменьшает
потерю очереди, но не даёт абсолютной гарантии доставки; hard kill и отказ брокера
всё ещё могут привести к пропуску или повтору наблюдения. Beat healthcheck проверяет
живой PID, Worker — ответ на ping; они не доказывают доступность Deribit.

## Тесты и проверки

Unit-тестам не нужны PostgreSQL, Redis и интернет. HTTP Deribit подменяется через
aioresponses, сервисы — через mocks и FastAPI dependency overrides.
`pytest-socket` блокирует внешние соединения; loopback разрешён для инфраструктуры
event loop на Windows.

```bash
uv run --frozen pytest tests/unit --disable-socket --allow-unix-socket --allow-hosts=127.0.0.1,::1
uv run --frozen ruff check .
uv run --frozen ruff format --check .
docker compose config --quiet
```

Integration-тесты используют настоящий PostgreSQL и миграции Alembic. Они создают
временные БД `dpt_test_<uuid>` и удаляют только их; указанная в URL база не очищается.
Роль должна иметь право `CREATEDB`. При отсутствии `TEST_DATABASE_URL` эти тесты
пропускаются с явной причиной; при указанном, но недоступном сервере — падают.

```bash
docker compose up -d --wait postgres
export TEST_DATABASE_URL=postgresql+psycopg://tracker:local-development@127.0.0.1:5432/prices
uv run --frozen pytest tests/integration
uv run --frozen pytest --cov=app --cov-report=term-missing
```

В PowerShell переменная задаётся так:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://tracker:local-development@127.0.0.1:5432/prices'
uv run --frozen pytest --cov=app --cov-report=term-missing
```

Проверяются точность Decimal, выбор именно index_price, HTTP/RPC/сетевые ошибки,
закрытие HTTP-сессии, retry-бюджет, отсутствие сохранения при ошибке, все три маршрута,
обязательность параметров и OpenAPI. На PostgreSQL проверяются сортировка, tie-break
по id, границы UTC-дня, ограничения таблицы, commit/rollback, roundtrip Decimal,
соответствие модели миграции и цикл upgrade → downgrade → upgrade.
Версия aiohttp 3.13.5 закреплена совместно с aioresponses 0.7.9:
у aiohttp 3.14 изменён внутренний конструктор ответа, используемый этой версией mocks.

GitLab CI содержит стадии `lint` и `test`: Ruff, сверку export с `requirements.lock`,
unit-тесты с блокировкой сети и отдельную integration-задачу с PostgreSQL service.
JUnit-отчёты сохраняются как артефакты. Запуск pipeline требует GitLab Runner;
локальные команды не являются запуском GitLab pipeline.

Проверки: **97 unit + 15 integration = 112 passed**, Ruff check/format,
Compose-конфигурация, сборка и запуск контейнеров, миграции и `pip check` прошли.
Unit-тесты запускаются с блокировкой внешней сети; integration — с PostgreSQL 16.

| Окружение | Результат E2E 1 декабря 2026 года |
| --- | --- |
| **Testnet** | Полная цепочка Beat → Worker → Deribit Testnet → PostgreSQL → FastAPI подтверждена за 3 последовательных минутных цикла, 18:22–18:24 UTC. По 3 записи на тикер в отдельной `prices_testnet`; все 3 GET-маршрута для обоих тикеров вернули `200` и совпали с SQL. Прямые ответы с хоста и Docker содержали `testnet=true`. |
| **Production** | Остаётся URL по умолчанию. TLS handshake timeout воспроизводится с хоста и Docker; успешный production E2E пока не подтверждён. Testnet-результат не подтверждает доступность production API. |

При проверке Testnet данные получены от официального API, без mock HTTP.
Production и Testnet используют разные БД, брокеры и volumes; SSL verification включена.

После изменения зависимостей обновите оба lock-файла:

```bash
uv lock
uv sync --frozen
uv export --frozen --no-dev --no-emit-project --no-header --output-file requirements.lock
```

## Вопросы для защиты

- Почему опрос HTTP подходит здесь лучше постоянной подписки WebSocket?
- Где выполняется commit и что произойдёт при ошибке после flush?
- Почему aiohttp-сессию и пул SQLAlchemy нельзя переносить между event loops?
- Как Decimal проходит путь от JSON Deribit до PostgreSQL и ответа API?
- Почему для UTC-дня используется `[start, end)`, а сортировка включает `id`?
- Что случится при сбое после commit до ACK и как добавить идемпотентность?
- Чем отличаются retry, повторная доставка и новый минутный опрос?
- Что изменится при запуске второго Beat и при масштабировании API?
