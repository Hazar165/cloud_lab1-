# Збереження і читання історії (завдання 4)

## Схема

Одна таблиця `measurements` в RDS PostgreSQL 16 (база `telemetry`). DDL — у [`functions/shared/db.py`](../functions/shared/db.py). Функції створюють таблицю при першому зверненні: `CREATE TABLE IF NOT EXISTS` під advisory lock, щоб кілька екземплярів не виконували DDL одночасно.

```sql
CREATE TABLE measurements (
    event_id         uuid PRIMARY KEY,
    sensor_id        text             NOT NULL,
    sensor_type      text             NOT NULL CHECK (sensor_type IN ('temperature','humidity','light','camera')),
    value            double precision NOT NULL,
    unit             text             NOT NULL,
    normalized_value double precision NOT NULL,
    normalized_unit  text             NOT NULL,
    derived_value    double precision,
    derived_unit     text,
    delta            double precision,
    status           text             NOT NULL CHECK (status IN ('ok','out_of_range','anomaly')),
    note             text,
    lat              double precision NOT NULL,
    lon              double precision NOT NULL,
    object_key       text,
    measured_at      timestamptz      NOT NULL,
    received_at      timestamptz      NOT NULL,
    processed_at     timestamptz      NOT NULL DEFAULT now()
);

CREATE INDEX measurements_sensor_time_idx ON measurements (sensor_id, measured_at DESC);
```

| Колонка | Зміст |
|---|---|
| `event_id` | ключ ідемпотентності, присвоєний приймачем |
| `value`, `unit` | як надіслав датчик |
| `normalized_value`, `normalized_unit` | у базовій одиниці типу: °C, %, lx, bytes |
| `derived_value`, `derived_unit` | °F або фут-свічки |
| `delta` | відхилення від попереднього вимірювання датчика |
| `status`, `note` | `ok` / `out_of_range` / `anomaly` і пояснення |
| `object_key` | для камери: ключ об'єкта в S3 |
| `measured_at`, `received_at`, `processed_at` | час вимірювання, приймання і обробки — видно затримку конвеєра |

### Одна таблиця чи таблиця на тип

Обрано **одну таблицю з полем `sensor_type`**:

- Усі типи мають однакову структуру: одне числове значення з одиницею, координати і час. Відмінності (похідна величина, ключ об'єкта) — кілька nullable-колонок.
- Запит історії йде за `sensor_id`, а тип однозначно визначається датчиком. З окремими таблицями функція історії мусила б спершу з'ясовувати тип, а запити «усі датчики в районі» — робити `UNION` по всіх таблицях.
- Новий тип датчика — це значення в `CHECK` і новий обробник, а не міграція з новою таблицею, індексами і правами.

Окремі таблиці мали б сенс, якби типи мали різні набори полів (наприклад, GPS-трекер з маршрутом) або дуже різні обсяги й політики зберігання. Для великих обсягів одну таблицю краще розбити на партиції за `measured_at` (`PARTITION BY RANGE` по місяцях): старі місяці видаляються `DROP` партиції замість дорогого `DELETE`.

### Індекс

`(sensor_id, measured_at DESC)` повністю покриває умову запиту історії: `WHERE sensor_id = $1 AND measured_at >= $2 AND measured_at < $3 ORDER BY measured_at DESC LIMIT $4`. PostgreSQL знаходить у B-дереві перший запис датчика в діапазоні і читає підряд `limit` записів — без сортування і без перегляду інших датчиків. Порядок `DESC` збігається з порядком відповіді. Той самий індекс прискорює пошук попереднього значення при обробці.

## Запит історії

`GET /sensors/{sensor_id}/history`

| Параметр | За замовчуванням | Правило |
|---|---|---|
| `from` | `to` мінус 1 година | ISO 8601 в UTC, включно |
| `to` | зараз | ISO 8601 в UTC, не включно |
| `limit` | 100 | 1…1000 |
| `source` | `sql` | `sql` — RDS, `dynamodb` — сирі дані ([NOSQL.md](NOSQL.md)) |

```bash
source scripts/env.sh
curl -s -H "x-api-key: $API_KEY" \
  "$INGEST_URL/sensors/temp-01/history?limit=2"
```

Відповідь розгорнутого API (eu-north-1, 14.12.2026, під час 2-хвилинного прогону емулятора):

```json
[
  {
    "event_id": "9bfa2409-e44e-4b71-b7a4-641b5c2ac392",
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 23.11,
    "unit": "C",
    "normalized": {
      "value": 23.11,
      "unit": "C"
    },
    "location": {
      "lat": 50.4501,
      "lon": 30.5234
    },
    "measured_at": "2026-12-14T18:36:47.899Z",
    "received_at": "2026-12-14T18:36:47.938Z",
    "processed_at": "2026-12-14T18:37:07.333Z",
    "status": "ok",
    "derived": {
      "value": 73.598,
      "unit": "F"
    },
    "delta": -0.1
  },
  {
    "event_id": "37af1550-c0ec-41ae-ac5f-8f0cf9e064df",
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 23.21,
    "unit": "C",
    "normalized": {
      "value": 23.21,
      "unit": "C"
    },
    "location": {
      "lat": 50.4501,
      "lon": 30.5234
    },
    "measured_at": "2026-12-14T18:36:47.839Z",
    "received_at": "2026-12-14T18:36:47.870Z",
    "processed_at": "2026-12-14T18:37:07.312Z",
    "status": "ok",
    "derived": {
      "value": 73.778,
      "unit": "F"
    },
    "delta": 0.08
  }
]
```

Помилки: `400` (невірний `sensor_id`, формат часу, `from >= to`, `limit` поза межами), `401` (ключ).

Для камери кожен елемент містить ще `object_key`, `image_url` (presigned GET) і `image_url_expires_at` — див. [BLOB.md](BLOB.md).

## Як функція підключається до бази

- Рядок підключення `PG_DSN` формує Terraform (`terraform/rds.tf`, `local.pg_dsn`): адреса RDS, база, користувач, згенерований `random_password` і `sslmode=require`. Він передається функціям як змінна середовища і в репозиторій не потрапляє. Параметр `rds.force_ssl = 1` забороняє з'єднання без TLS.
- RDS і функції `process`/`history` — в одній VPC. Security group бази пропускає порт 5432 лише від security group функцій (і від `admin_ip`, якщо він заданий для psql під час захисту). З інтернету база недоступна.
- У коді — одне з'єднання в глобальній змінній модуля ([`shared/db.py`](../functions/shared/db.py)). Екземпляр Lambda обробляє один виклик за раз, тож пул не потрібен: теплий екземпляр перевикористовує з'єднання між викликами замість TLS-рукостискання і автентифікації на кожен виклик. Якщо з'єднання зламалось, воно закривається і наступний виклик відкриває нове.

## Чому кількість з'єднань — обмеження для serverless

Кожне з'єднання PostgreSQL — окремий процес сервера з власною пам'яттю. `db.t4g.micro` (1 ГБ) дозволяє ~80 з'єднань, з них кілька зарезервовано для службових.

Lambda масштабується горизонтально: кожен одночасний виклик — окремий екземпляр зі своїм з'єднанням. Без обмежень 100 паралельних викликів означають 100 з'єднань, і база почне відмовляти (`too many connections`). Повідомлення падатимуть і повторюватимуться, створюючи ще більше навантаження. Крім того, екземпляр Lambda заморожується між викликами, не закриваючи з'єднання, і воно висить, поки екземпляр не знищать.

У цьому проєкті стеля задана явно:

```
з'єднань від обробки ≤ maximum_concurrency = 3
з'єднань від історії  ≤ кількість одночасних запитів історії (можна обмежити history_max_concurrency)
```

Надлишок повідомлень чекає в черзі — саме для цього вона і є. Пакети по 10 повідомлень зменшують кількість викликів (і з'єднань) у 10 разів.

Інші рішення: RDS Proxy (`aws_db_proxy`) — керований пул з'єднань між функціями й базою (≈ $22 на місяць мінімум, тому тут не використано); Aurora Serverless v2 з Data API — запити по HTTPS без постійних з'єднань; бази без з'єднань (DynamoDB).
