# Приймання даних у чергу (завдання 2)

## Схема повідомлення

`POST /measurements`, `content-type: application/json`, заголовок `x-api-key`.

| Поле | Тип | Правило |
|---|---|---|
| `sensor_id` | рядок | 1–64 символи `[A-Za-z0-9_-]` |
| `sensor_type` | рядок | одне з `temperature`, `humidity`, `light`, `camera` |
| `value` | число | скінченне, не `true`/`false` |
| `unit` | рядок | непорожній, до 16 символів |
| `location` | об'єкт | `lat` ∈ [-90, 90], `lon` ∈ [-180, 180] |
| `measured_at` | рядок | ISO 8601 з явною UTC-зоною: `Z` або `+00:00` |
| `object_key` | рядок | лише для `camera`: `camera/<sensor_id>/...` |

Відповіді:

| Код | Коли | Тіло |
|---|---|---|
| `202 Accepted` | повідомлення в черзі | `{"message_id": "<uuid>", "status": "queued"}` |
| `400 Bad Request` | не JSON або порушено схему | `{"error": "sensor_type: одне з temperature, humidity, light, camera"}` |
| `401 Unauthorized` | немає або невірний `x-api-key` | `{"error": "відсутній або невірний заголовок x-api-key"}` |
| `429 Too Many Requests` | перевищено ліміт API Gateway (200 запитів/с, сплеск 400) | від API Gateway |

Реалізація: [`functions/ingest.py`](../functions/ingest.py), правила — [`functions/shared/validation.py`](../functions/shared/validation.py).

## Приклад

```bash
source scripts/env.sh
curl -i -X POST "$INGEST_URL/measurements" \
  -H "x-api-key: $API_KEY" \
  -H "content-type: application/json" \
  -d '{
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 21.5,
    "unit": "C",
    "location": {"lat": 50.4501, "lon": 30.5234},
    "measured_at": "2026-12-14T10:00:00Z"
  }'
```

```text
HTTP/2 202
content-type: application/json; charset=utf-8

{"message_id": "c775838d-5239-4119-9680-7b2854ae3623", "status": "queued"}
```

Помилка валідації:

```bash
curl -s -X POST "$INGEST_URL/measurements" -H "x-api-key: $API_KEY" \
  -H "content-type: application/json" \
  -d '{"sensor_id":"temp-01","sensor_type":"pressure","value":1,"unit":"hPa","location":{"lat":0,"lon":0},"measured_at":"2026-12-14T18:34:13Z"}'
# {"error": "sensor_type: одне з temperature, humidity, light, camera"}   (HTTP 400)
```

## Що потрапляє в чергу

Приймач загортає перевірене вимірювання в конверт і додає атрибути повідомлення SQS `sensor_type` та `event_id` (за ними можна фільтрувати, не розбираючи тіло):

```json
{
  "event_id": "861f6a8a-ad70-4131-bf7f-cf39f582d1ae",
  "received_at": "2026-12-14T10:00:00.153Z",
  "measurement": { "sensor_id": "temp-01", "sensor_type": "temperature", "value": 21.5, "unit": "C",
                   "location": {"lat": 50.4501, "lon": 30.5234}, "measured_at": "2026-12-14T10:00:00.000Z" }
}
```

`event_id` повертається клієнту як `message_id` і далі служить ключем ідемпотентності: при повторній доставці той самий конверт має той самий `event_id`.

## Чому приймач лише складає дані в чергу

1. **Швидка і стабільна відповідь.** `SendMessage` — одна операція з передбачуваною затримкою. Обробка ходить у RDS, DynamoDB і S3, і її затримка залежить від них. Датчики надсилають дані кожні 20–100 мс, і повільний приймач змусив би їх чекати або втрачати вимірювання.
2. **Розв'язання за навантаженням.** Черга поглинає піки: якщо емулятор надсилає швидше, ніж база встигає писати, повідомлення накопичуються в SQS, а не падають з `500`. Обробник масштабується за довжиною черги, незалежно від приймача.
3. **Стійкість до збоїв.** Якщо база недоступна, приймач продовжує відповідати `202`, а повідомлення чекають у черзі (до доби) і обробляються після відновлення. Без черги ці дані були б втрачені.
4. **Повтори і DLQ без коду.** SQS сам повторює доставку і відкладає «отруйні» повідомлення в DLQ. Зробити це в HTTP-обробнику означало б написати власну чергу.
5. **Захист бази.** Кількість одночасних з'єднань до бази визначає `maximum_concurrency` обробника, а не кількість датчиків.

Приймач перевіряє лише форму повідомлення. Змістовні правила (допустимі одиниці, діапазони) знає обробник: їх можна змінити, не чіпаючи контракт приймача.

## Інфраструктура

- `aws_apigatewayv2_api` (HTTP API) з маршрутом `POST /measurements` → інтеграція `AWS_PROXY` (payload 2.0) → Lambda `lab3-ingest`. Етап `$default` з обмеженням частоти і журналом доступу в CloudWatch.
- Ключ API — `random_password.api_key`, передається функції як змінна `INGEST_API_KEY`. Функція порівнює заголовок за сталий час (`hmac.compare_digest`). HTTP API не має вбудованих ключів API (вони є лише в REST API з usage plans), тому перевірка в коді. Альтернатива — Lambda-авторизатор із кешуванням: він відсікає чужі запити ще до виклику функції.
- Черга — `aws_sqs_queue.measurements`. Роль функції має лише `sqs:SendMessage` на цю чергу.
