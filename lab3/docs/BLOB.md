# Бінарні дані в об'єктному сховищі (бонус 7)

## Послідовність

```mermaid
sequenceDiagram
  participant E as Емулятор (cam-01)
  participant G as API Gateway
  participant U as Lambda uploads
  participant B as S3 camera-images
  participant I as Lambda ingest
  participant Q as SQS
  participant P as Lambda process
  participant PG as RDS
  participant H as Lambda history
  participant K as Клієнт

  loop кожні 10–30 с
    E->>E: згенерувати PNG (< 1 МБ)
    E->>G: POST /uploads {"sensor_id":"cam-01"} (x-api-key)
    G->>U: виклик
    U->>U: key = camera/cam-01/2026/12/14/HHMMSS-<id>.png<br/>presigned PUT, 10 хв, лише цей ключ
    U-->>E: 201 {object_key, upload_url, headers}
    E->>B: PUT upload_url (content-type: image/png)
    B-->>E: 200 OK
    E->>G: POST /measurements {sensor_type: camera, value: розмір, unit: bytes, object_key}
    G->>I: виклик
    I->>Q: конверт (кількасот байтів, без зображення)
    I-->>E: 202
    Q->>P: доставка
    P->>B: HeadObject(object_key)
    alt об'єкт існує
      P->>PG: INSERT (object_key, розмір з S3)
    else об'єкта немає
      P-->>Q: невдача → повтор → DLQ
    end
  end
  K->>G: GET /sensors/cam-01/history
  G->>H: виклик
  H->>PG: SELECT ... object_key
  H->>H: presigned GET для кожного object_key, 10 хв
  H-->>K: [{object_key, image_url, image_url_expires_at, ...}]
  K->>B: GET image_url
```

Реалізація: [`functions/shared/storage.py`](../functions/shared/storage.py), [`functions/uploads.py`](../functions/uploads.py), [`functions/history.py`](../functions/history.py); камера в [`emulator/emulator.py`](../emulator/emulator.py) (`camera_shot`).

```bash
curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/cam-01/history?limit=1" | jq '.[0] | {object_key, value, image_url_expires_at}'
curl -s -o shot.png "$(curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/cam-01/history?limit=1" | jq -r '.[0].image_url')"
```

## Чому бінарні дані не йдуть через чергу і не лежать у базі

**Черга:**

- Максимальний розмір повідомлення SQS — 256 КБ (у 2025 році AWS підняв ліміт до 1 МБ, але кожні 64 КБ тарифікуються як окремий запит). Знімок до 1 МБ або не влізе, або коштуватиме як 16 повідомлень.
- Черга — транспорт подій, а не сховище: кожне повідомлення передається кілька разів (send, receive, повтори), і великий вміст множить трафік і вартість. Повторна доставка після збою знову тягла б мегабайт.
- Обробник тримає пакет повідомлень у пам'яті цілком; пакет із 10 знімків — 10 МБ на один виклик Lambda.

**База:**

- Рядки по мегабайту роздувають таблицю, кеш сторінок і резервні копії; запит історії тягне з диска мегабайти, які клієнту в списку не потрібні.
- Гігабайт у RDS у кілька разів дорожчий, ніж у S3, і масштабується гірше. DynamoDB має ліміт 400 КБ на елемент.
- Віддавати зображення клієнту через Lambda означає проганяти мегабайти через обчислення, за які платимо за GB-s, і впиратися в ліміт відповіді API Gateway (10 МБ) і Lambda (6 МБ). S3 віддає їх напряму.

Правило: у чергу і базу — **метадані й посилання** (ключ об'єкта, розмір, час), у об'єктне сховище — **вміст**.

## Що таке об'єктне сховище і підписаний URL

**Об'єктне сховище** (S3, Cloud Storage, Azure Blob) зберігає файли як незмінні об'єкти за ключем у пласкому просторі імен бакета: `camera/cam-01/2026/12/14/165741-83562a81343e.png`. Немає файлової системи, блокувань і з'єднань — лише HTTP `PUT`/`GET`/`DELETE` на об'єкт. Сховище практично необмежене, дешеве за гігабайт, з політиками життєвого циклу (тут — видалення знімків через 30 днів, `aws_s3_bucket_lifecycle_configuration`).

**Підписаний URL** (presigned URL) — посилання на конкретний об'єкт, у якому параметрами записано дію (`PUT` чи `GET`), ключ, термін дії й підпис SigV4, зроблений обліковими даними IAM-ролі функції. S3 перевіряє підпис і виконує запит так, ніби його зробила ця роль, — без інших облікових даних у клієнта. Тут:

- **на завантаження:** `put_object` на один заздалегідь визначений ключ із `content-type: image/png`, 10 хвилин. Емулятор не може прочитати чужі знімки, записати інший ключ чи переглянути бакет — і не має жодних ключів AWS. Роль `uploads` має лише `s3:PutObject` на `camera/*`, тож і підписати щось ширше вона не може;
- **на читання:** `get_object`, 10 хвилин, генерується заново при кожному запиті історії. Посилання, що потрапило в журнали, перестає працювати.

Великі дані йдуть напряму між клієнтом і S3, оминаючи Lambda й API Gateway, а функція лише видає дозвіл — локальне обчислення підпису без мережевого виклику. Бакет повністю закритий (`aws_s3_bucket_public_access_block`, `BucketOwnerEnforced`): без підписаного URL доступу немає.

Обмеження: presigned URL не можна відкликати поодинці, тому строк дії короткий. URL, підписаний тимчасовими обліковими даними ролі Lambda, перестає діяти й тоді, коли спливають ці облікові дані, навіть якщо `ExpiresIn` більший.
