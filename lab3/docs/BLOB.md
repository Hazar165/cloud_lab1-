# Бінарні дані в об'єктному сховищі (бонус 7)

## Послідовність

```mermaid
sequenceDiagram
  participant E as Емулятор (cam-01)
  participant U as create_upload_url
  participant B as Blob Storage<br/>camera-images
  participant I as ingest
  participant Q as Service Bus
  participant P as process_measurement
  participant PG as PostgreSQL
  participant H as history
  participant K as Клієнт

  loop кожні 10–30 с
    E->>E: згенерувати PNG (< 1 МБ)
    E->>U: POST /uploads {"sensor_id":"cam-01"} (x-api-key)
    U->>U: object_key = camera/cam-01/2026/12/14/HHMMSS-<id>.png<br/>SAS: create+write, 10 хв, лише цей blob
    U-->>E: 201 {object_key, upload_url, headers}
    E->>B: PUT upload_url (x-ms-blob-type: BlockBlob)
    B-->>E: 201 Created
    E->>I: POST /measurements {sensor_type: camera, value: розмір, unit: bytes, object_key}
    I->>Q: конверт (кілька сотень байтів, без зображення)
    I-->>E: 202
    Q->>P: доставка
    P->>B: get_blob_properties(object_key)
    alt об'єкт існує
      P->>PG: INSERT (object_key, розмір з Blob Storage)
    else об'єкта немає
      P-->>Q: виняток → повтор → DLQ
    end
  end
  K->>H: GET /sensors/cam-01/history
  H->>PG: SELECT ... object_key
  H->>H: SAS на читання для кожного object_key, 10 хв
  H-->>K: [{object_key, image_url, image_url_expires_at, ...}]
  K->>B: GET image_url
```

Реалізація: [`functions/shared/blobs.py`](../functions/shared/blobs.py), функції `create_upload_url` і `history`, камера в [`emulator/emulator.py`](../emulator/emulator.py) (`camera_shot`).

```bash
curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/cam-01/history?limit=1" | jq '.[0] | {object_key, value, image_url_expires_at}'
curl -s -o shot.png "$(curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/cam-01/history?limit=1" | jq -r '.[0].image_url')"
```

## Чому бінарні дані не йдуть через чергу і не лежать у базі

**Черга:**

- Ліміт розміру повідомлення Service Bus — 256 КБ (Standard), 100 МБ лише на Premium; SQS — 256 КБ. Знімок до 1 МБ просто не влізе.
- Черга — це транспорт подій, а не сховище: кожне повідомлення передається кілька разів (send, receive, повтори), і великий вміст множить трафік і вартість операцій. Повторна доставка після збою тягла б мегабайт знову.
- Обробник тримає повідомлення в пам'яті цілком; великі тіла збільшують час обробки і ризик закінчення блокування.

**База:**

- Рядки по мегабайту роздувають таблицю, кеш сторінок і резервні копії; запит історії тягне з диска мегабайти, які клієнту не потрібні в списку.
- Сховище реляційної бази в рази дорожче за гігабайт, ніж об'єктне, і масштабується гірше.
- Віддавати зображення клієнту через функцію означає пропускати мегабайти через обчислення, за які платимо за GB-s; об'єктне сховище віддає їх саме, з CDN за потреби.

Правило: у чергу і базу — **метадані й посилання** (ключ об'єкта, розмір, час), у об'єктне сховище — **вміст**.

## Що таке об'єктне сховище і підписаний URL

**Об'єктне сховище** (Azure Blob Storage, S3, Cloud Storage) зберігає файли як незмінні об'єкти за ключем у пласкому просторі імен контейнера: `camera/cam-01/2026/12/14/165741-83562a81343e.png`. Немає файлової системи, блокувань і з'єднань — лише HTTP `PUT`/`GET`/`DELETE` на об'єкт. Сховище практично необмежене, дешеве за гігабайт, з політиками життєвого циклу (тут — видалення знімків через 30 днів, `azurerm_storage_management_policy`).

**Підписаний URL** (у Azure — SAS, shared access signature; у AWS — presigned URL) — посилання на конкретний об'єкт, у якому параметрами записано дозволені дії, термін дії і криптографічний підпис (HMAC-SHA256) ключем облікового запису. Сховище перевіряє підпис і виконує запит без іншої автентифікації. Тут:

- **на завантаження:** права лише `create`/`write`, лише на один заздалегідь визначений blob, 10 хвилин, лише HTTPS. Емулятор не може прочитати чужі знімки, перезаписати інший об'єкт чи переглянути контейнер — і не знає ключа облікового запису;
- **на читання:** права лише `read`, 10 хвилин, генерується заново при кожному запиті історії. Посилання, що потрапило в журнали, перестає працювати.

Перевага: великі дані йдуть напряму між клієнтом і сховищем, оминаючи функції, а функція лише видає дозвіл — одна легка операція підпису без мережевого виклику. Контейнер приватний (`container_access_type = "private"`, `allow_nested_items_to_be_public = false`): без SAS доступу немає.

Обмеження: SAS, підписаний ключем облікового запису, не можна відкликати поодинці — лише ротацією ключа, тому строк дії короткий. Строгіший варіант — user delegation SAS, підписаний через Microsoft Entra ID керованою ідентичністю функції.
