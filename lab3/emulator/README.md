# Емулятор датчиків

Чотири датчики, кожен у своїй асинхронній задачі зі своєю частотою:

| sensor_id | Тип | Одиниця | Інтервал за замовчуванням |
|---|---|---|---|
| `temp-01` | temperature | `C` | 60 мс |
| `hum-01` | humidity | `%` | 80 мс |
| `light-01` | light | `lx` | 100 мс |
| `cam-01` | camera (бонус 7) | `bytes` | 20 с |

Інтервал скалярних датчиків дозволено лише в межах 20–100 мс, камери — 10–30 с; інакше емулятор не стартує. Значення — випадкове блукання навколо базового рівня з рідкісними стрибками, щоб обробник мав що позначати як аномалію.

Кожне вимірювання — окремий `POST /measurements` із заголовком `x-api-key`:

```json
{
  "sensor_id": "temp-01",
  "sensor_type": "temperature",
  "value": 21.37,
  "unit": "C",
  "location": {"lat": 50.4501, "lon": 30.5234},
  "measured_at": "2026-12-14T16:57:31.512Z"
}
```

Кожні 5 секунд у журнал пишуться загальна кількість надісланих повідомлень, помилок, фактична швидкість і розбивка по датчиках (`надіслано/помилок`), а також остання помилка, якщо вона була.

## Конфігурація

`config.json` поруч з `emulator.py` (зразок — `config.example.json`; якщо `config.json` немає, береться зразок). Змінні середовища мають пріоритет над файлом:

| Змінна | Що задає |
|---|---|
| `EMULATOR_URL` | Базова адреса приймача (`terraform output -raw ingest_url`) |
| `EMULATOR_API_KEY` | Ключ доступу (`terraform output -raw api_key`) |
| `EMULATOR_DURATION` | Тривалість у секундах, за замовчуванням 300; `0` — до Ctrl+C |
| `EMULATOR_CONFIG` | Шлях до іншого JSON-файлу конфігурації |
| `TEMP_01_INTERVAL_MS`, `HUM_01_INTERVAL_MS`, … | Інтервал окремого датчика |

`config.json` у `.gitignore`: ключ доступу в репозиторій не потрапляє.

## Запуск у Docker

```bash
docker build -t lab3-emulator .
docker run --rm \
  -e EMULATOR_URL="https://<api-id>.execute-api.eu-north-1.amazonaws.com" \
  -e EMULATOR_API_KEY="<ключ>" \
  -e EMULATOR_DURATION=300 \
  lab3-emulator
```

## Запуск без Docker

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
EMULATOR_URL=... EMULATOR_API_KEY=... python emulator.py
```

## Перевірка без хмари

`local_receiver.py` імітує API приймача (перевіряє ключ і схему, видає «підписаний» URL на себе для камери) і кожні 5 секунд друкує лічильники:

```bash
python local_receiver.py --port 7071 --api-key local-dev-key      # термінал 1
EMULATOR_URL=http://localhost:7071 EMULATOR_API_KEY=local-dev-key \
EMULATOR_DURATION=30 python emulator.py                           # термінал 2
```

Приклад журналу:

```text
INFO sent=393 errors=0 rate=39.3 msg/s inflight=2 [temp-01=167/0, hum-01=125/0, light-01=100/0, cam-01=1/0]
INFO camera cam-01 uploaded camera/cam-01/2026/12/14/165741-83562a81343e.png (209370 B)
```

## Чому частота не «пливе»

Запит відправляється окремою задачею, а наступний момент надсилання рахується від абсолютного часу (`next_at += interval`), а не від завершення попереднього запиту. Тому повільна відповідь сервера не знижує частоту. Якщо емулятор усе ж відстав (наприклад, ноутбук «заснув»), він не надсилає пропущені вимірювання пачкою, а продовжує з поточного моменту.
