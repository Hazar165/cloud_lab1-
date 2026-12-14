# Лабораторна 3 — IoT-телеметрія на serverless

Емулятор датчиків надсилає вимірювання на HTTP-приймач (Azure Function), приймач кладе їх у чергу Service Bus, функція-диспетчер обробляє повідомлення з черги і записує їх у PostgreSQL та Cosmos DB, окрема функція віддає історію за датчиком. Знімки камери йдуть напряму в Blob Storage за SAS-посиланням. Постійно запущених контейнерів немає: усе, крім емулятора, — serverless-сервіси Azure.

```mermaid
flowchart LR
  E[Емулятор<br/>temp / hum / light / cam] -- POST /measurements<br/>x-api-key --> I[Function: ingest<br/>HTTP trigger]
  I -- output binding --> Q[(Service Bus<br/>queue measurements)]
  Q -- trigger --> P[Function: process_measurement<br/>диспетчер за sensor_type]
  Q -. 3 невдалі спроби .-> D[(DLQ<br/>measurements/$DeadLetterQueue)]
  P --> PG[(PostgreSQL<br/>measurements)]
  P --> C[(Cosmos DB<br/>raw_measurements)]
  U[Клієнт] -- GET /sensors/{id}/history --> H[Function: history]
  H --> PG
  H --> C
  E -- POST /uploads --> S[Function: create_upload_url]
  E -- PUT знімок за SAS --> B[(Blob Storage<br/>camera-images)]
  P -. перевіряє об'єкт .-> B
```

Детально — у [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Публічна адреса приймача

`https://<function-app>.azurewebsites.net` — точна адреса після `terraform apply` в output `ingest_url`:

```bash
terraform -chdir=terraform output -raw ingest_url
```

| Метод | Шлях | Призначення |
|---|---|---|
| POST | `/measurements` | Прийняти вимірювання → `202 {"message_id": ...}` / `400` / `401` |
| GET | `/sensors/{sensor_id}/history?from=&to=&limit=&source=sql\|cosmos` | Історія в зворотному хронологічному порядку |
| POST | `/uploads` | Одноразовий SAS URL для знімка камери → `201` |

Усі ендпоінти вимагають заголовок `x-api-key`.

## Структура

```text
lab3/
  emulator/          емулятор датчиків, локальний приймач, Dockerfile, інструкція
  functions/         Azure Functions (Python 3.12, модель v2) + юніт-тести
    function_app.py    ingest, process_measurement, history, create_upload_url
    shared/            валідація, обробка, PostgreSQL, Cosmos DB, Blob Storage
  terraform/         уся інфраструктура (окремий стан, група ресурсів lab3-rg)
  scripts/           розгортання коду функцій, DLQ, тестове «отруйне» повідомлення
  docs/              ARCHITECTURE, INGEST, PROCESSING, DATA, DLQ, NOSQL, BLOB
```

## Розгортання

Потрібні Terraform ≥ 1.5, Azure CLI (`az login`), `uv` або `pip`, `zip`.

```bash
cd lab3/terraform
cp terraform.tfvars.example terraform.tfvars   # за бажанням: admin_ip для psql
terraform init
terraform apply
```

`terraform apply` створює ресурси і викликає `scripts/deploy_functions.sh`, який збирає пакет функцій із залежностями під Linux x86_64 і публікує його. Коли змінюється код у `functions/`, наступний `apply` публікує його знову.

Перший запуск: Azure for Students не реєструє провайдерів ресурсів автоматично, а в Terraform це вимкнено (`resource_provider_registrations = "none"`). Якщо `apply` скаржиться на незареєстрований простір імен:

```bash
for p in Microsoft.ServiceBus Microsoft.DocumentDB Microsoft.Web Microsoft.Insights Microsoft.OperationalInsights Microsoft.DBforPostgreSQL Microsoft.Storage; do az provider register -n "$p"; done
```

## Демонстрація

```bash
cd lab3
source scripts/env.sh                         # INGEST_URL, API_KEY, EMULATOR_URL, EMULATOR_API_KEY

# 1. Емулятор на 5 хвилин (див. emulator/README.md)
docker build -t lab3-emulator emulator
docker run --rm -e EMULATOR_URL -e EMULATOR_API_KEY -e EMULATOR_DURATION=300 lab3-emulator

# 2. Журнали функцій у реальному часі
#    Портал → lab3-appi → Live metrics, або Logs:
#    traces | where message startswith "stored" | order by timestamp desc

# 3. Історія
curl -s -H "x-api-key: $API_KEY" "$INGEST_URL/sensors/temp-01/history?limit=5" | jq

# 4. DLQ
scripts/send_poison.sh
```

Після захисту: `terraform destroy`. Найдорожчий ресурс — PostgreSQL B1ms (~$13 на місяць, оплата погодинна); черга, функції й Cosmos DB serverless без навантаження майже нічого не коштують.

## Вартість мільйона повідомлень (оцінка)

Ціни Flex Consumption і Service Bus Basic для Sweden Central — перевірте актуальні в [калькуляторі](https://azure.microsoft.com/pricing/calculator/) перед захистом.

| Складова | Розрахунок | ≈ USD |
|---|---|---|
| Виконання функцій | 2 млн (ingest + process) × $0.40 / млн | 0.80 |
| Пам'ять функцій | ~50 мс × 2 ГБ × 2 млн ≈ 200 000 GB-s × $0.000026 | 5.20 |
| Service Bus Basic | ~3 операції на повідомлення (send, receive, complete) = 3 млн × $0.05 / млн | 0.15 |
| Cosmos DB serverless | ~8 RU на upsert × 1 млн = 8 млн RU × $0.25 / млн | 2.00 |
| PostgreSQL B1ms | фіксовано, не залежить від кількості повідомлень | ~0.02 / год |
| **Разом** | без урахування безкоштовного ліміту функцій | **≈ 8** |

Безкоштовний місячний ліміт Flex Consumption частково покриває виконання і GB-s. Висновок: змінна частина — центи за тисячі повідомлень; основна стала вартість — реляційна база, яка працює й тоді, коли повідомлень немає.
