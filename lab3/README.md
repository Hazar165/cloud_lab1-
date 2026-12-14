# Лабораторна 3 — IoT-телеметрія на serverless (AWS)

Емулятор датчиків надсилає вимірювання на HTTP API (API Gateway → Lambda). Приймач кладе їх у чергу SQS, а Lambda-обробник забирає повідомлення з черги пакетами і записує їх у PostgreSQL (RDS) та DynamoDB. Окрема Lambda віддає історію за датчиком. Знімки камери завантажуються напряму в S3 за підписаним URL. Постійно запущених контейнерів немає: усе, крім емулятора, — serverless-сервіси AWS.

```mermaid
flowchart LR
  E[Емулятор<br/>temp / hum / light / cam] -- POST /measurements<br/>x-api-key --> G[API Gateway<br/>HTTP API]
  G --> I[Lambda ingest]
  I -- SendMessage --> Q[(SQS<br/>lab3-measurements)]
  Q -- event source mapping<br/>пакети по 10 --> P[Lambda process<br/>диспетчер за sensor_type]
  Q -. 3 невдалі спроби .-> D[(SQS DLQ<br/>lab3-measurements-dlq)]
  P --> PG[(RDS PostgreSQL<br/>measurements)]
  P --> DY[(DynamoDB<br/>raw-measurements)]
  U[Клієнт] -- GET /sensors/{id}/history --> G
  G --> H[Lambda history]
  H --> PG
  H --> DY
  E -- POST /uploads --> G
  G --> S[Lambda uploads]
  E -- PUT за presigned URL --> B[(S3<br/>camera-images)]
  P -. HeadObject .-> B
```

Детально — у [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Публічна адреса приймача

Під час перевірки 14.12.2026: `https://8vxof3ax62.execute-api.eu-north-1.amazonaws.com`. Після `terraform destroy` і нового `terraform apply` адреса змінюється; актуальна — в output `ingest_url`:

```bash
terraform -chdir=terraform output -raw ingest_url
```

| Метод | Шлях | Призначення |
|---|---|---|
| POST | `/measurements` | Прийняти вимірювання → `202 {"message_id": ...}` / `400` / `401` |
| GET | `/sensors/{sensor_id}/history?from=&to=&limit=&source=sql\|dynamodb` | Історія у зворотному хронологічному порядку |
| POST | `/uploads` | Одноразовий presigned URL для знімка камери → `201` |

Усі ендпоінти вимагають заголовок `x-api-key`.

## Структура

```text
lab3/
  emulator/          емулятор датчиків, локальний приймач, Dockerfile, інструкція
  functions/         код Lambda (Python 3.12) + юніт-тести
    ingest.py          POST /measurements → SQS
    process.py         SQS → обробка → RDS + DynamoDB
    history.py         GET /sensors/{id}/history
    uploads.py         POST /uploads → presigned PUT
    shared/            валідація, обробка, PostgreSQL, DynamoDB, S3, HTTP
  terraform/         уся інфраструктура (окремий стан)
  scripts/           збирання пакета Lambda, DLQ, тестове «отруйне» повідомлення
  docs/              ARCHITECTURE, INGEST, PROCESSING, DATA, DLQ, NOSQL, BLOB
```

## Розгортання

Потрібні Terraform ≥ 1.5, AWS CLI v2 з налаштованим доступом, `uv` або `pip`, `zip`.

```bash
cd lab3/terraform
cp terraform.tfvars.example terraform.tfvars   # вписати alert_email; за бажанням admin_ip для psql
terraform init
terraform apply
```

`terraform apply` сам збирає пакет Lambda (`scripts/build_lambda.sh`) із залежностями під Linux arm64 / Python 3.12. Коли змінюється код у `functions/`, наступний `apply` оновлює функції. Створення RDS триває 5–10 хвилин.

## Демонстрація

```bash
cd lab3
source scripts/env.sh                  # INGEST_URL, API_KEY, QUEUE_URL, DLQ_URL, EMULATOR_*

docker build -t lab3-emulator emulator
docker run --rm -e EMULATOR_URL -e EMULATOR_API_KEY -e EMULATOR_DURATION=300 lab3-emulator

aws logs tail /aws/lambda/lab3-process --follow --format short

curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/temp-01/history?limit=5" | jq
curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/temp-01/history?limit=5&source=dynamodb" | jq

scripts/send_poison.sh
```

Після захисту:

```bash
terraform -chdir=terraform destroy
```

Видалення Lambda у VPC може тривати 10–30 хвилин: AWS повільно звільняє мережеві інтерфейси. Це нормально.

## Вартість

Регіон eu-north-1. Ціни перевірте в [AWS Pricing Calculator](https://calculator.aws/) перед захистом.

**Мільйон повідомлень (змінна частина):**

| Складова | Розрахунок | ≈ USD |
|---|---|---|
| API Gateway HTTP API | 1 млн запитів × $1.00 / млн | 1.00 |
| Lambda: запити | ingest 1 млн + process 0.1 млн (пакети по 10) ≈ 1.1 млн × $0.20 / млн | 0.22 |
| Lambda: тривалість (arm64) | ingest 1 млн × 30 мс × 0.25 ГБ + process 0.1 млн × 300 мс × 0.25 ГБ ≈ 15 000 GB-s × $0.0000133 | 0.20 |
| SQS | send + receive + delete ≈ 1.2 млн × $0.40 / млн | 0.48 |
| DynamoDB on-demand | 1 млн записів × $0.625 / млн WRU (eu-north-1 трохи дорожче) | ≈ 0.7 |
| **Разом** | | **≈ 2.6** |

Безкоштовний рівень Lambda (1 млн запитів і 400 000 GB-s на місяць) і SQS (1 млн запитів) покривають більшу частину цієї суми.

**Постійна частина:** RDS `db.t4g.micro` ≈ $0.016 на годину плюс 20 ГБ gp3 ≈ $2.5 на місяць. Це основна стала вартість: база працює й тоді, коли повідомлень немає. На добу демонстрації виходить менше $1.

Terraform створює бюджет `lab3-monthly` на $10 зі сповіщеннями на `alert_email`.
