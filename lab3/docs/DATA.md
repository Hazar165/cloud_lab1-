# Збереження і читання історії (завдання 4)

## Схема

Одна таблиця `measurements` у PostgreSQL Flexible Server (база `telemetry`). DDL — у [`functions/shared/db.py`](../functions/shared/db.py), функції створюють її при першому зверненні (`CREATE TABLE IF NOT EXISTS` під advisory lock, щоб кілька екземплярів не виконували DDL одночасно).

```sql
CREATE TABLE measurements (
    event_id         uuid PRIMARY KEY,                -- ключ ідемпотентності з приймача
    sensor_id        text             NOT NULL,
    sensor_type      text             NOT NULL CHECK (sensor_type IN ('temperature','humidity','light','camera')),
    value            double precision NOT NULL,       -- як надіслав датчик
    unit             text             NOT NULL,
    normalized_value double precision NOT NULL,       -- у базовій одиниці типу: °C, %, lx, bytes
    normalized_unit  text             NOT NULL,
    derived_value    double precision,                -- °F, фут-свічки
    derived_unit     text,
    delta            double precision,                -- відхилення від попереднього вимірювання датчика
    status           text             NOT NULL CHECK (status IN ('ok','out_of_range','anomaly')),
    note             text,
    lat              double precision NOT NULL,
    lon              double precision NOT NULL,
    object_key       text,                            -- лише для camera: ключ у Blob Storage
    measured_at      timestamptz      NOT NULL,
    received_at      timestamptz      NOT NULL,
    processed_at     timestamptz      NOT NULL DEFAULT now()
);

CREATE INDEX measurements_sensor_time_idx ON measurements (sensor_id, measured_at DESC);
```

### Одна таблиця чи таблиця на тип

Обрано **одну таблицю з полем `sensor_type`**:

- Усі типи мають однакову структуру: одне числове значення з одиницею, координати і час. Відмінності (похідна величина, ключ об'єкта) — це кілька nullable-колонок.
- Запит історії йде за `sensor_id`, а тип датчика однозначно визначається його ідентифікатором. Окремі таблиці змусили б функцію історії спершу з'ясовувати тип, а запити «усі датчики в районі» — робити `UNION` по всіх таблицях.
- Новий тип датчика — це рядок у `CHECK` і новий обробник, а не міграція з новою таблицею, індексами і правами.

Окремі таблиці мали б сенс, якби типи мали різні набори полів (наприклад, GPS-трекер з маршрутом) або дуже різні обсяги й політики зберігання — тоді їх простіше окремо партиціонувати й чистити. Для великих обсягів одну таблицю краще розбити на партиції за `measured_at` (PARTITION BY RANGE по місяцях): старі місяці видаляються `DROP PARTITION` замість дорогого `DELETE`.

### Індекс

`(sensor_id, measured_at DESC)` повністю покриває умову запиту історії: `WHERE sensor_id = $1 AND measured_at >= $2 AND measured_at < $3 ORDER BY measured_at DESC LIMIT $4`. PostgreSQL знаходить у B-дереві перший запис датчика в діапазоні і читає підряд `limit` записів — без сортування і без перегляду інших датчиків. Порядок `DESC` збігається з порядком відповіді.

Індекс також прискорює пошук попереднього значення при обробці (`... measured_at < $2 ORDER BY measured_at DESC LIMIT 1`).

## Запит історії

`GET /sensors/{sensor_id}/history`

| Параметр | За замовчуванням | Правило |
|---|---|---|
| `from` | `to` мінус 1 година | ISO 8601 в UTC, включно |
| `to` | зараз | ISO 8601 в UTC, не включно |
| `limit` | 100 | 1…1000 |
| `source` | `sql` | `sql` — PostgreSQL, `cosmos` — сирі дані з Cosmos DB ([NOSQL.md](NOSQL.md)) |

```bash
source scripts/env.sh
curl -s -H "x-api-key: $API_KEY" \
  "$INGEST_URL/sensors/temp-01/history?from=2026-12-14T10:00:00Z&to=2026-12-14T11:00:00Z&limit=3"
```

Форма відповіді (значення ілюстративні; після запуску замініть їх реальною відповіддю):

```json
[
  {
    "event_id": "b6c3e7a1-4d6e-4b52-9a59-0d6f2a6b7c11",
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 27.41,
    "unit": "C",
    "normalized": {"value": 27.41, "unit": "C"},
    "location": {"lat": 50.4501, "lon": 30.5234},
    "measured_at": "2026-12-14T10:59:59.942Z",
    "received_at": "2026-12-14T10:59:59.987Z",
    "processed_at": "2026-12-14T11:00:00.031Z",
    "status": "anomaly",
    "derived": {"value": 81.338, "unit": "F"},
    "delta": 6.12,
    "note": "стрибок +6.12 °C"
  },
  {
    "event_id": "0e8f1a52-7f3b-4a77-8e7a-3c5c2b0b9a04",
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 21.29,
    "unit": "C",
    "normalized": {"value": 21.29, "unit": "C"},
    "location": {"lat": 50.4501, "lon": 30.5234},
    "measured_at": "2026-12-14T10:59:59.882Z",
    "received_at": "2026-12-14T10:59:59.925Z",
    "processed_at": "2026-12-14T10:59:59.970Z",
    "status": "ok",
    "derived": {"value": 70.322, "unit": "F"},
    "delta": -0.04
  }
]
```

Помилки: `400` (невірний `sensor_id`, формат часу, `from >= to`, `limit` поза межами), `401` (ключ).

Для камери кожен елемент містить ще `object_key`, `image_url` (SAS на читання) і `image_url_expires_at` — див. [BLOB.md](BLOB.md).

## Як функція підключається до бази

- Рядок підключення `PG_DSN` формує Terraform (`terraform/database.tf`, `local.pg_dsn`): хост, база, користувач, згенерований `random_password` і `sslmode=require`. Він передається функціям як app setting і в репозиторій не потрапляє.
- База має публічну адресу, але брандмауер PostgreSQL пропускає лише мережу Azure (правило `0.0.0.0`, «Allow Azure services») і, за бажанням, IP адміністратора (`admin_ip`). TLS обов'язковий.
- У коді — пул `psycopg_pool.ConnectionPool` у глобальній змінній модуля: `min_size = 0`, `max_size = PG_POOL_MAX = 2`, неактивні з'єднання закриваються через 120 с. Теплий екземпляр функції перевикористовує з'єднання між викликами замість TLS-рукостискання і автентифікації на кожне повідомлення.

## Чому кількість з'єднань — обмеження для serverless

Кожне з'єднання PostgreSQL — окремий процес сервера з власною пам'яттю. `B_Standard_B1ms` (1 vCPU, 2 ГБ) дозволяє близько 50 з'єднань, з них частина зарезервована для службових.

Функції масштабуються горизонтально: при наповненні черги платформа додає екземпляри, і кожен відкриває свої з'єднання. Без обмежень 30 екземплярів × 8 паралельних повідомлень = 240 з'єднань — база почне відмовляти (`too many connections`), повідомлення падатимуть і повторюватимуться, створюючи ще більше навантаження. Крім того, екземпляр може бути заморожений або зупинений без закриття з'єднань, і вони висять до тайм-ауту.

У цьому проєкті стеля задана явно:

```
max з'єднань = maximum_instance_count × PG_POOL_MAX = 10 × 2 = 20  (< 50)
```

Повідомлення в межах екземпляра (`maxConcurrentCalls = 8`) чекають вільного з'єднання з пулу (тайм-аут 15 с), а надлишок чекає в черзі — саме для цього вона і є.

Інші рішення: зовнішній пулер з'єднань (вбудований PgBouncer у PostgreSQL Flexible Server на General Purpose tier, RDS Proxy в AWS), бази з HTTP-доступом без постійних з'єднань (Aurora Data API, Cosmos DB), пакетний запис (`batch_size` у тригері і один `INSERT` на пакет).
